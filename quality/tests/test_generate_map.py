from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO / "services" / "native-runtime" / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "services" / "native-runtime" / "src"))

from ticket_to_ride.engine.state.costs import parse_cost
from ticket_to_ride.engine.state.map_bundle import (
    CLASSIC_DECK_COUNTS,
    MapBundle,
    validate_bundle,
)

_MODULE = REPO / "operations" / "tools" / "generate_map.py"


def _load_generate_map():
    spec = importlib.util.spec_from_file_location("generate_map", _MODULE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class GenerateMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gen = _load_generate_map()

    def test_bundle_validates(self):
        raw = self.gen.generate_bundle(1)
        self.assertEqual(raw["schema_version"], 1)
        self.assertEqual(raw["id"], "gen_1")
        self.assertEqual(raw["meta"]["source"], "generated")
        self.assertEqual(raw["rules"]["score_table"], "derived-v1")
        self.assertEqual(raw["rules"]["decks"]["train"]["counts"], CLASSIC_DECK_COUNTS)
        bundle = MapBundle.model_validate(raw)
        validate_bundle(bundle)
        self.assertEqual(bundle.rules.score_table_source, "derived-v1")

    def test_deterministic(self):
        self.assertEqual(self.gen.generate_bundle(3), self.gen.generate_bundle(3))

    def test_long_routes_present(self):
        raw = self.gen.generate_bundle(0)
        lengths = {r["length"] for r in raw["routes"]}
        self.assertTrue({7, 8, 9, 10}.issubset(lengths), f"got lengths {sorted(lengths)}")

    def test_no_long_routes_without_locomotives(self):
        b = self.gen.generate_bundle(5, {c: 12 for c in "RBUGOPWY"} | {"L": 0})
        self.assertLessEqual(max(r["length"] for r in b["routes"]), 7)
        bundle = MapBundle.model_validate(b)
        validate_bundle(bundle)

    def test_only_deck_colors_used(self):
        deck = {"R": 12, "B": 12, "U": 12, "G": 12, "O": 12, "L": 14}
        raw = self.gen.generate_bundle(2, deck)
        allowed = {"R", "B", "U", "G", "O", "X"}
        for route in raw["routes"]:
            cost = parse_cost(route["cost"], route["length"])
            for component in cost:
                for letter in component.options:
                    self.assertIn(letter, allowed, f"unexpected color in {route}")
        bundle = MapBundle.model_validate(raw)
        validate_bundle(bundle)

    def test_color_load_balanced(self):
        raw = self.gen.generate_bundle(4)
        load: Counter[str] = Counter({c: 0 for c in self.gen.ALL_COLORS})
        for route in raw["routes"]:
            cost = parse_cost(route["cost"], route["length"])
            for component in cost:
                if not component.is_grey():
                    for letter in component.options:
                        load[letter] += component.count
        self.assertLessEqual(max(load.values()) - min(load.values()), 10, f"load={dict(load)}")

    def test_ticket_values_in_range(self):
        raw = self.gen.generate_bundle(6)
        node_ids = {n["id"] for n in raw["nodes"]}
        self.assertTrue(raw["tickets"])
        for ticket in raw["tickets"]:
            self.assertGreaterEqual(ticket["value"], 6)
            self.assertLessEqual(ticket["value"], 22)
            self.assertIn(ticket["city1"], node_ids)
            self.assertIn(ticket["city2"], node_ids)

    def test_exports_and_route_ids(self):
        self.assertEqual(self.gen.ALL_COLORS, ("R", "B", "U", "G", "O", "P", "W", "Y"))
        self.assertAlmostEqual(sum(self.gen.DEFAULT_LENGTH_MIX.values()), 1.0)
        raw = self.gen.generate_bundle(7)
        ids = [r["id"] for r in raw["routes"]]
        self.assertEqual(len(ids), len(set(ids)))
        for route in raw["routes"]:
            prefix = f"{route['city1'].replace(' ', '_')}-{route['city2'].replace(' ', '_')}-"
            self.assertTrue(route["id"].startswith(prefix), f"bad id {route['id']}")
            self.assertTrue(route["id"][len(prefix):].isdigit(), f"bad suffix {route['id']}")

    def test_cli_writes_valid_bundle(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = Path(tmpdir) / "nested" / "gen_7.json"
            result = subprocess.run(
                [
                    sys.executable,
                    str(_MODULE),
                    "--seed",
                    "7",
                    "--counts",
                    "R=12,B=12,U=12,G=12,O=12,L=14",
                    "--out",
                    str(out_path),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(result.returncode, 0)
            data = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(data["id"], "gen_7")
            self.assertEqual(
                data["rules"]["decks"]["train"]["counts"],
                {"R": 12, "B": 12, "U": 12, "G": 12, "O": 12, "L": 14},
            )
            bundle = MapBundle.model_validate(data)
            validate_bundle(bundle)


if __name__ == "__main__":
    unittest.main()
