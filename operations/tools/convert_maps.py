"""One-shot converter from legacy map/ticket CSVs to validated MapBundle JSON files.

Its CSV inputs were deleted after conversion and live in git history at commit
52cfc47 ("feat(maps): convert all maps to JSON bundles").
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import json
from pathlib import Path
from typing import Any

from ticket_to_ride.engine.state.costs import cost_to_str, parse_cost
from ticket_to_ride.engine.state.map_bundle import (
    CLASSIC_DECK_COUNTS,
    CLASSIC_OPEN_LANES,
    CLASSIC_SCORE_TABLE,
    MapBundle,
    validate_bundle,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
MAPS_DIR = REPO_ROOT / "operations" / "data" / "maps"
TICKETS_DIR = REPO_ROOT / "operations" / "data" / "tickets"
CLASSIC_TICKETS_PATH = REPO_ROOT / "operations" / "data" / "Destination_tickets.csv"

# Country endpoint sets per map. Only switzerland is confirmed against official rules;
# germany, italy, united_kingdom, and poland need confirming during data verification.
COUNTRY_NODES: dict[str, set[str]] = {
    "switzerland": {"Deutschland", "Italia", "Österreich", "France"},
    "germany": {"Österreich"},
    "italy": {"Austria"},
    "united_kingdom": {"France"},
    "poland": {
        "Białoruś (Belarus)",
        "Czechy (Czechia)",
        "Litwa (Lithuania)",
        "Niemcy (Germany)",
        "Rosja (Russia)",
        "Słowacja (Slovakia)",
        "Ukraina (Ukraine)",
    },
}

# Rulebook route-length point values missing from CLASSIC_SCORE_TABLE (1..8).
# Sources:
# - nordic_countries (9 -> 27): Ticket to Ride: Nordic Countries rulebook Route Scoring Table (Murmansk-Lieksa)
# - rails_and_sails_great_lakes (9 -> 27): Ticket to Ride: Rails & Sails Great Lakes Route Scoring Table
# - united_kingdom (10 -> 40): Ticket to Ride: United Kingdom (Map Collection Vol. 5) rulebook (Southampton-New York)
SCORE_TABLE_EXTRAS: dict[str, dict[int, int]] = {
    "nordic_countries": {9: 27},
    "rails_and_sails_great_lakes": {9: 27},
    "united_kingdom": {10: 40},
}


def _read_csv_rows(csv_path: Path) -> list[dict[str, str]]:
    with csv_path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def legacy_route_ids(rows: list[dict[str, Any]]) -> list[str]:
    """Build route IDs in CSV row order, keyed by sorted city pair only.

    Unlike MapGraph._load_routes_from_csv (which keys on (pair, length) and
    produces duplicate -1 IDs on mixed-length parallel routes), keying on the
    sorted city pair gives unique -1/-2 suffixes while keeping every map
    without mixed-length groups byte-for-byte identical.
    """
    route_group_counts: Counter[tuple[str, str]] = Counter()
    route_ids: list[str] = []
    for row in rows:
        city1 = row["city1"]
        city2 = row["city2"]
        route_key = tuple(sorted((city1, city2)))
        route_group_counts[route_key] += 1
        route_index = route_group_counts[route_key]
        route_ids.append(f"{city1.replace(' ', '_')}-{city2.replace(' ', '_')}-{route_index}")
    return route_ids


def _resolve_endpoint(
    endpoint: str,
    other_city: str,
    countries: set[str],
    nodes_by_id: dict[str, dict[str, Any]],
) -> str:
    """Resolve a CSV route endpoint to a node ID and register its NodeSpec dict."""
    if endpoint in countries:
        node_id = f"{endpoint} ({other_city})"
        nodes_by_id[node_id] = {"id": node_id, "kind": "country", "country": endpoint}
        return node_id
    nodes_by_id.setdefault(endpoint, {"id": endpoint, "kind": "city"})
    return endpoint


def _convert_routes(
    map_id: str,
    rows: list[dict[str, Any]],
    countries: set[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Convert CSV route rows into NodeSpec and RouteSpec dicts."""
    route_ids = legacy_route_ids(rows)
    nodes_by_id: dict[str, dict[str, Any]] = {}
    routes: list[dict[str, Any]] = []

    for row, route_id in zip(rows, route_ids, strict=True):
        city1 = row["city1"]
        city2 = row["city2"]
        if city1 in countries and city2 in countries:
            raise ValueError(
                f"{map_id}: route {route_id!r} connects country nodes at both ends ({city1!r}, {city2!r})"
            )

        length = int(row["Distance"])
        color = (row.get("Color") or "").strip()
        raw_cost = (row.get("Cost") or "").strip() or f"{length}{color}"
        parsed_cost = parse_cost(raw_cost, length)
        cost = cost_to_str(parsed_cost)

        locomotives = int((row.get("Locomotives") or "").strip() or 0)
        l_cards = sum(component.count for component in parsed_cost if component.is_locomotive())
        if locomotives != l_cards:
            raise ValueError(
                f"{map_id}: route {route_id!r} has Locomotives={locomotives}, "
                f"expected {l_cards} from cost {cost!r}"
            )

        is_tunnel = (row.get("Tunnel") or "").strip().lower() in {"1", "true", "yes"}
        node1 = _resolve_endpoint(city1, city2, countries, nodes_by_id)
        node2 = _resolve_endpoint(city2, city1, countries, nodes_by_id)
        routes.append(
            {
                "id": route_id,
                "city1": node1,
                "city2": node2,
                "length": length,
                "cost": cost,
                "tunnel": is_tunnel,
            }
        )

    nodes = [nodes_by_id[node_id] for node_id in sorted(nodes_by_id)]
    return nodes, routes


