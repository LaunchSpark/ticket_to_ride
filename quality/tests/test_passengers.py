"""Tests for passengers module config, validation, and setup placement."""
from __future__ import annotations

from collections import Counter
import importlib.util
import json
from pathlib import Path
import random
import sys
from types import SimpleNamespace
import unittest

from pydantic import ValidationError

REPO = Path(__file__).resolve().parents[2]
for extra in (REPO / "applications", REPO / "integrations"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from external.bots.qualifier_bot import QualifierBot
from external.bots.random_bot import RandomBot
from notebook_harness.game_runner import initialize_game
from quality.tests.fixtures.bundles import raw_bundle
from ticket_to_ride.engine.actions import ClaimRoute, TakePassenger
from ticket_to_ride.engine.modules import ClaimResolution
from ticket_to_ride.engine.modules.configs import BOT_SUPPORT_REQUIRED, MODULE_CONFIGS, PassengersConfig
from ticket_to_ride.engine.modules.passengers import passenger_points
from ticket_to_ride.engine.player import Player
from ticket_to_ride.engine.replay import (
    ScriptedBot,
    action_from_dict,
    action_to_dict,
    record_of,
    replay_game,
)
from ticket_to_ride.engine.state.decks import TicketDeck, TrainCardDeck
from ticket_to_ride.engine.state.game_context import GameContext
from ticket_to_ride.engine.state.map import Route
from ticket_to_ride.engine.state.map_bundle import MapBundle, MapBundleError, load_bundle, validate_bundle
from ticket_to_ride.engine.state.views import GlobalPublicView, PlayerView

_MAP_EVAL_SPEC = importlib.util.spec_from_file_location(
    "map_eval", REPO / "operations" / "research" / "map_eval.py"
)
map_eval = importlib.util.module_from_spec(_MAP_EVAL_SPEC)
_MAP_EVAL_SPEC.loader.exec_module(map_eval)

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

    def test_setup_initializes_score_term_without_caching_context(self):
        bundle = _passengers_bundle()
        ctx = GameContext(["p0", "p1"], bundle=bundle, seed=5)
        self.assertEqual(ctx.score_parts["p0"]["passengers"], 0)
        self.assertEqual(ctx.score_parts["p1"]["passengers"], 0)
        self.assertFalse(hasattr(ctx.modules[0], "_context"))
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


class PickFirstBot:
    """Test stub wrapping RandomBot and answering passenger_pickup with legal[0]."""

    def __init__(self) -> None:
        self._inner = RandomBot()

    def set_player(self, player) -> None:
        self._inner.set_player(player)

    def act(self, view, legal_actions):
        if view.decision == "passenger_pickup":
            return legal_actions[0]
        return self._inner.act(view, legal_actions)


def _claim_resolution(
    route: Route, choose, context: GameContext, player_id: str = "p0"
) -> ClaimResolution:
    return ClaimResolution(
        player_id=player_id,
        route=route,
        action=ClaimRoute(route.route_id, "R", 0),
        spend=Counter(R=route.length),
        hand=Counter(R=route.length),
        deck=TrainCardDeck(rng=random.Random(1)),
        choose=choose,
        context=context,
    )


class PassengerScoringTests(unittest.TestCase):
    def test_dense_ties(self):
        held = {"p0": {"R": 3}, "p1": {"R": 3}, "p2": {"R": 1}, "p3": {}}
        self.assertEqual(
            passenger_points(held, (20, 10), "dense"),
            {"p0": 20, "p1": 20, "p2": 10, "p3": 0},
        )

    def test_skip_ties(self):
        held = {"p0": {"R": 3}, "p1": {"R": 3}, "p2": {"R": 1}, "p3": {}}
        self.assertEqual(
            passenger_points(held, (20, 10), "skip"),
            {"p0": 20, "p1": 20, "p2": 0, "p3": 0},
        )

    def test_skip_ties_second_place_tie_and_zero_never_scores(self):
        held = {"p0": {"R": 4}, "p1": {"R": 2}, "p2": {"R": 2}, "p3": {"R": 0}}
        self.assertEqual(
            passenger_points(held, (20, 10, 5), "skip"),
            {"p0": 20, "p1": 10, "p2": 10, "p3": 0},
        )
        self.assertEqual(
            passenger_points({"p0": {}, "p1": {"R": 1}}, (20, 10), "dense"),
            {"p0": 0, "p1": 20},
        )
        self.assertEqual(
            passenger_points({"p0": {"R": 2}, "p1": {}}, (20, 10), "skip"),
            {"p0": 20, "p1": 0},
        )

    def test_points_sum_over_colors(self):
        held = {"p0": {"R": 2, "B": 1}, "p1": {"B": 2}}
        self.assertEqual(
            passenger_points(held, (20, 10), "dense"),
            {"p0": 30, "p1": 20},
        )

    def test_unknown_tie_rule_raises(self):
        with self.assertRaises(ValueError):
            passenger_points({"p0": {"R": 1}}, (20, 10), "average")

    def test_live_score_drops_when_overtaken(self):
        bundle = _passengers_bundle(rank_points=[20, 10], tie_rule="dense")
        ctx = GameContext(["p0", "p1"], bundle=bundle, seed=5)
        mod = ctx.modules[0]
        held = ctx.module_state["passengers"]["held"]
        held["p0"]["R"] = 2
        held["p1"]["R"] = 1
        self.assertEqual(mod.score_terms(ctx, "p0", False)["passengers"], 20)
        held["p1"]["R"] = 3
        self.assertEqual(mod.score_terms(ctx, "p0", False)["passengers"], 10)
        self.assertEqual(mod.score_terms(ctx, "p1", False)["passengers"], 20)


class PassengerPickupTests(unittest.TestCase):
    def test_single_color_taken_without_decision(self):
        bundle = _passengers_bundle()
        ctx = GameContext(["p0", "p1"], bundle=bundle, seed=5)
        state = ctx.module_state["passengers"]
        state["cities"] = {"A": Counter({"R": 1}), "B": Counter()}

        def fail_choose(*args, **kwargs):
            self.fail("choose should not be called when only one color is available")

        route = ctx.get_map().route_by_id("A-B-1")
        ctx.modules[0].after_claim(_claim_resolution(route, fail_choose, ctx))
        self.assertEqual(state["held"]["p0"]["R"], 1)
        self.assertEqual(state["cities"]["A"], Counter())
        self.assertNotIn("R", state["cities"]["A"])

    def test_multiple_colors_ask_with_sorted_legal_actions(self):
        bundle = _passengers_bundle()
        ctx = GameContext(["p0", "p1"], bundle=bundle, seed=5)
        state = ctx.module_state["passengers"]
        state["cities"] = {"A": Counter({"R": 1, "B": 1}), "B": Counter()}
        calls = []

        def fake_choose(legal, decision, **info):
            calls.append((legal, decision, info))
            return legal[0]

        route = ctx.get_map().route_by_id("A-B-1")
        ctx.modules[0].after_claim(_claim_resolution(route, fake_choose, ctx))
        self.assertEqual(
            calls,
            [
                (
                    [TakePassenger("A", "B"), TakePassenger("A", "R")],
                    "passenger_pickup",
                    {"city": "A", "available": {"B": 1, "R": 1}},
                )
            ],
        )
        self.assertEqual(state["held"]["p0"], Counter({"B": 1}))
        self.assertEqual(state["cities"]["A"], Counter({"R": 1}))

    def test_empty_end_city_asks_nothing(self):
        bundle = _passengers_bundle()
        ctx = GameContext(["p0", "p1"], bundle=bundle, seed=5)
        state = ctx.module_state["passengers"]
        state["cities"] = {"A": Counter(), "B": Counter()}

        def fail_choose(*args, **kwargs):
            self.fail("choose should not be called when end cities have no passengers")

        route = ctx.get_map().route_by_id("A-B-1")
        ctx.modules[0].after_claim(_claim_resolution(route, fail_choose, ctx))
        self.assertEqual(state["held"]["p0"], Counter())

    def test_end_cities_processed_in_city1_then_city2_order(self):
        bundle = _passengers_bundle()
        ctx = GameContext(["p0", "p1"], bundle=bundle, seed=5)
        state = ctx.module_state["passengers"]
        state["cities"] = {
            "A": Counter({"R": 1, "B": 1}),
            "B": Counter({"R": 2, "B": 1}),
        }
        asked_cities = []

        def fake_choose(legal, decision, **info):
            asked_cities.append((info["city"], decision, info["available"]))
            return legal[-1]

        route = ctx.get_map().route_by_id("A-B-1")
        ctx.modules[0].after_claim(_claim_resolution(route, fake_choose, ctx))
        self.assertEqual(
            asked_cities,
            [
                ("A", "passenger_pickup", {"B": 1, "R": 1}),
                ("B", "passenger_pickup", {"B": 1, "R": 2}),
            ],
        )
        self.assertEqual(state["held"]["p0"], Counter({"R": 2}))
        self.assertEqual(state["cities"]["A"], Counter({"B": 1}))
        self.assertEqual(state["cities"]["B"], Counter({"B": 1, "R": 1}))


class PassengerReplayTests(unittest.TestCase):
    def test_take_passenger_round_trips(self):
        action = TakePassenger("A", "R")
        self.assertEqual(action_from_dict(action_to_dict(action)), action)
        encoded = json.loads(json.dumps(action_to_dict(action)))
        self.assertEqual(action_from_dict(encoded), action)

    def test_passenger_game_replays_exactly(self):
        passenger_bundle = MapBundle.model_validate(
            {
                "schema_version": 1,
                "id": "passenger_replay",
                "meta": {
                    "name": "Passenger Replay",
                    "players": {"min": 2, "max": 5},
                    "source": "generated",
                    "verified": False,
                    "notes": "",
                },
                "rules": {
                    "pieces": {"train": 6},
                    "modules": {
                        "passengers": {
                            "colors": {"R": 6, "B": 6, "G": 6},
                            "city_slots": {
                                "C1": 3, "C2": 3, "C3": 3,
                                "C4": 3, "C5": 3, "C6": 3,
                            },
                            "rank_points": [20, 10],
                            "tie_rule": "skip",
                        }
                    },
                },
                "nodes": [{"id": f"C{i}", "kind": "city"} for i in range(1, 7)],
                "routes": [
                    {"id": "C1-C2-1", "city1": "C1", "city2": "C2", "length": 2, "cost": "2R"},
                    {"id": "C2-C3-1", "city1": "C2", "city2": "C3", "length": 2, "cost": "2U"},
                    {"id": "C3-C4-1", "city1": "C3", "city2": "C4", "length": 2, "cost": "2G"},
                    {"id": "C4-C5-1", "city1": "C4", "city2": "C5", "length": 2, "cost": "2Y"},
                    {"id": "C5-C6-1", "city1": "C5", "city2": "C6", "length": 2, "cost": "2B"},
                    {"id": "C6-C1-1", "city1": "C6", "city2": "C1", "length": 2, "cost": "2W"},
                    {"id": "C1-C4-1", "city1": "C1", "city2": "C4", "length": 2, "cost": "2X"},
                    {"id": "C2-C5-1", "city1": "C2", "city2": "C5", "length": 2, "cost": "2X"},
                ],
                "tickets": [
                    {"id": "t001", "city1": "C1", "city2": "C4", "value": 5},
                    {"id": "t002", "city1": "C2", "city2": "C5", "value": 5},
                    {"id": "t003", "city1": "C3", "city2": "C6", "value": 5},
                    {"id": "t004", "city1": "C1", "city2": "C3", "value": 4},
                    {"id": "t005", "city1": "C2", "city2": "C4", "value": 4},
                    {"id": "t006", "city1": "C4", "city2": "C6", "value": 4},
                    {"id": "t007", "city1": "C1", "city2": "C5", "value": 6},
                    {"id": "t008", "city1": "C2", "city2": "C6", "value": 6},
                ],
            }
        )
        validate_bundle(passenger_bundle)
        random.seed(7)
        harness = initialize_game(
            [PickFirstBot(), PickFirstBot()],
            bundle=passenger_bundle,
            seed=7,
        )
        harness.play()
        self.assertTrue(
            any(
                isinstance(action, TakePassenger)
                for _, action in harness.game.context.action_log
            )
        )
        self.assertTrue(
            any(
                sum(counts.values()) > 0
                for counts in harness.game.context.module_state["passengers"]["held"].values()
            )
        )
        replayed = replay_game(record_of(harness.game), bundle=passenger_bundle)
        self.assertEqual(replayed.context.scores, harness.game.context.scores)
        self.assertEqual(
            replayed.context.module_state["passengers"],
            harness.game.context.module_state["passengers"],
        )
        self.assertEqual(
            replayed.context.action_log,
            harness.game.context.action_log,
        )


class QualifierPassengerSupportTests(unittest.TestCase):
    def test_qualifier_picks_color_with_largest_gain(self):
        bot = QualifierBot()
        cfg = PassengersConfig(
            colors={"R": 5, "B": 5},
            city_slots={"A": 2},
            rank_points=(20, 10),
            tie_rule="dense",
        )
        view = SimpleNamespace(
            player_id="me",
            decision="passenger_pickup",
            decision_info={"city": "A", "available": {"R": 1, "B": 1}},
            module_public={
                "passengers": {
                    "cities": {"A": {"R": 1, "B": 1}},
                    "held": {"me": {"R": 1}, "opp": {"R": 2, "B": 1}},
                }
            },
            rules=SimpleNamespace(modules={"passengers": cfg}),
        )
        legal = [TakePassenger("A", "B"), TakePassenger("A", "R")]
        # R: 1->2 ties for first, 10->20 (+10). B: 0->1 ties for first, 0->20 (+20).
        self.assertEqual(bot.act(view, legal), TakePassenger("A", "B"))
        # Order independence: even with R first in legal_actions, B wins on gain.
        self.assertEqual(bot.act(view, list(reversed(legal))), TakePassenger("A", "B"))

    def test_qualifier_breaks_passenger_ties_alphabetically(self):
        bot = QualifierBot()
        cfg = PassengersConfig(
            colors={"red": 5, "blue": 5, "yellow": 5},
            city_slots={"A": 3},
            rank_points=(20, 10),
            tie_rule="skip",
        )
        view = SimpleNamespace(
            player_id="me",
            decision="passenger_pickup",
            decision_info={"city": "A", "available": {"yellow": 1, "red": 1, "blue": 1}},
            module_public={
                "passengers": {
                    "cities": {"A": {"yellow": 1, "red": 1, "blue": 1}},
                    "held": {"me": {}, "opp": {}},
                }
            },
            rules=SimpleNamespace(modules={"passengers": cfg}),
        )
        legal = [
            TakePassenger("A", "yellow"),
            TakePassenger("A", "red"),
            TakePassenger("A", "blue"),
        ]
        self.assertEqual(bot.act(view, legal), TakePassenger("A", "blue"))

    def test_qualifier_finishes_germany_with_passengers(self):
        harness = initialize_game(
            [QualifierBot(), QualifierBot()],
            map_name="germany",
            seed=11,
            enforce_capabilities=True,
        )
        harness.play()
        held = harness.game.context.module_state["passengers"]["held"]
        self.assertTrue(any(sum(c.values()) for c in held.values()))

    def test_qualifier_plays_germany_with_passengers_ablated(self):
        bundle = map_eval.bundle_without(load_bundle("germany"), {"passengers"})
        harness = initialize_game(
            [QualifierBot(), QualifierBot()],
            bundle=bundle,
            seed=11,
            enforce_capabilities=True,
        )
        harness.play()
        self.assertNotIn("passengers", harness.game.context.module_state)


if __name__ == "__main__":
    unittest.main()
