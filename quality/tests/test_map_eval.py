from __future__ import annotations

import importlib.util
import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[2]
if str(REPO / "services" / "native-runtime" / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "services" / "native-runtime" / "src"))

from ticket_to_ride.engine.state.map_bundle import MapBundle, load_bundle
from quality.tests.fixtures.bundles import raw_bundle

_MODULE = REPO / "operations" / "research" / "map_eval.py"
_spec = importlib.util.spec_from_file_location("map_eval", _MODULE)
map_eval = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(map_eval)


class StructuralProfileTests(unittest.TestCase):
    def test_classic_descriptors(self):
        s = map_eval.structural_profile("classic")
        self.assertEqual(s["cities"], 36)
        self.assertEqual(s["routes"], 100)
        self.assertGreater(s["hop_diameter"], 3)
        self.assertEqual(s["ferry_routes"], 0)
        # official maps price tickets at ~1 point per train of distance
        self.assertAlmostEqual(s["ticket_value_per_train"], 1.0, delta=0.15)

    def test_europe_descriptors(self):
        s = map_eval.structural_profile("europe")
        self.assertEqual(s["cities"], 47)
        self.assertEqual(s["ferry_routes"], 13)
        self.assertEqual(s["tunnel_routes"], 18)
        self.assertAlmostEqual(s["ticket_value_per_train"], 1.0, delta=0.15)
        real_color_lengths: dict[str, int] = {}
        for route in map_eval.MapGraph(player_count=2, map_name="europe").routes:
            if route.color not in (None, "X"):
                real_color_lengths[route.color] = (
                    real_color_lengths.get(route.color, 0) + route.length
                )
        expected_spread = max(real_color_lengths.values()) - min(real_color_lengths.values())
        self.assertEqual(s["colored_length_spread"], expected_spread)


class GauntletTests(unittest.TestCase):
    def test_small_gauntlet_produces_sane_metrics(self):
        g = map_eval.gauntlet_profile("classic", games=4, seed_base=31000)
        self.assertEqual(g["games"], 4)
        self.assertGreater(g["routes_used_fraction"], 0.3)
        self.assertLessEqual(g["seat0_win_rate"], 1.0)
        self.assertGreater(g["claim_entropy"], 0.5)

    def test_most_contested_reports_claim_rate_per_game(self):
        g = map_eval.gauntlet_profile("classic", games=4, seed_base=31000)

        self.assertTrue(g["most_contested"])
        for hotspot in g["most_contested"]:
            self.assertIn("route", hotspot)
            self.assertIsInstance(hotspot["route"], str)
            self.assertGreater(hotspot["claim_rate"], 0.0)
            self.assertLessEqual(hotspot["claim_rate"], 1.0)

    def test_profile_and_descriptor_vector(self):
        profile = map_eval.map_profile("classic", games=2, seed_base=32000)
        vector = map_eval.descriptor_vector(profile)
        self.assertEqual(len(vector), 18)
        self.assertTrue(all(isinstance(v, float) for v in vector))

    def test_europe_gauntlet_handles_mixed_cost_routes(self):
        g = map_eval.gauntlet_profile("europe", games=1, seed_base=33000)
        self.assertEqual(g["games"], 1)
        self.assertTrue(all(isinstance(k, str) for k in g["color_demand"]))
        self.assertIn("mixed", g["color_demand"])

    def test_profile_tags_rules_and_modules(self):
        profile = map_eval.map_profile("europe", games=2)
        self.assertEqual(profile["modules"], ["tunnels"])
        self.assertEqual(profile["profile_schema_version"], 2)
        self.assertEqual(profile["rules_fingerprint"], load_bundle("europe").rules.fingerprint())
        self.assertTrue(profile["verified"])

    def test_disable_module_ablation(self):
        bundle = map_eval.bundle_without(load_bundle("europe"), {"tunnels"})
        profile = map_eval.map_profile("europe", games=2, bundle=bundle)
        self.assertEqual(profile["modules"], [])
        self.assertEqual(profile["rules_fingerprint"], bundle.rules.fingerprint())

    def test_in_memory_bundle_works_end_to_end_without_disk_map(self):
        data = raw_bundle(
            id="in_memory_only",
            tickets=[
                {"id": f"t{i:03d}", "city1": "A", "city2": "C", "value": 4}
                for i in range(1, 11)
            ],
            rules={"pieces": {"train": 5}},
        )
        bundle = MapBundle.model_validate(data)
        structural = map_eval.structural_profile("nonexistent_on_disk", bundle=bundle)
        self.assertEqual(structural["cities"], 3)
        self.assertEqual(structural["routes"], 3)
        self.assertEqual(structural["tickets"], 10)

        profile = map_eval.map_profile(
            "nonexistent_on_disk", games=1, seed_base=10, bundle=bundle
        )
        self.assertEqual(profile["structural"]["cities"], 3)
        self.assertEqual(profile["gameplay"]["games"], 1)
        self.assertEqual(profile["rules_fingerprint"], bundle.rules.fingerprint())

    def test_cli_disable_module_passes_ablated_bundle(self):
        captured = []
        with patch.object(map_eval, "append_profile", side_effect=captured.append), patch.object(
            sys,
            "argv",
            [
                "map_eval.py",
                "--maps",
                "europe",
                "--games",
                "1",
                "--seed-base",
                "20000",
                "--no-append",
                "--disable-module",
                "tunnels",
            ],
        ), patch.object(map_eval, "map_profile", wraps=map_eval.map_profile) as mock_profile, redirect_stdout(io.StringIO()):
            map_eval.main()
        self.assertEqual(captured, [])
        mock_profile.assert_called_once()
        bundle = mock_profile.call_args.kwargs["bundle"]
        self.assertNotIn("tunnels", bundle.rules.modules)


if __name__ == "__main__":
    unittest.main()
