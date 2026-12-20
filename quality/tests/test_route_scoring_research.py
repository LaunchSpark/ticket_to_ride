from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
RESEARCH_DIR = REPO / "operations" / "research" / "route_scoring"
for _sub in ("services/native-runtime/src", "integrations", "applications"):
    _p = str(REPO / _sub)
    if _p not in sys.path:
        sys.path.insert(0, _p)

from ticket_to_ride.engine.game import Game  # noqa: E402
from ticket_to_ride.engine.state.decks import TrainCardDeck  # noqa: E402

_IMPORT_COLOR_COUNTS = dict(TrainCardDeck.COLOR_COUNTS)
_IMPORT_SCORE_TABLE = dict(Game.SCORE_TABLE)


def _load_research_module(name: str):
    path = RESEARCH_DIR / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class RouteScoringResearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if str(RESEARCH_DIR) not in sys.path:
            sys.path.insert(0, str(RESEARCH_DIR))
        cls.gs = _load_research_module("game_sweep")
        cls.fs = _load_research_module("force_sweep")

    def test_bots_and_removed_symbols(self):
        self.assertEqual(set(self.gs.BOTS.keys()), {"example", "no_face_up_loco"})
        self.assertTrue(self.gs.BOTS["example"].TAKE_FACE_UP_LOCOMOTIVES)
        self.assertFalse(self.gs.BOTS["no_face_up_loco"].TAKE_FACE_UP_LOCOMOTIVES)
        self.assertFalse(hasattr(self.gs, "LocoAwareExampleBot"))
        self.assertFalse(hasattr(self.gs, "GEN_DIR"))
        self.assertFalse(hasattr(self.gs, "SCORE_TABLE"))
        self.assertFalse((RESEARCH_DIR / "mapgen.py").exists())

    def test_play_one_on_generated_bundle(self):
        result = self.gs.play_one(
            {"deck": "col5", "map": "gen:1000", "seed": 1, "players": 3, "bot": "example"}
        )
        self.assertNotIn("error", result)
        self.assertIn("claims", result)
        self.assertIn("players", result)
        self.assertIn("game_turns", result)
        self.assertGreater(len(result["claims"]), 0)
        allowed_paid = set(self.gs.ALL_COLORS[:5]) | {"L"}
        expected_claim_keys = {
            "map", "deck", "bot", "seed", "player", "route_id", "length",
            "kind", "paid_color", "locos_used", "own_turn", "card_turns", "span",
        }
        for row in result["claims"]:
            self.assertEqual(set(row.keys()), expected_claim_keys)
            self.assertIn(row["kind"], {"colored", "grey"})
            self.assertIn(row["paid_color"], allowed_paid)

    def test_play_one_no_face_up_loco_bot(self):
        result = self.gs.play_one(
            {"deck": "classic", "map": "gen:1000", "seed": 2, "players": 3, "bot": "no_face_up_loco"}
        )
        self.assertNotIn("error", result)
        for p in result["players"]:
            self.assertEqual(p["face_up_locos"], 0)
            self.assertEqual(p["bot"], "no_face_up_loco")

    def test_play_one_real_map_keeps_explicit_score_table(self):
        bundle = self.gs.load_sweep_bundle("classic", self.gs.DECKS["col5"])
        self.assertEqual(bundle.rules.score_table_source, "explicit")
        self.assertEqual(bundle.rules.score_table[6], 15)
        self.assertEqual(bundle.rules.decks["train"].counts, self.gs.DECKS["col5"].counts())

    def test_play_forced_records_attempt(self):
        row = self.fs.play_forced(
            {
                "deck": "col5",
                "map": "gen:1000",
                "seed": 1,
                "players": 3,
                "length": 8,
                "mode": "dedicated",
            }
        )
        self.assertNotIn("error", row)
        self.assertIn(row["outcome"], {"claimed", "blocked", "unfinished"})
        expected_keys = {
            "deck", "map", "seed", "players", "length", "mode",
            "route_id", "color", "outcome", "claim_turn", "locos_used",
            "card_turns", "span", "other_claims_before", "own_turns_total",
            "score_forced", "score_opponents",
        }
        self.assertEqual(set(row.keys()), expected_keys)

    def test_no_class_patches(self):
        self.gs.play_one(
            {"deck": "col5", "map": "gen:1000", "seed": 1, "players": 3, "bot": "example"}
        )
        self.fs.play_forced(
            {
                "deck": "col5",
                "map": "gen:1000",
                "seed": 1,
                "players": 3,
                "length": 8,
                "mode": "dedicated",
            }
        )
        self.assertEqual(TrainCardDeck.COLOR_COUNTS, _IMPORT_COLOR_COUNTS)
        self.assertEqual(Game.SCORE_TABLE, _IMPORT_SCORE_TABLE)

    def test_force_sweep_skips_lengths_beyond_deck_cap(self):
        tasks, skipped = self.fs.build_tasks(
            ["classic", "loco0"], [4, 6, 8, 10], ["dedicated"], 2, 1, 3
        )
        self.assertEqual(skipped, 4)
        self.assertEqual(len(tasks), 12)
        self.assertEqual(
            [t["length"] for t in tasks if t["deck"] == "loco0"], [4, 4, 6, 6]
        )
        self.assertEqual(
            [t["length"] for t in tasks if t["deck"] == "classic"],
            [4, 4, 6, 6, 8, 8, 10, 10],
        )

    def test_analyze_generated_route_counts_uses_deck_counts(self):
        analyze = _load_research_module("analyze")
        offered = analyze.generated_route_counts(
            {
                "classic": self.gs.DECKS["classic"].counts(),
                "loco0": self.gs.DECKS["loco0"].counts(),
            },
            n_maps=4,
        )
        self.assertEqual(set(offered.keys()), {"classic", "loco0"})
        loco0_lengths = {int(k.split("|")[0]) for k in offered["loco0"]}
        classic_lengths = {int(k.split("|")[0]) for k in offered["classic"]}
        self.assertLessEqual(max(loco0_lengths), 7)
        self.assertGreater(max(classic_lengths), 7)
        for counts in offered.values():
            for avg in counts.values():
                self.assertGreater(avg, 0)


if __name__ == "__main__":
    unittest.main()
