"""Test fixtures for MapBundle schemas and loaders."""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import tempfile
from typing import Any, Iterable, Mapping


def write_bundle(
    routes: Iterable[tuple[Any, ...]],
    tickets: Iterable[tuple[Any, Any, int]] = (),
    rules: dict[str, Any] | None = None,
    countries: Mapping[str, str] | None = None,
    map_id: str = "test_map",
) -> Path:
    """Write a MapBundle JSON file into a fresh temp directory and return its Path."""
    country_map = dict(countries or {})
    pair_counts: Counter[tuple[str, str]] = Counter()
    nodes_by_id: dict[str, dict[str, Any]] = {}
    route_list: list[dict[str, Any]] = []

    for item in routes:
        if len(item) == 4:
            city1, city2, length, cost = item
            opts: Mapping[str, Any] = {}
        elif len(item) == 5:
            city1, city2, length, cost, opts = item
        else:
            raise ValueError(f"Expected 4- or 5-tuple for route, got {item!r}")

        pair = (min(city1, city2), max(city1, city2))
        pair_counts[pair] += 1
        route_id = f"{city1.replace(' ', '_')}-{city2.replace(' ', '_')}-{pair_counts[pair]}"
        route_dict: dict[str, Any] = {
            "id": route_id,
            "city1": city1,
            "city2": city2,
            "length": int(length),
            "cost": cost,
        }
        if opts:
            if "tunnel" in opts:
                route_dict["tunnel"] = bool(opts["tunnel"])
            if "group" in opts:
                route_dict["group"] = opts["group"]
        route_list.append(route_dict)

        for endpoint in (city1, city2):
            if endpoint not in nodes_by_id:
                if endpoint in country_map:
                    nodes_by_id[endpoint] = {
                        "id": endpoint,
                        "kind": "country",
                        "country": country_map[endpoint],
                    }
                else:
                    nodes_by_id[endpoint] = {"id": endpoint, "kind": "city"}

    ticket_list = [
        {
            "id": f"t{index:03d}",
            "city1": city1,
            "city2": city2,
            "value": int(value),
        }
        for index, (city1, city2, value) in enumerate(tickets, start=1)
    ]

    bundle: dict[str, Any] = {
        "schema_version": 1,
        "id": map_id,
        "meta": {
            "name": map_id,
            "players": {"min": 2, "max": 5},
            "source": "generated",
            "verified": False,
            "notes": "",
        },
        "nodes": list(nodes_by_id.values()),
        "routes": route_list,
        "tickets": ticket_list,
    }
    if rules is not None:
        bundle["rules"] = rules

    path = Path(tempfile.mkdtemp()) / f"{map_id}.json"
    path.write_text(json.dumps(bundle, indent=2), encoding="utf-8")
    return path


def raw_bundle(**overrides: Any) -> dict[str, Any]:
    """Return a valid 3-city triangle MapBundle dict with optional top-level overrides."""
    bundle: dict[str, Any] = {
        "schema_version": 1,
        "id": "triangle",
        "meta": {
            "name": "Triangle",
            "players": {"min": 2, "max": 5},
            "source": "generated",
            "verified": False,
            "notes": "",
        },
        "nodes": [
            {"id": "A", "kind": "city"},
            {"id": "B", "kind": "city"},
            {"id": "C", "kind": "city"},
        ],
        "routes": [
            {"id": "A-B-1", "city1": "A", "city2": "B", "length": 2, "cost": "2R"},
            {"id": "B-C-1", "city1": "B", "city2": "C", "length": 1, "cost": "1X"},
            {"id": "A-C-1", "city1": "A", "city2": "C", "length": 3, "cost": "3X"},
        ],
        "tickets": [
            {"id": "t001", "city1": "A", "city2": "C", "value": 4},
        ],
    }
    bundle.update(overrides)
    return bundle
