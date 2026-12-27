"""London: does the shipped bundle stall, and how does it play under the real rules?

Up to c8499b4 the bundle carried classic rules (45 pieces) and 27 of 40 seeds
never ended. Since the rules audit (dc7a32d) the bundle carries the real
rules, so step 1 is a regression check and step 2 a fixed reference copy.

    uv run python operations/research/map_structure/london_check.py --games 300

1. Bundle as shipped: play seeds with a per-game time limit and
   report the ones that never end, with what is left unclaimed.
2. A corrected copy (official 2019 rulebook: 17 buses, 6 colors x 6 + 8 wild
   = 44 cards, draw 2 tickets keep >= 1, double lanes closed only with 2
   players, no longest-path bonus) through the standard gauntlet.
   Not modelled: 2-card starting hand (engine deals 4) and district bonuses.
"""
from __future__ import annotations

import argparse
import json
import signal
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(REPO / "applications"))
sys.path.insert(0, str(REPO / "integrations"))
import map_eval  # noqa: E402
from external.bots.qualifier_bot import QualifierBot  # noqa: E402
from notebook_harness.game_runner import initialize_game  # noqa: E402
from ticket_to_ride.engine.state.map_bundle import load_bundle  # noqa: E402

REAL_RULES = {
    "score_table": {"1": 1, "2": 2, "3": 4, "4": 7},
    "pieces": {"train": 17},
    "endgame": {"trigger_pieces_remaining": 2, "bonuses": []},
    "tickets": {"deal": 2, "initial_keep": 1, "draw_keep": 1},
    "open_lanes": {"2": 1},
}
REAL_DECK = {"B": 6, "U": 6, "G": 6, "Y": 6, "O": 6, "P": 6, "L": 8}


class _Timeout(Exception):
    pass


def _alarm(*_):
    raise _Timeout


def stall_scan(seeds: int, seconds: int = 5) -> dict:
    signal.signal(signal.SIGALRM, _alarm)
    hung = []
    for i in range(seeds):
        game = initialize_game([QualifierBot(), QualifierBot()], map_name="london", seed=20000 + i)
        signal.alarm(seconds)
        try:
            game.play()
            signal.alarm(0)
            continue
        except _Timeout:
            pass
        graph = game.game.context.get_map()
        claimed = {r.route_id for p in game.players for r in graph.get_claimed_routes(p.player_id)}
        unclaimed = [r for r in graph.routes if r.route_id not in claimed]
        hung.append({
            "seed": 20000 + i,
            "pieces_left": [p.trains_remaining for p in game.players],
            "routes_claimed": len(claimed),
            "unclaimed_all_closed_double_lanes": all(
                any(s.route_id in claimed for s in graph.get_sibling_routes(r)) for r in unclaimed
            ),
        })
    return {"seeds": seeds, "hung": len(hung), "examples": hung[:3]}


def real_bundle():
    raw = json.loads((REPO / "operations/data/maps/london.json").read_text())
    raw["meta"]["players"]["max"] = 4
    raw["meta"]["verified"] = False
    raw["rules"].update(REAL_RULES)
    raw["rules"]["decks"]["train"]["counts"] = REAL_DECK
    path = HERE / "results" / "london_real.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(raw, indent=1))
    return load_bundle(path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--games", type=int, default=300)
    parser.add_argument("--stall-seeds", type=int, default=40)
    args = parser.parse_args()
    report = {"as_shipped": stall_scan(args.stall_seeds)}
    print("as shipped:", json.dumps(report["as_shipped"]), flush=True)
    gameplay = map_eval.gauntlet_profile("london", games=args.games, bundle=real_bundle())
    report["real_rules"] = {k: v for k, v in gameplay.items() if k != "most_contested"}
    print("real rules:", json.dumps(report["real_rules"]), flush=True)
    (HERE / "results" / "london_check.json").write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
