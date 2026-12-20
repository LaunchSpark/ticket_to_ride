"""Tests for passengers module config, validation, and setup placement."""
from __future__ import annotations

from collections import Counter
import random
import unittest

from pydantic import ValidationError

from quality.tests.fixtures.bundles import raw_bundle
from ticket_to_ride.engine.modules.configs import BOT_SUPPORT_REQUIRED, MODULE_CONFIGS
from ticket_to_ride.engine.player import Player
from ticket_to_ride.engine.replay import ScriptedBot
from ticket_to_ride.engine.state.decks import TicketDeck, TrainCardDeck
from ticket_to_ride.engine.state.game_context import GameContext
from ticket_to_ride.engine.state.map_bundle import MapBundle, MapBundleError, validate_bundle
from ticket_to_ride.engine.state.views import GlobalPublicView, PlayerView

CONFIG = {
    "colors": {"R": 3, "B": 3},
    "city_slots": {"A": 2, "B": 1, "C": 2},
    "rank_points": [20, 10],
}


def _passengers_bundle(**config_overrides) -> MapBundle:
    cfg = {**CONFIG, **config_overrides}
    return MapBundle.model_validate(
        raw_bundle(rules={"modules": {"passengers": cfg}})
    )


class PassengersConfigAndValidationTests(unittest.TestCase):
    def test_unknown_city_rejected(self):
        bundle = _passengers_bundle(city_slots={"Z": 1})
        with self.assertRaisesRegex(MapBundleError, "passengers: unknown city 'Z'"):
            validate_bundle(bundle)

    def test_oversubscribed_bag_rejected(self):
        bundle = _passengers_bundle(city_slots={"A": 3, "B": 2, "C": 2})
        with self.assertRaisesRegex(
            ValueError, "passengers: city_slots need 7 passengers but colors hold 6"
        ):
            validate_bundle(bundle)

    def test_empty_rank_points_rejected(self):
        with self.assertRaises(ValidationError) as ctx:
            _passengers_bundle(rank_points=[])
        self.assertIn("rank_points", str(ctx.exception))

    def test_empty_and_non_positive_colors_rejected(self):
        for bad in ({}, {"R": 0}, {"R": -1}):
            with self.assertRaises(ValidationError) as ctx:
                _passengers_bundle(colors=bad)
            self.assertIn("colors", str(ctx.exception))

    def test_empty_and_non_positive_city_slots_rejected(self):
        for bad in ({}, {"A": 0}, {"A": -2}):
            with self.assertRaises(ValidationError) as ctx:
                _passengers_bundle(city_slots=bad)
            self.assertIn("city_slots", str(ctx.exception))

    def test_tie_rule_default_and_validation(self):
        default_bundle = _passengers_bundle()
        self.assertEqual(default_bundle.rules.modules["passengers"].tie_rule, "dense")
        skip_bundle = _passengers_bundle(tie_rule="skip")
        self.assertEqual(skip_bundle.rules.modules["passengers"].tie_rule, "skip")
        with self.assertRaises(ValidationError):
            _passengers_bundle(tie_rule="average")

    def test_config_is_frozen_and_forbids_extra_fields(self):
        cfg = _passengers_bundle().rules.modules["passengers"]
        with self.assertRaises(ValidationError):
            cfg.tie_rule = "skip"
        with self.assertRaises(ValidationError):
            _passengers_bundle(unexpected=True)

    def test_passengers_registered_and_requires_bot_support(self):
        self.assertIn("passengers", MODULE_CONFIGS)
        self.assertIn("passengers", BOT_SUPPORT_REQUIRED)
        bundle = _passengers_bundle()
        validate_bundle(bundle)
        self.assertIn("passengers", bundle.required_capabilities())


class PassengersSetupTests(unittest.TestCase):
    def test_setup_fills_slots_deterministically(self):
        bundle = _passengers_bundle()
        a = GameContext(["p0", "p1"], bundle=bundle, seed=5).module_state["passengers"]
        b = GameContext(["p0", "p1"], bundle=bundle, seed=5).module_state["passengers"]
        self.assertEqual(a, b)
        self.assertEqual(
            {c: sum(v.values()) for c, v in a["cities"].items()},
            {"A": 2, "B": 1, "C": 2},
        )
        self.assertEqual(a["held"], {"p0": Counter(), "p1": Counter()})
        for counts in a["cities"].values():
            self.assertIsInstance(counts, Counter)
        for counts in a["held"].values():
            self.assertIsInstance(counts, Counter)

    def test_setup_uses_context_rng_after_decks_and_tickets(self):
        bundle = _passengers_bundle(
            colors={"Y": 2, "R": 2, "B": 2},
            city_slots={"C": 2, "A": 2, "B": 1},
        )
        seed = 11
        ctx = GameContext(["p0", "p1"], bundle=bundle, seed=seed)

        # Replay the exact RNG sequence expected after decks and tickets.
        rng = random.Random(seed)
        for spec in bundle.rules.decks.values():
            TrainCardDeck(rng=rng, spec=spec)
        TicketDeck(bundle, rng=rng)
        bag = sorted(Counter(bundle.rules.modules["passengers"].colors).elements())
        rng.shuffle(bag)
        expected_cities = {
            "A": Counter(bag[0:2]),
            "B": Counter(bag[2:3]),
            "C": Counter(bag[3:5]),
        }

        state = ctx.module_state["passengers"]
        self.assertEqual(state["cities"], expected_cities)
        # Leftover 6th passenger is discarded (only 5 placed across cities).
        self.assertEqual(sum(sum(c.values()) for c in state["cities"].values()), 5)

    def test_setup_initializes_score_term_and_stores_context(self):
        bundle = _passengers_bundle()
        ctx = GameContext(["p0", "p1"], bundle=bundle, seed=5)
        self.assertEqual(ctx.score_parts["p0"]["passengers"], 0)
        self.assertEqual(ctx.score_parts["p1"]["passengers"], 0)
        self.assertIs(ctx.modules[0]._context, ctx)
        self.assertEqual(ctx.modules[0].score_term_names, ("passengers",))

    def test_public_state_returns_plain_dict_copies(self):
        bundle = _passengers_bundle()
        ctx = GameContext(["p0", "p1"], bundle=bundle, seed=5)
        players = [
            Player("p0", ScriptedBot([]), "p0", "red"),
            Player("p1", ScriptedBot([]), "p1", "blue"),
        ]
        for pl in players:
            pl.attach(ctx, players)

        pub = GlobalPublicView(ctx, players).module_public["passengers"]
        self.assertEqual(set(pub.keys()), {"cities", "held"})
        for counts in pub["cities"].values():
            self.assertIs(type(counts), dict)
        for counts in pub["held"].values():
            self.assertIs(type(counts), dict)

        pub["cities"]["A"]["Z"] = 99
        pub["held"]["p0"]["Z"] = 99
        self.assertNotIn("Z", ctx.module_state["passengers"]["cities"]["A"])
        self.assertNotIn("Z", ctx.module_state["passengers"]["held"]["p0"])

        view = PlayerView("p0", ctx, players)
        self.assertEqual(view.module_private["passengers"], {})
        self.assertEqual(
            view.module_public["passengers"]["cities"],
            {c: dict(v) for c, v in ctx.module_state["passengers"]["cities"].items()},
        )

    def test_classic_unaffected(self):
        ctx = GameContext(["p0", "p1"], map_name="classic", seed=5)
        self.assertNotIn("passengers", ctx.module_state)
        self.assertNotIn("passengers", ctx.score_parts["p0"])


if __name__ == "__main__":
    unittest.main()
