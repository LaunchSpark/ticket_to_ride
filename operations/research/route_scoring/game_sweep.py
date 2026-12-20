"""Play instrumented ExampleBot games across maps and deck compositions.

Each game writes:

* one row per **claim**: route length/kind, which turn it happened on, and
  how long the cards spent on it had been held (FIFO by color, so the
  oldest red cards pay for the first red route);
* one row per **player**: draw/claim/ticket turns, cards drawn, cards left
  in hand at the end, claims by (length, kind), and score.

The engine runs from MapBundle objects passed to initialize_game: generated
maps carry their deck counts and derived-v1 score table in the bundle, and
real maps keep their explicit score table with only the train deck counts
replaced. No engine class attributes are patched.

Docs: docs/research/route-scoring-economy.md#score-formula

Run:  uv run python operations/research/route_scoring/game_sweep.py --out /tmp/rs_check --games-per-cell 10
"""
from __future__ import annotations

import argparse
import importlib.util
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
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE))


def _setup_paths():
    for sub in ("services/native-runtime/src", "integrations", "applications"):
        p = str(REPO / sub)
        if p not in sys.path:
            sys.path.insert(0, p)


def _load_generate_map():
    """Load operations/tools/generate_map.py by file path.

    Docs: docs/research/route-scoring-economy.md#long-route-limits
    """
    path = REPO / "operations" / "tools" / "generate_map.py"
    spec = importlib.util.spec_from_file_location("ttr_generate_map", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_setup_paths()

_GEN_MAP = _load_generate_map()
ALL_COLORS = _GEN_MAP.ALL_COLORS
generate_bundle = _GEN_MAP.generate_bundle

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


from external.bots.example_bot import ExampleBot  # noqa: E402
from notebook_harness.game_runner import initialize_game  # noqa: E402
from ticket_to_ride.engine.actions import ClaimRoute, DrawBlind, DrawFaceUp, DrawTickets  # noqa: E402
from ticket_to_ride.engine.state.map_bundle import MapBundle, load_bundle  # noqa: E402


class TrackedExampleBot(ExampleBot):
    """ExampleBot that records its hand at the start of each own turn.

    Docs: docs/research/route-scoring-economy.md#face-up-locomotives
    """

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


class NoFaceUpLocoExampleBot(TrackedExampleBot):
    """TrackedExampleBot with face-up locomotive taking disabled.

    Docs: docs/research/route-scoring-economy.md#face-up-locomotives
    """

    TAKE_FACE_UP_LOCOMOTIVES: bool = False


# Bot registry for sweep experiments.
# Docs: docs/research/route-scoring-economy.md#face-up-locomotives
BOTS = {"example": TrackedExampleBot, "no_face_up_loco": NoFaceUpLocoExampleBot}


def route_kind(route) -> str:
    if route.locomotives:
        return "ferry"
    if route.is_tunnel:
        return "tunnel"
    return "grey" if len(route.payment_colors()) != 1 else "colored"


@lru_cache(maxsize=256)
def _generated_bundle(map_seed: int, deck_key: tuple[tuple[str, int], ...]) -> MapBundle:
    raw = generate_bundle(map_seed, deck_counts=dict(deck_key))
    return MapBundle.model_validate(raw)


def load_sweep_bundle(map_name: str, deck: DeckConfig) -> MapBundle:
    """Return a validated MapBundle for a sweep task.

    Generated maps (``gen:<seed>``) carry their derived-v1 score table; real
    maps keep their explicit score table with only the train deck counts
    replaced.

    Docs: docs/research/route-scoring-economy.md#score-formula
    """
    deck_counts = deck.counts()
    if map_name.startswith("gen:"):
        return _generated_bundle(int(map_name[4:]), tuple(sorted(deck_counts.items())))
    raw = load_bundle(map_name).model_dump()
    raw["rules"]["decks"]["train"]["counts"] = deck_counts
    return MapBundle.model_validate(raw)


def play_one(task: dict) -> dict:
    """Play one instrumented game on a MapBundle and return claim/player rows.

    Docs: docs/research/route-scoring-economy.md#cost-model
    """
    deck = DECKS[task["deck"]]
    seed = task["seed"]
    random.seed(seed)
    bots = [BOTS[task.get("bot", "example")]() for _ in range(task["players"])]
    bundle = load_sweep_bundle(task["map"], deck)
    hg = initialize_game(bots, map_name=task["map"], bundle=bundle, seed=seed)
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
        score_table = bundle.rules.score_table
        initial_trains = bundle.rules.pieces.get("train", 45)
        players.append({
            "map": task["map"], "deck": deck.name, "bot": task.get("bot", "example"),
            "seed": seed, "player": player.player_id,
            "face_up_locos": sum(1 for k, _, a in bot.turn_log
                                 if k == "draw" and isinstance(a, DrawFaceUp) and a.card == "L"),
            "score": game.context.get_score(player.player_id),
            "route_points": sum(score_table[r.length] for r in map_graph.get_claimed_routes(player.player_id)),
            "trains_used": initial_trains - player.trains_remaining,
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
