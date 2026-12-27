"""Turn cost of special-mechanic routes, in the research's currency (expected turns).

Extends route_scoring/collection_model.py (same deck, market, mulligan,
churning opponents, 1 > 2q locomotive rule) with:

* ferry  — k of the L cards must be locomotives. A visible locomotive is
           always taken while the requirement is unmet (it is the scarce
           resource); after that locomotives are wild as usual.
* tunnel — after collecting, the claim reveals `reveal` deck cards; each
           that is a locomotive or the paid color costs one more card
           (engine/modules/tunnels.py). If the hand cannot pay, the claim
           aborts: the turn is lost, cards stay in hand, retry later.
           The player holds a buffer of b extra cards before trying;
           b in 0..3 is chosen to minimise expected turns.

C = game_factor(L) * (draw turns + claim turns), as in score_model.route_cost.
"Equivalent trains" = the plain colored length with the same C (interpolated).
"""
from __future__ import annotations

import json
import random
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "route_scoring"))
from collection_model import _Deck  # noqa: E402
from score_model import CLASSIC_COUNTS, game_factor, route_cost  # noqa: E402

RESULTS = Path(__file__).resolve().parent / "results"
CACHE = RESULTS / "mech_cache.json"


def simulate(counts, length, grey, ferry=0, tunnel=False, reveal=3, buffer=0,
             opponents=2, trials=2000, seed=0):
    rng = random.Random(seed)
    colors = [c for c, n in counts.items() if c != "L" and n > 0]
    total_turns = []
    for _ in range(trials):
        deck = _Deck(counts, rng)
        hand = {c: 0 for c in colors}
        locos = 0
        fixed = None if grey else rng.choice(colors)
        need_colored = length - ferry
        turns = 0

        def lead():
            if fixed:
                return fixed
            return max(colors, key=lambda c: (hand[c], deck.market.count(c)))

        def have():
            """cards usable toward the route (locos cover ferry first)."""
            ld = lead()
            if locos < ferry:
                return False, ld
            return hand[ld] + (locos - ferry) >= need_colored + (buffer if tunnel else 0), ld

        while turns < 300:
            ok, ld = have()
            if ok and need_colored == 0 and locos >= ferry + (buffer if tunnel else 0):
                ok = True
            if ok:
                turns += 1  # the claim turn
                if not tunnel:
                    break
                rv = [deck.take_blind() for _ in range(reveal)]
                rv = [c for c in rv if c is not None]
                used_color = need_colored > 0
                extra = sum(1 for c in rv if c == "L" or (used_color and c == ld))
                # pay the base route first, then the surcharge
                spare_col = hand[ld] - min(hand[ld], need_colored) if used_color else 0
                col_from_hand = min(hand[ld], need_colored)
                locos_after_base = locos - ferry - (need_colored - col_from_hand)
                loco_extra = sum(1 for c in rv if c == "L")
                col_extra = extra - loco_extra
                deck.discard.extend(rv)
                pay_col = min(spare_col, col_extra)
                locos_needed = loco_extra + (col_extra - pay_col)
                if locos_after_base >= locos_needed:
                    break
                continue  # abort: turn lost, keep cards, draw more
            turns += 1
            for pick in (0, 1):
                ld = lead()
                loco_short = locos < ferry
                col_short = hand[ld] < need_colored + (buffer if tunnel else 0) - max(0, locos - ferry)
                if not loco_short and not col_short:
                    break
                if col_short:
                    useful = [i for i, c in enumerate(deck.market) if c == ld]
                    if useful and not (loco_short and pick == 0 and "L" in deck.market):
                        hand[ld] += 1
                        deck.take_face_up(useful[0])
                        continue
                if pick == 0 and "L" in deck.market:
                    q = deck.remaining_share({ld, "L"} if not loco_short else {"L"})
                    if loco_short or 1.0 > 2.0 * q:
                        locos += 1
                        deck.take_face_up(deck.market.index("L"))
                        break
                card = deck.take_blind()
                if card is None:
                    break
                if card == "L":
                    locos += 1
                elif card in hand:
                    hand[card] += 1
            for _ in range(opponents * 2):
                if deck.market and rng.random() < 0.5:
                    deck.discard.append(deck.take_face_up(rng.randrange(len(deck.market))))
                else:
                    c = deck.take_blind()
                    if c:
                        deck.discard.append(c)
        total_turns.append(turns)
    return statistics.fmean(total_turns)


def deck_key(counts):
    return ",".join(f"{k}={v}" for k, v in sorted(counts.items()))


_cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}


def mech_cost(counts, length, grey, ferry=0, tunnel=False, reveal=3, trials=2000):
    """Expected turns (draws + claims), in-game corrected."""
    key = f"{deck_key(counts)}|{length}|{int(grey)}|{ferry}|{int(tunnel)}|{reveal}"
    if key not in _cache:
        buffers = range(0, 4) if tunnel else [0]
        best = min(simulate(counts, length, grey, ferry, tunnel, reveal, b, trials=trials,
                            seed=length * 31 + ferry * 7 + b) for b in buffers)
        _cache[key] = best
        RESULTS.mkdir(exist_ok=True)
        CACHE.write_text(json.dumps(_cache))
    return game_factor(counts, length) * _cache[key]


def equivalent_trains(counts, cost):
    """Plain colored length (fractional) with the same expected turns."""
    plain = [mech_cost(counts, L, False) for L in range(1, 13)]
    if cost <= plain[0]:
        return cost / plain[0]
    for L in range(1, 12):
        lo, hi = plain[L - 1], plain[L]
        if lo <= cost <= hi:
            return L + (cost - lo) / (hi - lo)
    return 12 + (cost - plain[-1]) / (plain[-1] - plain[-2])


if __name__ == "__main__":
    c = CLASSIC_COUNTS
    print("sanity: simulated plain colored vs research closed form")
    for L in (1, 2, 4, 6, 8):
        print(f"  L={L}  sim {mech_cost(c, L, False):5.2f}  closed {route_cost(c, L, 'colored'):5.2f}")
    print("\nTunnels (classic deck, reveal 3): turns, equivalent trains")
    for grey in (False, True):
        for L in (1, 2, 3, 4, 5, 6):
            t, p = mech_cost(c, L, grey, tunnel=True), mech_cost(c, L, grey)
            print(f"  {'grey' if grey else 'col '} L={L}: plain {p:5.2f}  tunnel {t:5.2f}  "
                  f"+{t - p:4.2f} turns  = {equivalent_trains(c, t):4.2f} trains")
    print("\nFerries (grey, k locomotives required)")
    for L, k in ((1, 1), (2, 1), (2, 2), (3, 1), (3, 2), (4, 2), (4, 3), (6, 2), (7, 4)):
        t, p = mech_cost(c, L, True, ferry=k), mech_cost(c, L, True)
        print(f"  L={L} k={k}: plain {p:5.2f}  ferry {t:5.2f}  +{t - p:4.2f} turns  "
              f"= {equivalent_trains(c, t):4.2f} trains")
