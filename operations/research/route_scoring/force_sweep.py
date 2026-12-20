"""Forced-route experiment: measure attempts, not just successes.

Seat bot_0 is made to pursue one colored route of a chosen length on a
generated map. Every attempt is logged, including ones that are blocked
(an opponent claims the route) or unfinished at game end, so the cost of
long routes is not survivorship-biased.

Modes:
  dedicated  bot_0 plans ONLY the target until it is claimed, then plays
             normally: pure collection cost with a live market/opponents.
  embedded   the target is added to bot_0's normal ticket plan: realistic
             cost when the route competes with everything else.

Opponents are TrackedExampleBot (locomotive-aware ExampleBot). bot_0 is
TrackedExampleBot + forcing.

Docs: docs/research/route-scoring-economy.md#in-game-correction

Run:  uv run python operations/research/route_scoring/force_sweep.py --out /tmp/force_check --games-per-cell 3
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import random
import sys
import time
from collections import Counter, deque
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import game_sweep as gs  # noqa: E402  (sets up paths)
from game_sweep import DECKS, TrackedExampleBot, load_sweep_bundle  # noqa: E402
from notebook_harness.game_runner import initialize_game  # noqa: E402
from ticket_to_ride.engine.state.costs import parse_cost  # noqa: E402
from ticket_to_ride.engine.state.route_economy import max_route_length  # noqa: E402


class ForcedBot(TrackedExampleBot):
    """TrackedExampleBot that forces pursuit of one target route.

    Docs: docs/research/route-scoring-economy.md#in-game-correction
    """

    def __init__(self, target_id: str, mode: str):
        super().__init__()
        self.target_id = target_id
        self.mode = mode
        self.done = False

    def _replan(self):
        view = self._view
        if not self.done and self.target_id in view.claimed_by:
            self.done = True
        if self.done:
            return super()._replan()
        target = view.route_by_id(self.target_id)
        routes = [] if self.mode == "dedicated" else list(super()._replan())
        if all(r.route_id != self.target_id for r in routes):
            routes = [target] + routes
        self._planned_routes = routes
        self._planned_route_ids = {r.route_id for r in routes}
        return routes


def _is_colored_route(route) -> bool:
    cost = parse_cost(route.cost, route.length)
    return (
        len(cost) == 1
        and len(cost[0].options) == 1
        and cost[0].options[0] not in ("X", "L")
    )


def play_forced(task: dict) -> dict:
    """Play one forced-route game on a MapBundle and return the attempt row.

    Docs: docs/research/route-scoring-economy.md#in-game-correction
    """
    deck = DECKS[task["deck"]]
    seed = task["seed"]
    random.seed(seed)
    bundle = load_sweep_bundle(task["map"], deck)
    candidates = sorted(
        (r for r in bundle.routes if r.length == task["length"] and _is_colored_route(r)),
        key=lambda r: (r.city1, r.city2, r.cost, r.id),
    )
    if not candidates:
        return {"task": task, "error": "no candidate route"}
    pick = random.Random(seed).choice(candidates)

    bots = [ForcedBot(pick.id, task["mode"])] + [
        TrackedExampleBot() for _ in range(task["players"] - 1)]
    hg = initialize_game(bots, map_name=task["map"], bundle=bundle, seed=seed)
    game = hg.game
    target = game.context.get_map().route_by_id(pick.id)

    original_next = game.next_turn
    counter = {"n": 0}

    def guarded_next():
        counter["n"] += 1
        if counter["n"] > gs.MAX_TURNS:
            raise RuntimeError("turn cap")
        original_next()

    game.next_turn = guarded_next
    try:
        game.play()
    except Exception as error:  # noqa: BLE001
        return {"task": task, "error": repr(error)}

    forced_player, bot = game.players[0], bots[0]
    final_hand = Counter(forced_player.get_hand())
    snapshots = [e[1] for e in bot.turn_log] + [final_hand]
    held: dict[str, deque] = {}
    for color, count in (snapshots[0] if snapshots else final_hand).items():
        held.setdefault(color, deque()).extend([0] * count)
    row = {**task, "route_id": target.route_id, "color": target.color,
           "outcome": "unfinished", "claim_turn": None, "locos_used": None,
           "card_turns": None, "span": None, "other_claims_before": 0,
           "own_turns_total": len(bot.turn_log)}
    for t, (kind, before, action) in enumerate(bot.turn_log):
        after = snapshots[t + 1]
        if kind == "draw":
            for color, count in (after - before).items():
                held.setdefault(color, deque()).extend([t + 1] * count)
        elif kind == "claim":
            spent = before - after
            ages = []
            for color, count in spent.items():
                queue = held.setdefault(color, deque())
                for _ in range(count):
                    ages.append((t + 1) - (queue.popleft() if queue else t + 1))
            if action.route_id == target.route_id:
                row.update(outcome="claimed", claim_turn=t + 1, locos_used=spent.get("L", 0),
                           card_turns=sum(ages), span=max(ages) if ages else 0)
                break
            row["other_claims_before"] += 1
    owner = game.context.get_map().claim_snapshot().get(target.route_id)
    if row["outcome"] != "claimed" and owner and owner != forced_player.player_id:
        row["outcome"] = "blocked"
    scores = game.context.scores
    row["score_forced"] = scores[forced_player.player_id]
    row["score_opponents"] = sum(v for k, v in scores.items() if k != forced_player.player_id) / (len(scores) - 1)
    return row


def build_tasks(
    decks,
    lengths,
    modes,
    gen_maps: int,
    games_per_cell: int,
    players: int,
    base_seed: int = 900000,
) -> tuple[list[dict], int]:
    """Build forced-route tasks, skipping lengths above each deck's cap.

    Docs: docs/research/route-scoring-economy.md#long-route-limits
    """
    tasks, skipped, seed = [], 0, base_seed
    for deck in decks:
        cap = max_route_length(DECKS[deck].counts())
        for length in lengths:
            for mode in modes:
                for g in range(gen_maps):
                    for _ in range(games_per_cell):
                        seed += 1
                        if length > cap:
                            skipped += 1
                            continue
                        tasks.append({"deck": deck, "length": length, "mode": mode,
                                      "map": f"gen:{1000 + g}", "seed": seed, "players": players})
    return tasks, skipped


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--decks", default=",".join(DECKS))
    parser.add_argument("--lengths", default="4,6,8,10")
    parser.add_argument("--modes", default="dedicated,embedded")
    parser.add_argument("--gen-maps", type=int, default=40)
    parser.add_argument("--games-per-cell", type=int, default=3)
    parser.add_argument("--players", type=int, default=3)
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    args = parser.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    tasks, skipped = build_tasks(
        args.decks.split(","),
        list(map(int, args.lengths.split(","))),
        args.modes.split(","),
        args.gen_maps,
        args.games_per_cell,
        args.players,
    )
    print(f"{len(tasks)} games on {args.workers} workers (skipped={skipped})", flush=True)
    t0, errors = time.time(), 0
    with open(out / "attempts.jsonl", "w") as fh, mp.Pool(args.workers) as pool:
        for i, row in enumerate(pool.imap_unordered(play_forced, tasks, chunksize=4), 1):
            if "error" in row:
                errors += 1
            fh.write(json.dumps(row) + "\n")
            if i % 1000 == 0:
                print(f"  {i}/{len(tasks)}  {i / (time.time() - t0):.1f} games/s  errors={errors}", flush=True)
    print(f"done in {time.time() - t0:.0f}s, errors={errors}, skipped={skipped}")


if __name__ == "__main__":
    main()
