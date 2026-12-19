"""Temporary tests verifying CSV -> JSON map bundle conversion."""
from __future__ import annotations

from collections import Counter
import csv
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from operations.tools import convert_maps
from operations.tools.convert_maps import convert_map, legacy_route_ids
from ticket_to_ride.engine.state.costs import cost_to_str
from ticket_to_ride.engine.state.map import MapGraph
from ticket_to_ride.engine.state.map_bundle import (
    CountryRef,
    MapBundle,
    validate_bundle,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
MAPS_DIR = REPO_ROOT / "operations" / "data" / "maps"
TICKETS_DIR = REPO_ROOT / "operations" / "data" / "tickets"
CLASSIC_TICKETS = REPO_ROOT / "operations" / "data" / "Destination_tickets.csv"
CSV_MAPS = sorted(path.stem for path in MAPS_DIR.glob("*.csv"))


def _tickets_csv_for(map_id: str) -> Path:
    if map_id == "classic":
        return CLASSIC_TICKETS
    return TICKETS_DIR / f"{map_id}.csv"


class ConversionTests(unittest.TestCase):
    def test_every_csv_map_converts_and_validates(self):
        for map_id in CSV_MAPS:
            with self.subTest(map_id):
                validate_bundle(MapBundle.model_validate(convert_map(map_id)))

    def test_route_ids_and_costs_match_csv_loader(self):
        for map_id in CSV_MAPS:
            with self.subTest(map_id):
                legacy = MapGraph(
                    player_count=2,
                    map_name=str(MAPS_DIR / f"{map_id}.csv"),
                ).routes
                converted = convert_map(map_id)["routes"]
                legacy_ids = [r.route_id for r in legacy]
                converted_ids = [r["id"] for r in converted]
                self.assertEqual(len(converted_ids), len(set(converted_ids)))
                legacy_counts = Counter(legacy_ids)
                for index, (converted_id, legacy_id) in enumerate(
                    zip(converted_ids, legacy_ids, strict=True)
                ):
                    if legacy_counts[legacy_id] == 1:
                        self.assertEqual(converted_id, legacy_id, f"route index {index}")
                self.assertEqual(
                    [r["cost"] for r in converted],
                    [cost_to_str(r.cost) for r in legacy],
                )
                self.assertEqual([r["tunnel"] for r in converted], [r.is_tunnel for r in legacy])

    def test_japan_mixed_length_parallel_routes_have_distinct_ids(self):
        routes = convert_map("japan")["routes"]
        aomori_hakodate = [
            r["id"] for r in routes if {r["city1"], r["city2"]} == {"Aomori", "Hakodate"}
        ]
        self.assertEqual(aomori_hakodate, ["Aomori-Hakodate-1", "Aomori-Hakodate-2"])

    def test_ticket_counts_preserved(self):
        for map_id in CSV_MAPS:
            with self.subTest(map_id):
                with _tickets_csv_for(map_id).open(newline="", encoding="utf-8") as handle:
                    expected_count = sum(1 for _ in csv.DictReader(handle))
                converted = convert_map(map_id)
                self.assertEqual(len(converted["tickets"]), expected_count)

    def test_switzerland_countries_are_split_into_leaves(self):
        bundle = MapBundle.model_validate(convert_map("switzerland"))
        ids = {node.id for node in bundle.nodes}
        self.assertNotIn("Deutschland", ids)
        self.assertIn("Deutschland (Basel)", ids)
        self.assertTrue(
            any(
                isinstance(ticket.city1, CountryRef) or isinstance(ticket.city2, CountryRef)
                for ticket in bundle.tickets
            )
        )

    def test_written_files_match_converter(self):
        for map_id in CSV_MAPS:
            with self.subTest(map_id):
                json_path = MAPS_DIR / f"{map_id}.json"
                self.assertEqual(
                    json.loads(json_path.read_text(encoding="utf-8")),
                    convert_map(map_id),
                )

    def test_legacy_route_ids_matches_csv_scheme(self):
        rows = [
            {"city1": "New York", "city2": "Boston", "Distance": "2"},
            {"city1": "Boston", "city2": "New York", "Distance": "2"},
            {"city1": "New York", "city2": "Boston", "Distance": "3"},
        ]
        self.assertEqual(
            legacy_route_ids(rows),
            ["New_York-Boston-1", "Boston-New_York-2", "New_York-Boston-3"],
        )

    def test_convert_map_rejects_mismatched_locomotives(self):
        bad_rows = [
            {
                "city1": "A",
                "city2": "B",
                "Distance": "2",
                "Color": "R",
                "Locomotives": "1",
                "Tunnel": "false",
                "Cost": "2R",
            }
        ]
        with (
            patch.object(convert_maps, "_read_csv_rows", side_effect=[bad_rows, []]),
            self.assertRaisesRegex(ValueError, "Locomotives"),
        ):
            convert_map("classic")

    def test_convert_map_rejects_country_at_both_ends(self):
        bad_rows = [
            {
                "city1": "Deutschland",
                "city2": "Italia",
                "Distance": "2",
                "Color": "R",
                "Locomotives": "0",
                "Tunnel": "false",
                "Cost": "",
            }
        ]
        with (
            patch.object(convert_maps, "_read_csv_rows", side_effect=[bad_rows, []]),
            self.assertRaisesRegex(ValueError, "country"),
        ):
            convert_map("switzerland")


if __name__ == "__main__":
    unittest.main()
