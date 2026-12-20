"""Tests for bot capability gating and rules-fingerprinted game records."""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
import unittest

from pydantic import BaseModel, ConfigDict

REPO = Path(__file__).resolve().parents[2]
for extra in (REPO / "applications", REPO / "integrations"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from external.bots.qualifier_bot import QualifierBot
from external.bots.random_bot import RandomBot
from external.contracts.base_bot import BaseBot
from notebook_harness.game_runner import initialize_game
from quality.tests.fixtures.bundles import raw_bundle, write_bundle
from ticket_to_ride.engine.capabilities import (
    UnsupportedCapabilityError,
    missing_capabilities,
)
from ticket_to_ride.engine.modules import configs as module_configs
from ticket_to_ride.engine.replay import (
    GameRecord,
    record_of,
    replay_game,
    replay_to_turn,
)
from ticket_to_ride.engine.state.map_bundle import MapBundle, load_bundle


def _load_research_module(name: str):
    path = REPO / "operations" / "research" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


map_eval = _load_research_module("map_eval")
bot_lab = _load_research_module("bot_lab")
decision_export = _load_research_module("decision_export")


class _OptionalModuleConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    flag: bool = True


class _PlainBot:
    def set_player(self, player):
        self.player = player

    def act(self, view, legal_actions):
        return legal_actions[0]


class CapabilityGatingTests(unittest.TestCase):
    def test_required_capabilities(self):
        self.assertEqual(
            load_bundle("switzerland").required_capabilities(),
            frozenset({"country_tickets", "tunnels"}),
        )
        self.assertEqual(
            load_bundle("europe").required_capabilities(),
            frozenset({"tunnels"}),
        )
        self.assertEqual(
            load_bundle("nordic_countries").required_capabilities(),
            frozenset({"tunnels"}),
        )
        self.assertEqual(load_bundle("classic").required_capabilities(), frozenset())
        self.assertIn(
            "tunnels",
            MapBundle.model_validate(
                raw_bundle(rules={"modules": {"tunnels": {}}})
            ).required_capabilities(),
        )

    def test_non_bot_required_module_is_excluded_from_required_capabilities(self):
        with patch.dict(
            module_configs.MODULE_CONFIGS, {"cosmetic": _OptionalModuleConfig}
        ):
            bundle = MapBundle.model_validate(
                raw_bundle(rules={"modules": {"cosmetic": {}}})
            )
            self.assertEqual(bundle.required_capabilities(), frozenset())

    def test_supported_modules_defaults_and_non_base_bot(self):
        self.assertEqual(BaseBot.SUPPORTED_MODULES, frozenset())
        self.assertEqual(RandomBot.SUPPORTED_MODULES, frozenset())
        self.assertEqual(
            QualifierBot.SUPPORTED_MODULES,
            frozenset({"country_tickets", "tunnels", "passengers"}),
        )

        switzerland = load_bundle("switzerland")
        self.assertEqual(missing_capabilities(QualifierBot(), switzerland), frozenset())
        self.assertEqual(
            missing_capabilities(RandomBot(), switzerland),
            frozenset({"country_tickets", "tunnels"}),
        )
        self.assertEqual(
            missing_capabilities(_PlainBot(), switzerland),
            frozenset({"country_tickets", "tunnels"}),
        )

    def test_bare_string_supported_modules_raises_type_error(self):
        class _BadBot:
            SUPPORTED_MODULES = "tunnels"

        with self.assertRaisesRegex(TypeError, "SUPPORTED_MODULES"):
            missing_capabilities(_BadBot(), load_bundle("europe"))

    def test_enforced_game_rejects_unsupported_bot_before_creating_players(self):
        qbot = QualifierBot()
        rbot = RandomBot()
        with self.assertRaisesRegex(
            UnsupportedCapabilityError, "RandomBot.*country_tickets"
        ):
            initialize_game(
                [qbot, rbot], map_name="switzerland", enforce_capabilities=True
            )
        self.assertFalse(hasattr(qbot, "player"))
        self.assertFalse(hasattr(rbot, "player"))
        self.assertTrue(issubclass(UnsupportedCapabilityError, ValueError))

    def test_enforced_game_lists_multiple_unsupported_bots(self):
        tunnels_bundle = MapBundle.model_validate(
            raw_bundle(rules={"modules": {"tunnels": {}}})
        )
        with self.assertRaisesRegex(
            UnsupportedCapabilityError,
            "RandomBot.*tunnels.*_PlainBot.*tunnels",
        ):
            initialize_game(
                [RandomBot(), _PlainBot()],
                bundle=tunnels_bundle,
                enforce_capabilities=True,
            )

    def test_unenforced_game_still_runs(self):
        harness = initialize_game(
            [QualifierBot(), RandomBot()],
            map_name="switzerland",
            seed=5,
            enforce_capabilities=False,
        )
        self.assertEqual(len(harness.players), 2)
        harness.play()
        self.assertGreater(harness.snapshot_count(), 0)

    def test_initialize_game_passes_explicit_bundle_to_context(self):
        custom_bundle = MapBundle.model_validate(
            raw_bundle(rules={"pieces": {"train": 20}})
        )
        harness = initialize_game(
            [QualifierBot(), RandomBot()],
            bundle=custom_bundle,
            enforce_capabilities=True,
        )
        self.assertIs(harness.game.context.bundle, custom_bundle)
        self.assertEqual(harness.game.context.rules.pieces["train"], 20)


class RulesFingerprintedRecordTests(unittest.TestCase):
    def test_record_carries_fingerprint(self):
        game = initialize_game(
            [QualifierBot(), QualifierBot()], map_name="classic", seed=3
        ).game
        game.play()
        raw_dict = record_of(game).to_dict()
        self.assertIn("rulesFingerprint", raw_dict)
        record = GameRecord.from_dict(json.loads(json.dumps(raw_dict)))
        self.assertEqual(
            record.rules_fingerprint, load_bundle("classic").rules.fingerprint()
        )

    def test_replay_rejects_fingerprint_mismatch(self):
        game = initialize_game(
            [QualifierBot(), QualifierBot()], map_name="classic", seed=3
        ).game
        game.play()
        record = record_of(game)
        record.rules_fingerprint = "000000000000"

        with self.assertRaisesRegex(ValueError, "fingerprint"):
            replay_game(record)
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            replay_to_turn(record, 0)
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            decision_export.decisions_from_record(record, {})

    def test_replay_rejects_mismatched_explicit_bundle(self):
        game = initialize_game(
            [QualifierBot(), QualifierBot()], map_name="classic", seed=3
        ).game
        game.play()
        record = record_of(game)
        different_bundle = MapBundle.model_validate(
            raw_bundle(rules={"pieces": {"train": 20}})
        )
        with self.assertRaisesRegex(ValueError, "rules fingerprint mismatch"):
            replay_game(record, bundle=different_bundle)

    def test_old_record_without_fingerprint_still_replays(self):
        game = initialize_game(
            [QualifierBot(), QualifierBot()], map_name="classic", seed=3
        ).game
        game.play()
        record = record_of(game)
        legacy_dict = record.to_dict()
        legacy_dict.pop("rulesFingerprint", None)
        restored = GameRecord.from_dict(legacy_dict)
        self.assertIsNone(restored.rules_fingerprint)
        self.assertNotIn("rulesFingerprint", restored.to_dict())

        self.assertEqual(replay_game(restored).context.scores, game.context.scores)
        self.assertEqual(replay_to_turn(restored, 0).turn_index, 0)


class ResearchToolCapabilityFlagTests(unittest.TestCase):
    def _tunnels_bundle_path(self, map_id: str) -> Path:
        return write_bundle(
            routes=[
                ("A", "B", 3, "3X", {"tunnel": True}),
                ("B", "C", 3, "3X"),
                ("A", "C", 3, "3X"),
            ],
            tickets=[
                ("A", "C", 4),
                ("A", "B", 3),
                ("B", "C", 3),
                ("A", "C", 5),
                ("A", "B", 2),
                ("B", "C", 2),
            ],
            rules={"modules": {"tunnels": {}}, "pieces": {"train": 5}},
            map_id=map_id,
        )

    def test_map_eval_gauntlet_enforces_by_default_and_allows_override(self):
        tunnels_path = self._tunnels_bundle_path("tunnel_gauntlet")
        with patch.object(
            QualifierBot, "SUPPORTED_MODULES", frozenset({"country_tickets"})
        ):
            with self.assertRaisesRegex(
                UnsupportedCapabilityError, "QualifierBot.*tunnels"
            ):
                map_eval.gauntlet_profile(str(tunnels_path), games=1, seed_base=11)

            profile = map_eval.gauntlet_profile(
                str(tunnels_path), games=1, seed_base=11, allow_unsupported=True
            )
            self.assertEqual(profile["games"], 1)

    def test_map_eval_cli_allow_unsupported_and_no_append(self):
        tunnels_path = self._tunnels_bundle_path("tunnel_cli")
        with patch.object(
            QualifierBot, "SUPPORTED_MODULES", frozenset({"country_tickets"})
        ):
            with patch.object(
                sys,
                "argv",
                ["map_eval.py", "--maps", str(tunnels_path), "--games", "1", "--no-append"],
            ):
                with self.assertRaises(UnsupportedCapabilityError):
                    map_eval.main()

            with patch.object(map_eval, "append_profile") as mock_append:
                with patch.object(
                    sys,
                    "argv",
                    [
                        "map_eval.py",
                        "--maps",
                        str(tunnels_path),
                        "--games",
                        "1",
                        "--no-append",
                        "--allow-unsupported",
                    ],
                ):
                    map_eval.main()
                mock_append.assert_not_called()

    def test_bot_lab_cli_threads_allow_unsupported(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            with patch.object(
                bot_lab, "run_matchup", return_value=([], [], [])
            ) as mock_run, patch.object(
                bot_lab, "readout"
            ), patch.object(
                bot_lab, "append_rows"
            ), patch.object(
                bot_lab, "load_all_rows", return_value=[]
            ), patch.object(
                bot_lab, "RESULTS_DIR", tmp
            ), patch.object(
                bot_lab, "CLAIMS_FILE", tmp / "claims.jsonl"
            ), patch.object(
                bot_lab, "RECORDS_FILE", tmp / "records.jsonl"
            ):
                with patch.object(
                    sys,
                    "argv",
                    [
                        "bot_lab.py",
                        "--games",
                        "1",
                        "--opponents",
                        "qualifier",
                        "--allow-unsupported",
                    ],
                ):
                    bot_lab.main()
                mock_run.assert_called_once()
                self.assertTrue(mock_run.call_args.kwargs["allow_unsupported"])

        with patch.object(
            bot_lab, "initialize_game", side_effect=RuntimeError("sentinel")
        ) as mock_init:
            with self.assertRaisesRegex(RuntimeError, "sentinel"):
                bot_lab.run_matchup(
                    "t", QualifierBot, "qualifier", 1, 100, allow_unsupported=False
                )
            self.assertTrue(mock_init.call_args.kwargs["enforce_capabilities"])

            with self.assertRaisesRegex(RuntimeError, "sentinel"):
                bot_lab.run_matchup(
                    "t", QualifierBot, "qualifier", 1, 100, allow_unsupported=True
                )
            self.assertFalse(mock_init.call_args.kwargs["enforce_capabilities"])


if __name__ == "__main__":
    unittest.main()
