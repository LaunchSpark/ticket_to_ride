"""Same map, tunnels on vs off: how much do tunnels change play?

    uv run python operations/research/map_structure/tunnel_ablation.py --games 300

Per map and arm: game length, ticket completion, share of tunnel routes
claimed per game, and (tunnels on) surcharge outcomes from the decision log.
"""
from __future__ import annotations

import argparse
import json
import statistics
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


class CountingBot(QualifierBot):
    """QualifierBot that tallies tunnel surcharge decisions."""

    log: list = []

    def act(self, view, legal_actions):  # pragma: no cover - research
        action = super().act(view, legal_actions)
        if getattr(view, "decision", None) == "tunnel_surcharge":
            CountingBot.log.append(type(action).__name__)
        return action


def run(bundle, games, seed_base=20000):
    lengths, completion, tunnel_share = [], [], []
    CountingBot.log = []
    for i in range(games):
        game = initialize_game([CountingBot(), CountingBot()], bundle=bundle, seed=seed_base + i)
        game.play()
        context = game.game.context
        tunnel_ids = {r.route_id for r in context.get_map().routes if r.is_tunnel}
        lengths.append(game.snapshot_count())
        kept = done = claimed_tunnels = 0
        for player in game.players:
            tickets = player.get_tickets()
            kept += len(tickets)
            done += sum(t.is_completed for t in tickets)
            claimed_tunnels += sum(
                r.route_id in tunnel_ids for r in context.get_map().get_claimed_routes(player.player_id)
            )
        completion.append(done / kept if kept else 0)
        tunnel_share.append(claimed_tunnels / max(1, len(tunnel_ids)))
    log = CountingBot.log
    return {
        "game_length": round(statistics.mean(lengths), 1),
        "ticket_completion": round(statistics.mean(completion), 3),
        "tunnel_routes_claimed_share": round(statistics.mean(tunnel_share), 3),
        "surcharge_decisions": len(log),
        "surcharge_aborts": log.count("AbortTunnel"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--maps", default="europe,switzerland,nordic_countries")
    parser.add_argument("--games", type=int, default=300)
    args = parser.parse_args()
    out = HERE / "results" / "tunnel_ablation.json"
    out.parent.mkdir(exist_ok=True)
    rows = {}
    for name in args.maps.split(","):
        bundle = load_bundle(name)
        rows[name] = {
            "tunnels_on": run(bundle, args.games),
            "tunnels_off": run(map_eval.bundle_without(bundle, {"tunnels"}), args.games),
        }
        print(name, json.dumps(rows[name]), flush=True)
    out.write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