def _convert_tickets(
    ticket_rows: list[dict[str, Any]],
    countries: set[str],
) -> list[dict[str, Any]]:
    """Convert CSV ticket rows into TicketSpec dicts with sequential IDs."""
    tickets: list[dict[str, Any]] = []
    for index, row in enumerate(ticket_rows, start=1):
        city1: str | dict[str, str] = (
            {"country": row["city1"]} if row["city1"] in countries else row["city1"]
        )
        city2: str | dict[str, str] = (
            {"country": row["city2"]} if row["city2"] in countries else row["city2"]
        )
        tickets.append(
            {
                "id": f"t{index:03d}",
                "city1": city1,
                "city2": city2,
                "value": int(row["value"]),
            }
        )
    return tickets


def _build_rules(map_id: str) -> dict[str, Any]:
    """Return explicit classic default rules merged with map-specific score table extras."""
    score_table = {**CLASSIC_SCORE_TABLE, **SCORE_TABLE_EXTRAS.get(map_id, {})}
    return {
        "score_table": {str(length): points for length, points in sorted(score_table.items())},
        "pieces": {"train": 45},
        "endgame": {
            "trigger_pieces_remaining": 2,
            "bonuses": [{"type": "longest_path", "points": 10}],
        },
        "decks": {
            "train": {
                "counts": dict(CLASSIC_DECK_COUNTS),
                "market_size": 5,
                "mulligan_at_locomotives": 3,
            }
        },
        "tickets": {
            "deal": 3,
            "initial_keep": 2,
            "draw_keep": 1,
        },
        "open_lanes": {str(players): limit for players, limit in sorted(CLASSIC_OPEN_LANES.items())},
    }


def convert_map(map_id: str) -> dict[str, Any]:
    """Convert a map's CSV route and ticket files into a validated raw MapBundle JSON dict."""
    map_csv = MAPS_DIR / f"{map_id}.csv"
    if not map_csv.exists():
        raise ValueError(f"Map CSV not found: {map_csv}")

    tickets_csv = CLASSIC_TICKETS_PATH if map_id == "classic" else TICKETS_DIR / f"{map_id}.csv"
    if not tickets_csv.exists():
        raise ValueError(f"Tickets CSV not found: {tickets_csv}")

    route_rows = _read_csv_rows(map_csv)
    ticket_rows = _read_csv_rows(tickets_csv)
    countries = COUNTRY_NODES.get(map_id, set())

    nodes, routes = _convert_routes(map_id, route_rows, countries)
    tickets = _convert_tickets(ticket_rows, countries)

    bundle: dict[str, Any] = {
        "schema_version": 1,
        "id": map_id,
        "meta": {
            "name": map_id.replace("_", " ").title(),
            "players": {"min": 2, "max": 5},
            "source": "official",
            "verified": map_id in {"classic", "europe"},
        },
        "rules": _build_rules(map_id),
        "nodes": nodes,
        "routes": routes,
        "tickets": tickets,
    }
    validate_bundle(MapBundle.model_validate(bundle))
    return bundle


def main(argv: list[str] | None = None) -> int:
    """Convert one (--map NAME) or all CSV maps under operations/data/maps/ to JSON."""
    parser = argparse.ArgumentParser(description="Convert CSV map data to JSON MapBundles.")
    parser.add_argument("--map", dest="map_name", help="Convert only this map ID.")
    args = parser.parse_args(argv)

    map_ids = [args.map_name] if args.map_name else sorted(p.stem for p in MAPS_DIR.glob("*.csv"))
    for map_id in map_ids:
        bundle = convert_map(map_id)
        out_path = MAPS_DIR / f"{map_id}.json"
        out_path.write_text(json.dumps(bundle, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {out_path.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
