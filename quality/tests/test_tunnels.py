"""Tests for the module framework, tunnel configuration, and tunnel actions."""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import random
import shutil
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from pydantic import ValidationError

REPO = Path(__file__).resolve().parents[2]
for extra in (REPO / "applications", REPO / "integrations"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from external.bots.qualifier_bot import QualifierBot
from external.bots.random_bot import RandomBot
from notebook_harness.game_runner import initialize_game
from quality.tests.fixtures.bundles import raw_bundle, write_bundle
from ticket_to_ride.engine.actions import AbortTunnel, ClaimRoute, PayTunnel
from ticket_to_ride.engine.legacy_adapter import LegacyBotAdapter
from ticket_to_ride.engine.modules import ClaimResolution, Module, build_modules
from ticket_to_ride.engine.modules.configs import BOT_SUPPORT_REQUIRED, TunnelsConfig
from ticket_to_ride.engine.modules.tunnels import (
    TunnelsModule,
    legal_tunnel_actions,
    tunnel_surcharge,
)
from ticket_to_ride.engine.player import Player
from ticket_to_ride.engine.replay import (
    ScriptedBot,
    action_from_dict,
    action_to_dict,
    record_of,
    replay_game,
)
from ticket_to_ride.engine.state.decks import TrainCardDeck
from ticket_to_ride.engine.state.game_context import GameContext
from ticket_to_ride.engine.state.map import Route
from ticket_to_ride.engine.state.map_bundle import MapBundle, Rules
from ticket_to_ride.engine.state.views import PlayerView


class TunnelSurchargeTests(unittest.TestCase):
    def test_surcharge_counts_used_colors_and_locomotives(self):
        self.assertEqual(
            tunnel_surcharge(Counter(R=2), ["R", "L", "B"]),
            Counter(R=1, L=1),
        )

    def test_all_locomotive_payment_only_counts_locomotives(self):
        self.assertEqual(
            tunnel_surcharge(Counter(L=2), ["R", "L", "R"]),
            Counter(L=1),
        )

    def test_surcharge_counts_multiple_spent_colors_and_ignores_zeros(self):
        spend = Counter(R=1, U=2, B=0)
        self.assertEqual(
            tunnel_surcharge(spend, ["R", "B", "U"]),
            Counter(R=1, U=1),
        )


class LegalTunnelActionsTests(unittest.TestCase):
    def test_legal_payments_sorted_cheapest_first_abort_last(self):
        legal = legal_tunnel_actions(Counter(R=1, L=2), Counter(R=1, L=1))
        self.assertEqual(
            legal,
            [
                PayTunnel((("L", 1), ("R", 1))),
                PayTunnel((("L", 2),)),
                AbortTunnel(),
            ],
        )

    def test_only_abort_when_unaffordable(self):
        self.assertEqual(legal_tunnel_actions(Counter(), Counter(R=1)), [AbortTunnel()])

    def test_locomotive_surcharge_cannot_be_paid_with_color(self):
        self.assertEqual(
            legal_tunnel_actions(Counter(R=5, U=5), Counter(L=1)),
            [AbortTunnel()],
        )

    def test_multi_color_surcharge_sorts_by_locomotives_then_extra(self):
        legal = legal_tunnel_actions(Counter(R=1, U=1, L=1), Counter(R=1, U=1))
        self.assertEqual(
            legal,
            [
                PayTunnel((("R", 1), ("U", 1))),
                PayTunnel((("L", 1), ("R", 1))),
                PayTunnel((("L", 1), ("U", 1))),
                AbortTunnel(),
            ],
        )


class TunnelReplayAndConfigTests(unittest.TestCase):
    def test_tunnel_actions_round_trip_through_replay_dicts(self):
        action = PayTunnel((("L", 1), ("R", 1)))
        self.assertEqual(action_from_dict(action_to_dict(action)), action)
        encoded = json.loads(json.dumps(action_to_dict(action)))
        self.assertEqual(action_from_dict(encoded), action)
        abort = AbortTunnel()
        self.assertEqual(action_from_dict(action_to_dict(abort)), abort)

    def test_tunnels_module_config_validates(self):
        bundle = MapBundle.model_validate(
            raw_bundle(rules={"modules": {"tunnels": {"reveal": 2}}})
        )
        self.assertEqual(bundle.rules.modules["tunnels"].reveal, 2)

        default_bundle = MapBundle.model_validate(
            raw_bundle(rules={"modules": {"tunnels": {}}})
        )
        self.assertEqual(default_bundle.rules.modules["tunnels"], TunnelsConfig(reveal=3))
        self.assertIn("tunnels", BOT_SUPPORT_REQUIRED)

        with self.assertRaises(ValidationError):
            MapBundle.model_validate(
                raw_bundle(rules={"modules": {"tunnels": {"reveal": 0}}})
            )
        with self.assertRaises(ValidationError):
            MapBundle.model_validate(
                raw_bundle(rules={"modules": {"tunnels": {"bogus": 1}}})
            )


class ModuleFrameworkAndAdapterTests(unittest.TestCase):
    def test_build_modules_and_default_resolve_claim(self):
        self.assertEqual(build_modules(Rules()), [])
        rules = Rules.model_validate({"modules": {"tunnels": {"reveal": 3}}})
        modules = build_modules(rules)
        self.assertEqual(len(modules), 1)
        mod = modules[0]
        self.assertIsInstance(mod, Module)
        self.assertIsInstance(mod, TunnelsModule)
        self.assertEqual(mod.name, "tunnels")
        self.assertTrue(mod.requires_bot_support)

        claim = ClaimResolution(
            player_id="p0",
            route=Route("A", "B", 2, "R", "A-B-1", is_tunnel=True),
            action=ClaimRoute("A-B-1", "R", 0),
            spend=Counter(R=2),
            hand=Counter(),
            deck=TrainCardDeck(),
            choose=lambda legal, decision, **info: legal[0],
            context=GameContext(["p0", "p1"], map_name="classic", seed=1),
        )
        self.assertTrue(Module(None).resolve_claim(claim))

    def test_legacy_adapter_tunnel_surcharge_picks_first_legal_action(self):
        adapter = LegacyBotAdapter(SimpleNamespace(set_player=lambda p: None))
        legal = [PayTunnel((("R", 1),)), AbortTunnel()]
        view = SimpleNamespace(decision="tunnel_surcharge")
        self.assertEqual(adapter.act(view, legal), PayTunnel((("R", 1),)))
        self.assertEqual(adapter.act(view, [AbortTunnel()]), AbortTunnel())


def _tunnel_game(hand, reveal, script, *, rules=None, route_opts=None):
    if rules is None:
        rules = {"modules": {"tunnels": {}}}
    if route_opts is None:
        route_opts = {"tunnel": True}
    path = write_bundle(
        [
            ("A", "B", 2, "2R", route_opts),
            ("B", "C", 1, "1X"),
        ],
        rules=rules,
    )
    try:
        ctx = GameContext(["p0", "p1"], map_name=str(path), seed=1)
    finally:
        shutil.rmtree(path.parent, ignore_errors=True)
    p0 = Player("p0", ScriptedBot(script), "p0", "red")
    p1 = Player("p1", ScriptedBot([]), "p1", "blue")
    p0.attach(ctx, [p0, p1])
    p1.attach(ctx, [p0, p1])
    p0._Player__train_hand.update(hand)
    ctx.get_train_deck()._deck.extend(reversed(reveal))
    p0.take_turn()
    return p0, ctx


class _RecordingBot:
    def __init__(self, script):
        self._script = list(script)
        self.views = []

    def set_player(self, player):
        self.player = player

    def act(self, view, legal_actions):
        self.views.append(view)
        return self._script.pop(0)


class _TunnelStubBot:
    def __init__(self, seed: int):
        self._rng = random.Random(seed)

    def set_player(self, player):
        self.player = player

    def act(self, view, legal_actions):
        if view.decision == "tunnel_surcharge":
            return legal_actions[0]
        claims = [a for a in legal_actions if isinstance(a, ClaimRoute)]
        if claims:
            return self._rng.choice(claims)
        return self._rng.choice(legal_actions)


class TunnelClaimFlowTests(unittest.TestCase):
    def test_no_surcharge_claims_without_decision(self):
        with patch(
            "ticket_to_ride.engine.modules.tunnels.legal_tunnel_actions",
            side_effect=AssertionError("should not be called on empty surcharge"),
        ):
            p, ctx = _tunnel_game({"R": 2}, ["B", "G", "W"], [ClaimRoute("A-B-1", "R", 0)])
        self.assertEqual(ctx.get_map().route_by_id("A-B-1").claimed_by, "p0")
        self.assertEqual(len(ctx.action_log), 1)
        self.assertEqual(p.get_hand()["R"], 0)
        self.assertEqual(sorted(ctx.get_train_deck().get_discard_pile()[-5:]), ["B", "G", "R", "R", "W"])

    def test_revealed_cards_discarded_even_when_choose_raises(self):
        deck = TrainCardDeck(rng=random.Random(1))
        deck._deck.extend(reversed(["R", "G", "W"]))
        before_discard = Counter(deck.get_discard_pile())

        def boom(*args, **kwargs):
            raise RuntimeError("bot failed")

        claim = ClaimResolution(
            player_id="p0",
            route=Route("A", "B", 2, "R", "A-B-1", is_tunnel=True),
            action=ClaimRoute("A-B-1", "R", 0),
            spend=Counter(R=2),
            hand=Counter(R=3),
            deck=deck,
            choose=boom,
            context=GameContext(["p0", "p1"], map_name="classic", seed=1),
        )
        mod = TunnelsModule(TunnelsConfig())
        with self.assertRaises(RuntimeError):
            mod.resolve_claim(claim)
        added = Counter(deck.get_discard_pile()) - before_discard
        self.assertEqual(added, Counter({"R": 1, "G": 1, "W": 1}))

    def test_pay_surcharge(self):
        p, ctx = _tunnel_game(
            {"R": 3},
            ["R", "G", "W"],
            [ClaimRoute("A-B-1", "R", 0), PayTunnel((("R", 1),))],
        )
        self.assertEqual(p.get_hand()["R"], 0)
        self.assertEqual(ctx.get_map().route_by_id("A-B-1").claimed_by, "p0")
        self.assertEqual(len(ctx.action_log), 2)
        self.assertEqual(
            sorted(ctx.get_train_deck().get_discard_pile()[-6:]),
            ["G", "R", "R", "R", "R", "W"],
        )

    def test_abort_when_surcharge_unaffordable(self):
        p, ctx = _tunnel_game(
            {"R": 2},
            ["R", "R", "W"],
            [ClaimRoute("A-B-1", "R", 0), AbortTunnel()],
        )
        self.assertEqual(p.get_hand()["R"], 2)
        self.assertIsNone(ctx.get_map().route_by_id("A-B-1").claimed_by)
        self.assertEqual(sorted(ctx.get_train_deck().get_discard_pile()[-3:]), ["R", "R", "W"])

    def test_decision_view_carries_reveal(self):
        path = write_bundle(
            [("A", "B", 2, "2R", {"tunnel": True}), ("B", "C", 1, "1X")],
            rules={"modules": {"tunnels": {}}},
        )
        try:
            ctx = GameContext(["p0", "p1"], map_name=str(path), seed=1)
        finally:
            shutil.rmtree(path.parent, ignore_errors=True)
        bot = _RecordingBot([ClaimRoute("A-B-1", "R", 0), PayTunnel((("R", 1),))])
        p0 = Player("p0", bot, "p0", "red")
        p1 = Player("p1", ScriptedBot([]), "p1", "blue")
        p0.attach(ctx, [p0, p1])
        p1.attach(ctx, [p0, p1])
        p0._Player__train_hand.update({"R": 3})
        ctx.get_train_deck()._deck.extend(reversed(["R", "G", "W"]))

        p0.take_turn()

        self.assertEqual(len(bot.views), 2)
        self.assertEqual(bot.views[0].decision, "turn")
        self.assertEqual(bot.views[0].decision_info, {})
        surcharge_view = bot.views[1]
        self.assertEqual(surcharge_view.decision, "tunnel_surcharge")
        self.assertEqual(surcharge_view.decision_info["route_id"], "A-B-1")
        self.assertEqual(surcharge_view.decision_info["reveal"], ["R", "G", "W"])
        self.assertEqual(surcharge_view.decision_info["surcharge"], {"R": 1})

    def test_reveal_with_exhausted_piles_reveals_fewer(self):
        deck = TrainCardDeck(rng=random.Random(1))
        deck._deck[:] = ["R"]
        deck._discard_pile.clear()
        self.assertEqual(deck.reveal(3), ["R"])
        self.assertEqual(deck.reveal(3), [])

        deck._deck[:] = ["B"]
        deck._discard_pile[:] = ["G", "W"]
        revealed = deck.reveal(3)
        self.assertEqual(revealed[0], "B")
        self.assertEqual(sorted(revealed), ["B", "G", "W"])
        self.assertEqual(deck.get_discard_pile(), [])

    def test_tunnel_game_replays_exactly(self):
        routes = [
            ("C1", "C2", 2, "2R", {"tunnel": True}),
            ("C2", "C3", 2, "2U", {"tunnel": True}),
            ("C3", "C4", 2, "2G", {"tunnel": True}),
            ("C4", "C5", 2, "2Y"),
            ("C5", "C6", 2, "2B"),
            ("C6", "C1", 2, "2W"),
            ("C1", "C4", 3, "3X"),
            ("C2", "C5", 3, "3X"),
        ]
        tickets = [
            ("C1", "C4", 5),
            ("C2", "C5", 5),
            ("C3", "C6", 5),
            ("C1", "C3", 4),
            ("C2", "C4", 4),
            ("C4", "C6", 4),
            ("C1", "C5", 6),
            ("C2", "C6", 6),
        ]
        path = write_bundle(
            routes,
            tickets=tickets,
            rules={"pieces": {"train": 8}, "modules": {"tunnels": {}}},
        )
        self.addCleanup(shutil.rmtree, path.parent, True)

        saw_tunnel_action = False
        for seed in range(5):
            random.seed(seed)
            game = initialize_game(
                [_TunnelStubBot(seed), RandomBot()],
                map_name=str(path),
                seed=seed,
            ).game
            game.play()
            if any(
                isinstance(action, (PayTunnel, AbortTunnel))
                for _, action in game.context.action_log
            ):
                saw_tunnel_action = True
            replayed = replay_game(record_of(game))
            self.assertEqual(replayed.context.scores, game.context.scores)
            self.assertEqual(replayed.context.action_log, game.context.action_log)
        self.assertTrue(saw_tunnel_action)

    def test_tunnels_off_means_tunnel_routes_claim_normally(self):
        p, ctx = _tunnel_game(
            {"R": 2},
            ["R", "R", "W"],
            [ClaimRoute("A-B-1", "R", 0)],
            rules={},
        )
        self.assertEqual(ctx.get_map().route_by_id("A-B-1").claimed_by, "p0")
        self.assertEqual(len(ctx.action_log), 1)
        self.assertEqual(p.get_hand()["R"], 0)
        self.assertEqual(ctx.get_train_deck().get_discard_pile()[-2:], ["R", "R"])

    def test_non_tunnel_route_skips_reveal_even_when_module_on(self):
        p, ctx = _tunnel_game(
            {"R": 1},
            ["R", "R", "L"],
            [ClaimRoute("B-C-1", "R", 0)],
        )
        self.assertEqual(ctx.get_map().route_by_id("B-C-1").claimed_by, "p0")
        self.assertEqual(len(ctx.action_log), 1)
        self.assertEqual(ctx.get_train_deck()._deck[-3:], ["L", "R", "R"])

    def test_expected_tunnel_surcharge_and_module_state(self):
        path_off = write_bundle([("A", "B", 2, "2R", {"tunnel": True})], rules={})
        path_on = write_bundle(
            [("A", "B", 2, "2R", {"tunnel": True})],
            rules={"modules": {"tunnels": {"reveal": 2}}},
        )
        self.addCleanup(shutil.rmtree, path_off.parent, True)
        self.addCleanup(shutil.rmtree, path_on.parent, True)

        ctx_off = GameContext(["p0", "p1"], map_name=str(path_off), seed=1)
        self.assertEqual(ctx_off.modules, [])
        self.assertEqual(ctx_off.module_state, {})
        players_off = [Player("p0", ScriptedBot([]), "p0", "red"), Player("p1", ScriptedBot([]), "p1", "blue")]
        for pl in players_off:
            pl.attach(ctx_off, players_off)
        view_off = PlayerView("p0", ctx_off, players_off)
        self.assertEqual(view_off.expected_tunnel_surcharge(["R"]), 0.0)

        ctx_on = GameContext(["p0", "p1"], map_name=str(path_on), seed=1)
        self.assertEqual(len(ctx_on.modules), 1)
        self.assertIsInstance(ctx_on.modules[0], TunnelsModule)
        self.assertEqual(ctx_on.module_state, {})
        players_on = [Player("p0", ScriptedBot([]), "p0", "red"), Player("p1", ScriptedBot([]), "p1", "blue")]
        for pl in players_on:
            pl.attach(ctx_on, players_on)
        view_on = PlayerView("p0", ctx_on, players_on)
        odds = view_on.draw_odds()
        expected = 2 * (odds.get("R", 0) + odds.get("L", 0))
        self.assertAlmostEqual(view_on.expected_tunnel_surcharge(["R"]), expected)
        self.assertAlmostEqual(view_on.expected_tunnel_surcharge(["R", "R", "L"]), expected)


class QualifierTunnelSupportTests(unittest.TestCase):
    def test_qualifier_pays_when_affordable_else_aborts(self):
        bot = QualifierBot()
        view = SimpleNamespace(decision="tunnel_surcharge")
        pay_first = PayTunnel((("R", 1),))
        pay_second = PayTunnel((("L", 1),))
        self.assertEqual(bot.act(view, [pay_first, pay_second, AbortTunnel()]), pay_first)
        self.assertEqual(bot.act(view, [AbortTunnel()]), AbortTunnel())

    def test_qualifier_route_cost_adds_expected_tunnel_surcharge(self):
        path = write_bundle(
            [
                ("A", "B", 2, "2R", {"tunnel": True}),
                ("B", "C", 2, "2X", {"tunnel": True}),
                ("C", "D", 2, "2R"),
            ],
            rules={"modules": {"tunnels": {"reveal": 3}}},
        )
        self.addCleanup(shutil.rmtree, path.parent, True)

        ctx = GameContext(["p0", "p1"], map_name=str(path), seed=1)
        bot = QualifierBot()
        players = [Player("p0", bot, "p0", "red"), Player("p1", ScriptedBot([]), "p1", "blue")]
        for pl in players:
            pl.attach(ctx, players)
        # Tie between B and R (both 2 cards): alphabetical tie-break should pick "B".
        players[0]._Player__train_hand.update({"B": 2, "R": 2})

        view = PlayerView("p0", ctx, players)
        bot._prime_view(view)
        colored_tunnel, grey_tunnel, plain_route = view.routes

        self.assertAlmostEqual(
            bot._route_cost(colored_tunnel),
            bot._route_cost(plain_route) + view.expected_tunnel_surcharge(["R"]) / 2,
        )
        self.assertAlmostEqual(
            bot._route_cost(grey_tunnel),
            1.0 + view.expected_tunnel_surcharge(["B"]) / 2,
        )

    def test_qualifier_finishes_europe_with_tunnels(self):
        harness = initialize_game(
            [QualifierBot(), QualifierBot()],
            map_name="europe",
            seed=11,
            enforce_capabilities=True,
        )
        harness.play()
        decisions = [
            a
            for _, a in harness.game.context.action_log
            if isinstance(a, (PayTunnel, AbortTunnel))
        ]
        self.assertTrue(decisions)


if __name__ == "__main__":
    unittest.main()
