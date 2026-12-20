"""Tests for Module lifecycle, scoring, and view hooks."""
from __future__ import annotations

import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from pydantic import BaseModel, ConfigDict

REPO = Path(__file__).resolve().parents[2]
for extra in (REPO / "applications", REPO / "integrations"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from external.bots.random_bot import RandomBot
from notebook_harness.game_runner import initialize_game
from quality.tests.fixtures.bundles import raw_bundle
from ticket_to_ride.engine.actions import ClaimRoute
from ticket_to_ride.engine.modules import (
    MODULE_CLASSES,
    ClaimResolution,
    Module,
    build_modules,
)
from ticket_to_ride.engine.modules.configs import MODULE_CONFIGS
from ticket_to_ride.engine.player import Player
from ticket_to_ride.engine.replay import ScriptedBot
from ticket_to_ride.engine.state.game_context import GameContext
from ticket_to_ride.engine.state.map_bundle import MapBundle, Rules
from ticket_to_ride.engine.state.views import GlobalPublicView, PlayerView


class CountingConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    points: int = 100


class CountingModule(Module):
    name = "counting"
    score_term_names = ("counting",)

    def setup(self, context: GameContext, player_ids: list[str]) -> None:
        context.module_state["counting"] = {"claims": {pid: 0 for pid in player_ids}}

    def after_claim(self, claim: ClaimResolution) -> None:
        claim.context.module_state["counting"]["claims"][claim.player_id] += 1

    def score_terms(
        self, context: GameContext, player_id: str, final: bool
    ) -> dict[str, int]:
        claims = context.module_state["counting"]["claims"][player_id]
        return {"counting": claims * self.config.points}

    def public_state(self, context: GameContext) -> dict:
        return copy.deepcopy(context.module_state["counting"])

    def private_state(self, context: GameContext, player_id: str) -> dict:
        return {
            "player": player_id,
            "claims": context.module_state["counting"]["claims"][player_id],
        }


class NonFinalOmitConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class NonFinalOmitModule(Module):
    name = "non_final_omit"
    score_term_names = ("endgame_only",)

    def score_terms(
        self, context: GameContext, player_id: str, final: bool
    ) -> dict[str, int]:
        if not final:
            return {}
        return {"endgame_only": 7}


class AbortClaimConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class AbortClaimModule(Module):
    name = "abort_all"
    attempts = 0

    def resolve_claim(self, claim: ClaimResolution) -> bool:
        type(self).attempts += 1
        return False


def _many_tickets(count: int = 12) -> list[dict]:
    return [
        {"id": f"t{i:03d}", "city1": "A", "city2": "C", "value": 4}
        for i in range(1, count + 1)
    ]


class ModuleHooksTests(unittest.TestCase):
    def setUp(self) -> None:
        AbortClaimModule.attempts = 0
        classes_patch = patch.dict(
            MODULE_CLASSES,
            {
                "counting": f"{__name__}:CountingModule",
                "abort_all": f"{__name__}:AbortClaimModule",
                "non_final_omit": f"{__name__}:NonFinalOmitModule",
            },
        )
        configs_patch = patch.dict(
            MODULE_CONFIGS,
            {
                "counting": CountingConfig,
                "abort_all": AbortClaimConfig,
                "non_final_omit": NonFinalOmitConfig,
            },
        )
        classes_patch.start()
        configs_patch.start()
        self.addCleanup(classes_patch.stop)
        self.addCleanup(configs_patch.stop)

        self.bundle = MapBundle.model_validate(
            raw_bundle(
                tickets=_many_tickets(12),
                rules={"pieces": {"train": 5}, "modules": {"counting": {}}},
            )
        )

    def test_default_module_hooks_are_no_ops(self):
        mod = Module(None)
        self.assertEqual(mod.score_term_names, ())
        context = GameContext(["p0", "p1"], map_name="classic", seed=1)
        self.assertIsNone(mod.setup(context, ["p0", "p1"]))
        self.assertIsNone(mod.after_claim(None))  # type: ignore[arg-type]
        self.assertEqual(mod.score_terms(context, "p0", False), {})
        self.assertEqual(mod.score_terms(context, "p0", True), {})
        self.assertEqual(mod.public_state(context), {})
        self.assertEqual(mod.private_state(context, "p0"), {})

    def test_build_modules_rejects_unknown_module_class(self):
        with patch.dict(MODULE_CLASSES, {}, clear=True):
            rules = Rules.model_validate({"modules": {"counting": {}}})
            with self.assertRaises(ValueError):
                build_modules(rules)

    def test_setup_runs_once_with_player_ids(self):
        context = GameContext(["p0", "p1"], bundle=self.bundle, seed=1)
        self.assertEqual(
            context.module_state["counting"], {"claims": {"p0": 0, "p1": 0}}
        )
        self.assertEqual(context.score_parts["p0"]["counting"], 0)
        self.assertEqual(context.score_parts["p1"]["counting"], 0)

    def test_after_claim_and_score_terms_flow_into_scores(self):
        harness = initialize_game(
            [RandomBot(), RandomBot()], bundle=self.bundle, seed=3
        )
        harness.play()
        ctx = harness.game.context
        total_claims = 0
        for pid, claims in ctx.module_state["counting"]["claims"].items():
            total_claims += claims
            self.assertEqual(claims, len(ctx.get_map().get_claimed_routes(pid)))
            self.assertEqual(ctx.score_parts[pid]["counting"], claims * 100)
            self.assertEqual(ctx.scores[pid], sum(ctx.score_parts[pid].values()))
        self.assertGreater(total_claims, 0)

    def test_aborted_claim_skips_after_claim(self):
        bundle = MapBundle.model_validate(
            raw_bundle(
                tickets=_many_tickets(12),
                rules={
                    "pieces": {"train": 5},
                    "modules": {"abort_all": {}, "counting": {}},
                },
            )
        )
        ctx = GameContext(["p0", "p1"], bundle=bundle, seed=1)
        p0 = Player("p0", ScriptedBot([ClaimRoute("A-B-1", "R", 0)]), "p0", "red")
        p1 = Player("p1", ScriptedBot([]), "p1", "blue")
        p0.attach(ctx, [p0, p1])
        p1.attach(ctx, [p0, p1])
        p0._Player__train_hand.update({"R": 2})

        p0.take_turn()

        self.assertEqual(AbortClaimModule.attempts, 1)
        self.assertIsNone(ctx.get_map().route_by_id("A-B-1").claimed_by)
        self.assertEqual(
            ctx.module_state["counting"]["claims"], {"p0": 0, "p1": 0}
        )

    def test_views_expose_copies_of_module_state(self):
        context = GameContext(["p0", "p1"], bundle=self.bundle, seed=1)
        players = [
            Player("p0", ScriptedBot([]), "p0", "red"),
            Player("p1", ScriptedBot([]), "p1", "blue"),
        ]
        for pl in players:
            pl.attach(context, players)

        view = PlayerView("p0", context, players)
        view.module_public["counting"]["claims"]["p0"] = 99
        self.assertEqual(context.module_state["counting"]["claims"]["p0"], 0)
        self.assertEqual(
            view.module_private["counting"], {"player": "p0", "claims": 0}
        )

        pub = GlobalPublicView(context, players)
        self.assertEqual(pub.module_public.keys(), {"counting"})
        pub.module_public["counting"]["claims"]["p0"] = 88
        self.assertEqual(context.module_state["counting"]["claims"]["p0"], 0)

    def test_classic_has_no_module_views(self):
        context = GameContext(["p0", "p1"], map_name="classic", seed=1)
        players = [
            Player("p0", ScriptedBot([]), "p0", "red"),
            Player("p1", ScriptedBot([]), "p1", "blue"),
        ]
        for pl in players:
            pl.attach(context, players)

        view = PlayerView("p0", context, players)
        self.assertEqual(view.module_public, {})
        self.assertEqual(view.module_private, {})
        self.assertEqual(GlobalPublicView(context, players).module_public, {})

    def test_score_game_seeds_omitted_module_terms_to_zero(self):
        bundle = MapBundle.model_validate(
            raw_bundle(
                tickets=_many_tickets(12),
                rules={"pieces": {"train": 5}, "modules": {"non_final_omit": {}}},
            )
        )
        harness = initialize_game(
            [RandomBot(), RandomBot()], bundle=bundle, seed=1
        )
        harness.game.setup()
        harness.game._score_game(False)
        for p in harness.game.players:
            pid = p.player_id
            self.assertIn("endgame_only", harness.game.context.score_parts[pid])
            self.assertEqual(harness.game.context.score_parts[pid]["endgame_only"], 0)

        harness.game._score_game(True)
        for p in harness.game.players:
            pid = p.player_id
            self.assertEqual(harness.game.context.score_parts[pid]["endgame_only"], 7)


if __name__ == "__main__":
    unittest.main()
