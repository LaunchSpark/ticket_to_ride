"""Golden parity baseline for classic and europe maps."""
from __future__ import annotations

import argparse
import json
import random
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
for extra in (REPO / "applications", REPO / "integrations"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from external.bots.fable_best_bot import FableBestBot
from external.bots.qualifier_bot import QualifierBot
from external.bots.random_bot import RandomBot
from notebook_harness.game_runner import initialize_game
from ticket_to_ride.engine.replay import action_to_dict

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "parity"
MAPS = ("classic", "europe")
BATCHES = {
    "mixed4": [FableBestBot, QualifierBot, RandomBot, RandomBot],
    "qualifier2": [QualifierBot, QualifierBot],
}
SEEDS = [20261219 + i for i in range(6)]


def _json_safe(value):
    if isinstance(value, (tuple, list)):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    return value


def run_batch(map_name: str, batch: str) -> list[dict]:
    """Run all seeded games in `batch` on `map_name` and return parity records."""
    bot_classes = BATCHES[batch]
    results: list[dict] = []
    saved_state = random.getstate()
    try:
        for seed in SEEDS:
            random.seed(seed)  # RandomBot uses the global random module
            bots = [bot_cls() for bot_cls in bot_classes]
            harness = initialize_game(bots, map_name=map_name, seed=seed)
            harness.play()
            results.append({
                "seed": seed,
                "scores": dict(harness.game.context.scores),
                "turns": harness.game.turn_index,
                "actions": [
                    [player_id, _json_safe(action_to_dict(action))]
                    for player_id, action in harness.game.context.action_log
                ],
            })
    finally:
        random.setstate(saved_state)
    return results


def regenerate_fixtures(map_names: list[str] | tuple[str, ...]) -> None:
    """Regenerate golden parity JSON fixtures for the specified maps."""
    FIXTURES.mkdir(parents=True, exist_ok=True)
    for map_name in map_names:
        payload = {batch: run_batch(map_name, batch) for batch in BATCHES}
        out_path = FIXTURES / f"{map_name}.json"
        out_path.write_text(
            json.dumps(payload, sort_keys=True, indent=1) + "\n",
            encoding="utf-8",
        )
        print(f"wrote {out_path}")


class RulesParityTests(unittest.TestCase):
    def test_classic_matches_golden(self):
        self._check("classic")

    def test_europe_matches_golden(self):
        self._check("europe")

    def _check(self, map_name):
        golden = json.loads((FIXTURES / f"{map_name}.json").read_text(encoding="utf-8"))
        for batch in BATCHES:
            self.assertEqual(run_batch(map_name, batch), golden[batch], f"{map_name}/{batch}")


def _main() -> None:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--regenerate", action="store_true")
    parser.add_argument("--map", dest="map_name", choices=MAPS)
    args, remaining = parser.parse_known_args()
    if args.regenerate:
        targets = [args.map_name] if args.map_name else list(MAPS)
        regenerate_fixtures(targets)
        return
    unittest.main(argv=[sys.argv[0], *remaining])


if __name__ == "__main__":
    _main()
