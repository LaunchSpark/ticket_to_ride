"""Tests for the module framework, tunnel configuration, and tunnel actions."""
from __future__ import annotations

from collections import Counter
import json
from types import SimpleNamespace
import unittest

from pydantic import ValidationError

from quality.tests.fixtures.bundles import raw_bundle
from ticket_to_ride.engine.actions import AbortTunnel, ClaimRoute, PayTunnel
from ticket_to_ride.engine.legacy_adapter import LegacyBotAdapter
from ticket_to_ride.engine.modules import ClaimResolution, Module, build_modules
from ticket_to_ride.engine.modules.configs import BOT_SUPPORT_REQUIRED, TunnelsConfig
from ticket_to_ride.engine.modules.tunnels import (
    TunnelsModule,
    legal_tunnel_actions,
    tunnel_surcharge,
)
from ticket_to_ride.engine.replay import action_from_dict, action_to_dict
from ticket_to_ride.engine.state.decks import TrainCardDeck
from ticket_to_ride.engine.state.map import Route
from ticket_to_ride.engine.state.map_bundle import MapBundle, Rules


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
        )
        self.assertTrue(mod.resolve_claim(claim))

    def test_legacy_adapter_tunnel_surcharge_picks_first_legal_action(self):
        adapter = LegacyBotAdapter(SimpleNamespace(set_player=lambda p: None))
        legal = [PayTunnel((("R", 1),)), AbortTunnel()]
        view = SimpleNamespace(decision="tunnel_surcharge")
        self.assertEqual(adapter.act(view, legal), PayTunnel((("R", 1),)))
        self.assertEqual(adapter.act(view, [AbortTunnel()]), AbortTunnel())


if __name__ == "__main__":
    unittest.main()
