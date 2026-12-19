"""Play instrumented ExampleBot games across maps and deck compositions.

Each game writes:

* one row per **claim**: route length/kind, which turn it happened on, and
  how long the cards spent on it had been held (FIFO by color, so the
  oldest red cards pay for the first red route);
* one row per **player**: draw/claim/ticket turns, cards drawn, cards left
  in hand at the end, claims by (length, kind), and score.

The engine is used as-is. Deck counts and the 9/10 score values are set by
patching class attributes inside each worker process, so nothing under
services/ changes.

Run:  python game_sweep.py --out results/run1 --games-per-cell 300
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
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from mapgen import ALL_COLORS, generate_map  # noqa: E402

# Planning weights and engine score table for the experiment. 9 -> 27 and
# 10 -> 40 are the published Nordic / UK values; the bot only uses these to
# rank paths, the measurements below are in turns and cards.
SCORE_TABLE = {1: 1, 2: 2, 3: 4, 4: 7, 5: 10, 6: 15, 7: 18, 8: 21, 9: 27, 10: 40}

GEN_DIR = Path(os.environ.get("ROUTE_SCORING_GEN_DIR", "/tmp/route_scoring_maps"))
MAX_TURNS = 900


@dataclass(frozen=True)
class DeckConfig:
    name: str
    colors: int          # number of card colors in play
    per_color: int       # cards of each color
    locomotives: int

    def counts(self) -> dict[str, int]:
        counts = {c: (self.per_color if i < self.colors else 0) for i, c in enumerate(ALL_COLORS)}
        counts["L"] = self.locomotives
        return counts

    @property
    def total(self) -> int:
        return self.colors * self.per_color + self.locomotives

    @property
    def p_color(self) -> float:
        return self.per_color / self.total

    @property
    def p_loco(self) -> float:
        return self.locomotives / self.total


DECKS = {
    "classic": DeckConfig("classic", 8, 12, 14),
    "loco0": DeckConfig("loco0", 8, 12, 0),
    "loco6": DeckConfig("loco6", 8, 12, 6),
    "loco24": DeckConfig("loco24", 8, 12, 24),
    "loco36": DeckConfig("loco36", 8, 12, 36),
    "col5": DeckConfig("col5", 5, 12, 14),
    "col6": DeckConfig("col6", 6, 12, 14),
    "col7": DeckConfig("col7", 7, 12, 14),
    "pc8": DeckConfig("pc8", 8, 8, 14),
    "pc16": DeckConfig("pc16", 8, 16, 14),
    "pc20": DeckConfig("pc20", 8, 20, 14),
    "mixA": DeckConfig("mixA", 6, 16, 10),
    "mixB": DeckConfig("mixB", 5, 20, 24),
}


def _setup_paths():
    repo = HERE.parents[2]
    for sub in ("services/native-runtime/src", "integrations", "applications"):
        p = str(repo / sub)
        if p not in sys.path:
            sys.path.insert(0, p)


_setup_paths()

from external.bots.example_bot import ExampleBot  # noqa: E402
from notebook_harness.game_runner import initialize_game  # noqa: E402
from ticket_to_ride.engine.actions import ClaimRoute, DrawBlind, DrawFaceUp, DrawTickets  # noqa: E402
from ticket_to_ride.engine.game import Game  # noqa: E402
from ticket_to_ride.engine.state.decks import DestinationTicket, TicketDeck, TrainCardDeck  # noqa: E402

Game.SCORE_TABLE = dict(SCORE_TABLE)
ExampleBot._ROUTE_POINTS = dict(SCORE_TABLE)


class TrackedExampleBot(ExampleBot):
    """ExampleBot that records its hand at the start of each own turn."""

    def __init__(self):
        super().__init__()
        self.turn_log: list[tuple[str, Counter, object]] = []  # (kind, hand_at_start, first_action)

    def act(self, view, legal_actions):
        action = super().act(view, legal_actions)
        if view.decision not in ("keep_tickets", "draw_second"):
            if isinstance(action, ClaimRoute):
                kind = "claim"
            elif isinstance(action, (DrawBlind, DrawFaceUp)):
                kind = "draw"
            elif isinstance(action, DrawTickets):
                kind = "tickets"
            else:
                kind = "other"
            self.turn_log.append((kind, Counter(view.hand), action))
        return action


class LocoAwareExampleBot(TrackedExampleBot):
    """ExampleBot that will take a face-up locomotive when it pays.

    First pick only (a face-up locomotive is the whole turn). Taken when no
    useful face-up color is showing, the plan's longest route still has a
    deficit (ExampleBot only spends locomotives there), and one sure wild
    beats the expected useful cards from a blind pair: 1 > 2 * q, where q is
    the chance a blind card is a needed color or a locomotive.
    """

    def _draw_action(self, view, draw_actions):
        default = super()._draw_action(view, draw_actions)
        if view.decision == "draw_second" or not isinstance(default, DrawBlind):
            return default
        loco = next((a for a in draw_actions if isinstance(a, DrawFaceUp) and a.card == "L"), None)
        if loco is None or not self._planned_routes:
            return default
        needs = self._card_needs()
        longest = max(self._planned_routes, key=lambda r: r.length)
        options = longest.payment_colors()
        if len(options) == 1:
            longest_deficit = needs.get(next(iter(options)), 0)
        else:
            longest_deficit = max(needs.values(), default=0)
        if longest_deficit <= 0:
            return default
        odds = view.draw_odds()
        q = odds.get("L", 0.0) + sum(p for c, p in odds.items() if needs.get(c, 0) > 0)
        return loco if 2.0 * q < 1.0 else default


BOTS = {"example": TrackedExampleBot, "loco": LocoAwareExampleBot}


def route_kind(route) -> str:
    if route.locomotives:
        return "ferry"
    if route.is_tunnel:
        return "tunnel"
    return "grey" if len(route.payment_colors()) != 1 else "colored"


@lru_cache(maxsize=256)
def _generated(map_seed: int, n_colors: int):
    colors = ALL_COLORS[:n_colors]
    gm = generate_map(map_seed, colors=colors)
    path = GEN_DIR / f"gen_{map_seed}_k{n_colors}.csv"
    if not path.exists():
        gm.write_csv(path)
    return gm, path


def play_one(task: dict) -> dict:
    deck = DECKS[task["deck"]]
    TrainCardDeck.COLOR_COUNTS = deck.counts()
    seed = task["seed"]
    random.seed(seed)
    bots = [BOTS[task.get("bot", "example")]() for _ in range(task["players"])]
    if task["map"].startswith("gen:"):
        gm, path = _generated(int(task["map"][4:]), deck.colors)
        hg = initialize_game(bots, map_name=str(path), seed=seed)
        ctx = hg.game.context
        ctx.ticket_deck = TicketDeck([DestinationTicket(a, b, v) for a, b, v in gm.tickets], rng=ctx.rng)
    else:
        hg = initialize_game(bots, map_name=task["map"], seed=seed)
    game = hg.game

    original_next = game.next_turn
    counter = {"n": 0}

    def guarded_next():
        counter["n"] += 1
        if counter["n"] > MAX_TURNS:
            raise RuntimeError("turn cap")
        original_next()

    game.next_turn = guarded_next
    t0 = time.perf_counter()
    try:
        game.play()
    except Exception as error:  # noqa: BLE001 - record and move on
        return {"task": task, "error": repr(error)}
    elapsed = time.perf_counter() - t0

    map_graph = game.context.get_map()
    routes_by_id = {r.route_id: r for r in map_graph.routes}
    claims, players = [], []
    for player, bot in zip(game.players, bots):
        final_hand = Counter(player.get_hand())
        snapshots = [entry[1] for entry in bot.turn_log] + [final_hand]
        held: dict[str, deque] = {}
        # Opening hand: 4 cards held from own turn 0.
        first = snapshots[0] if snapshots else final_hand
        for color, count in first.items():
            held.setdefault(color, deque()).extend([0] * count)
        draw_turns = claim_turns = ticket_turns = 0
        cards_drawn = sum(first.values())
        claim_counts: Counter = Counter()
        for t, (kind, hand_before, action) in enumerate(bot.turn_log):
            hand_after = snapshots[t + 1]
            if kind == "draw":
                draw_turns += 1
                gained = hand_after - hand_before
                cards_drawn += sum(gained.values())
                for color, count in gained.items():
                    held.setdefault(color, deque()).extend([t + 1] * count)
            elif kind == "claim":
                claim_turns += 1
                spent = hand_before - hand_after
                route = routes_by_id[action.route_id]
                ages = []
                for color, count in spent.items():
                    queue = held.setdefault(color, deque())
                    for _ in range(count):
                        ages.append((t + 1) - (queue.popleft() if queue else t + 1))
                rk = route_kind(route)
                claim_counts[(route.length, rk)] += 1
                claims.append({
                    "map": task["map"], "deck": deck.name, "bot": task.get("bot", "example"),
                    "seed": seed, "player": player.player_id,
                    "route_id": route.route_id, "length": route.length, "kind": rk,
                    "paid_color": action.color, "locos_used": spent.get("L", 0),
                    "own_turn": t + 1, "card_turns": sum(ages),
                    "span": max(ages) if ages else 0,
                })
            elif kind == "tickets":
                ticket_turns += 1
        tickets = player.get_tickets()
        players.append({
            "map": task["map"], "deck": deck.name, "bot": task.get("bot", "example"),
            "seed": seed, "player": player.player_id,
            "face_up_locos": sum(1 for k, _, a in bot.turn_log
                                 if k == "draw" and isinstance(a, DrawFaceUp) and a.card == "L"),
            "score": game.context.get_score(player.player_id),
            "route_points": sum(SCORE_TABLE[r.length] for r in map_graph.get_claimed_routes(player.player_id)),
            "trains_used": 45 - player.trains_remaining,
            "ticket_points": sum(t.value for t in tickets if t.is_completed),
            "ticket_penalty": sum(t.value for t in tickets if not t.is_completed),
            "draw_turns": draw_turns, "claim_turns": claim_turns, "ticket_turns": ticket_turns,
            "turns": len(bot.turn_log), "cards_drawn": cards_drawn,
            "leftover": sum(final_hand.values()),
            "claims": {f"{L}|{k}": n for (L, k), n in claim_counts.items()},
        })
    return {"task": task, "elapsed": elapsed, "claims": claims, "players": players,
            "game_turns": game.turn_index}


def build_tasks(decks, real_maps, gen_maps, games_per_cell, players, base_seed=0, bot="example"):
    tasks = []
    seed = base_seed
    for deck in decks:
        for m in real_maps:
            for _ in range(games_per_cell):
                seed += 1
                tasks.append({"deck": deck, "map": m, "seed": seed, "players": players, "bot": bot})
        for g in range(gen_maps):
            for _ in range(games_per_cell):
                seed += 1
                tasks.append({"deck": deck, "map": f"gen:{1000 + g}", "seed": seed, "players": players, "bot": bot})
    return tasks


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--decks", default=",".join(DECKS))
    parser.add_argument("--real-maps", default="")
    parser.add_argument("--gen-maps", type=int, default=40)
    parser.add_argument("--games-per-cell", type=int, default=10)
    parser.add_argument("--players", type=int, default=3)
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    parser.add_argument("--base-seed", type=int, default=0)
    parser.add_argument("--bot", choices=sorted(BOTS), default="example")
    args = parser.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    GEN_DIR.mkdir(parents=True, exist_ok=True)
    real = [m for m in args.real_maps.split(",") if m]
    tasks = build_tasks(args.decks.split(","), real, args.gen_maps, args.games_per_cell,
                        args.players, args.base_seed, args.bot)
    print(f"{len(tasks)} games on {args.workers} workers", flush=True)
    t0 = time.time()
    errors = 0
    with open(out / "claims.jsonl", "w") as fc, open(out / "players.jsonl", "w") as fp, \
            open(out / "games.jsonl", "w") as fg, mp.Pool(args.workers) as pool:
        for i, result in enumerate(pool.imap_unordered(play_one, tasks, chunksize=4), 1):
            if "error" in result:
                errors += 1
                fg.write(json.dumps({"task": result["task"], "error": result["error"]}) + "\n")
                continue
            for row in result["claims"]:
                fc.write(json.dumps(row) + "\n")
            for row in result["players"]:
                fp.write(json.dumps(row) + "\n")
            fg.write(json.dumps({"task": result["task"], "elapsed": result["elapsed"],
                                 "game_turns": result["game_turns"]}) + "\n")
            if i % 500 == 0:
                rate = i / (time.time() - t0)
                print(f"  {i}/{len(tasks)}  {rate:.1f} games/s  errors={errors}", flush=True)
    print(f"done in {time.time() - t0:.0f}s, errors={errors}")


if __name__ == "__main__":
    main()
