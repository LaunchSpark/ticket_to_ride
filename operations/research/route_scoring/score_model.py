"""Route score table as a function of the train-deck composition.

    points(L) = A * L * C(L, deck) + B          (rounded, at least 1)
    A = 0.2737, B = 0.251

C is the expected number of turns to afford a length-L route of one fixed
color (collect the cards from an empty hand, with a competent draw policy
that takes matching face-up cards and face-up locomotives when they beat a
blind pair) plus the claim turn. A and B are fitted so the classic deck
reproduces the classic table 1, 2, 4, 7, 10, 15 (RMSE 0.20). C includes
an in-game correction for locomotive-poor decks (see GAME_K).

Why L * C: the classic table is fitted equally well by C^2 and by L*C (on
one deck C is proportional to L), but L*C keeps "points per turn invested"
independent of the deck -- a turn is worth the same in every economy, and a
richer or poorer deck only rescales points per train. It also matches what
ExampleBot games measure: the card-turns a route ties up in hand.

C comes either from the Monte Carlo collection model (collection_model.py,
~1 s per table) or from a closed form fitted to 57 deck compositions:

    r      = useful cards per turn = r0 + r1*pc + r2*pl + r3*pl^2
    C(L)   = max(1, (L + off) / r) + g * max(0, L - rho*(n + l))^2  + 1

with pc = one color's share of the deck, pl = locomotive share, n = cards
per color, l = locomotives. The closed form is within 0.43 turns of the
simulator for 95% of cases; it drifts for decks with almost no
locomotives at lengths 9-10 (use method="simulate" there).

Usage:
    python score_model.py                         # classic + example decks
    python score_model.py --counts R=12,B=12,...,L=14
    python score_model.py --map path/to/bundle.json --simulate
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

A = 0.2737
B = 0.251
# In-game correction, fitted to forced-route attempts (force_sweep.py,
# dedicated mode, 12 decks x lengths 4-10, failures included): on decks with
# few locomotives real games are slower than the isolated model, more so
# for long routes. Halves the error (10% -> 5% RMSE).
GAME_K, GAME_PL0 = 0.215, 0.17
CLASSIC_COUNTS = {c: 12 for c in "RBUGOPWY"} | {"L": 14}

# Closed-form collection model (fitted in this folder, results/surrogate_fit.json).
_SURROGATE = {
    "colored": {"r": [0.102, 3.314, 2.776, -2.385], "off": [-0.293, 0.390, 0.016, 2.139]},
    "grey": {"r": [0.132, 3.217, 2.848, -2.830], "off": [-2.065, 3.800, 4.655, -4.889]},
}
_RHO, _GAMMA = 0.300, {"colored": 0.020, "grey": 0.045}


def _deck_shape(counts: dict[str, int]):
    colors = [n for c, n in counts.items() if c != "L" and n > 0]
    l = counts.get("L", 0)
    total = sum(colors) + l
    n = sum(colors) / len(colors)  # mean cards per color
    return n / total, l / total, n, l


def useful_rate(counts: dict[str, int], kind: str = "colored") -> float:
    """Expected useful cards per draw turn when chasing one route."""
    pc, pl, _, _ = _deck_shape(counts)
    r0, r1, r2, r3 = _SURROGATE[kind]["r"]
    return r0 + r1 * pc + r2 * pl + r3 * pl * pl


def game_factor(counts: dict[str, int], length: int) -> float:
    _, pl, _, _ = _deck_shape(counts)
    return 1.0 + GAME_K * length * max(0.0, GAME_PL0 - pl)


def route_cost(counts: dict[str, int], length: int, kind: str = "colored",
               simulate: bool = False, trials: int = 3000, in_game: bool = True) -> float:
    """C: expected turns to collect and claim one route (draw turns + 1).

    in_game applies the correction calibrated on forced-route games.
    """
    factor = game_factor(counts, length) if in_game else 1.0
    return factor * _isolated_cost(counts, length, kind, simulate, trials)


def _isolated_cost(counts, length, kind, simulate, trials):
    if simulate:
        from collection_model import turns_to_collect
        return turns_to_collect(counts, length, kind == "grey", trials=trials,
                                seed=length * 7 + (kind == "grey")).mean + 1
    pc, pl, n, l = _deck_shape(counts)
    f = (1.0, pc, pl, pl * pl)
    r = sum(a * b for a, b in zip(_SURROGATE[kind]["r"], f))
    off = sum(a * b for a, b in zip(_SURROGATE[kind]["off"], f))
    draws = max(1.0, (length + off) / r) + _GAMMA[kind] * max(0.0, length - _RHO * (n + l)) ** 2
    return draws + 1


def raw_score(length: int, cost: float) -> float:
    return A * length * cost + B


def score_table(counts: dict[str, int] | None = None, max_length: int = 10,
                kind: str = "colored", simulate: bool = False) -> dict[int, int]:
    """Integer score table for lengths 1..max_length, nondecreasing, min 1."""
    counts = counts or CLASSIC_COUNTS
    table, last = {}, 0
    for length in range(1, max_length + 1):
        value = max(1, round(raw_score(length, route_cost(counts, length, kind, simulate))))
        value = max(value, last + 1)  # longer routes always score strictly more
        table[length] = last = value
    return table


def _parse_counts(text: str) -> dict[str, int]:
    return {k.strip(): int(v) for k, v in (part.split("=") for part in text.split(","))}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--counts", help="e.g. R=12,B=12,U=12,G=12,O=12,P=12,W=12,Y=12,L=14")
    parser.add_argument("--map", help="MapBundle JSON; reads rules.decks.train.counts")
    parser.add_argument("--max-length", type=int, default=10)
    parser.add_argument("--simulate", action="store_true")
    args = parser.parse_args()

    if args.counts or args.map:
        if args.map:
            bundle = json.loads(Path(args.map).read_text())
            counts = bundle.get("rules", {}).get("decks", {}).get("train", {}).get("counts", CLASSIC_COUNTS)
        else:
            counts = _parse_counts(args.counts)
        decks = {"input": counts}
    else:
        decks = {
            "classic (8x12 + 14L)": CLASSIC_COUNTS,
            "no locomotives": {c: 12 for c in "RBUGOPWY"} | {"L": 0},
            "6 locomotives": {c: 12 for c in "RBUGOPWY"} | {"L": 6},
            "24 locomotives": {c: 12 for c in "RBUGOPWY"} | {"L": 24},
            "5 colors x12 + 14L": {c: 12 for c in "RBUGO"} | {"L": 14},
            "8 colors x20 + 14L": {c: 20 for c in "RBUGOPWY"} | {"L": 14},
        }
    for name, counts in decks.items():
        colored = score_table(counts, args.max_length, "colored", args.simulate)
        grey = score_table(counts, args.max_length, "grey", args.simulate)
        print(f"{name}")
        print(f"   rate r = {useful_rate(counts):.2f} useful cards/turn")
        print("   L      " + " ".join(f"{L:4d}" for L in colored))
        print("   points " + " ".join(f"{v:4d}" for v in colored.values()))
        print("   (grey) " + " ".join(f"{v:4d}" for v in grey.values()))


if __name__ == "__main__":
    main()
