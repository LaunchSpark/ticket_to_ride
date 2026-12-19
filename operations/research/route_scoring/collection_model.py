"""Isolated collection model: draw turns needed to afford ONE route.

A single player starts with an empty hand and wants one route of length L:

* colored: L cards of a fixed color (locomotives are wild);
* grey: L cards of any single color (the player chases whichever color is
  ahead in hand, counting the market).

The deck is the real finite deck with a 5-card market, the 3-locomotive
mulligan, and the face-up-locomotive rule (a face-up locomotive is the
whole turn and cannot be a second pick). Opponents churn the market between
turns: each takes two cards, half from the market at random, half blind;
their cards go to the discard (they get spent eventually).

Policy, per pick:
1. a useful face-up non-locomotive card -> take it;
2. first pick only: a face-up locomotive if it beats a blind pair
   (1 sure card vs 2 * P(blind card useful)), or if it finishes the route;
3. otherwise blind.

This is the "pure" cost of the route: every off-color card is waste. Real
play recycles some of that waste into other routes, so in-game marginal
cost sits between L/2 draw turns and this number.
"""
from __future__ import annotations

import random
import statistics
from dataclasses import dataclass


@dataclass
class Result:
    mean: float
    sd: float
    p90: float
    trials: int


class _Deck:
    def __init__(self, counts: dict[str, int], rng: random.Random):
        self.rng = rng
        self.draw = [c for c, n in counts.items() for _ in range(n)]
        rng.shuffle(self.draw)
        self.discard: list[str] = []
        self.market: list[str] = []
        self.refill()

    def _pop(self):
        if not self.draw:
            if not self.discard:
                return None
            self.draw, self.discard = self.discard, []
            self.rng.shuffle(self.draw)
        return self.draw.pop()

    def refill(self):
        while len(self.market) < 5:
            card = self._pop()
            if card is None:
                break
            self.market.append(card)
        guard = 0
        while self.market.count("L") >= 3 and guard < 20:
            guard += 1
            self.discard.extend(self.market)
            self.market = []
            while len(self.market) < 5:
                card = self._pop()
                if card is None:
                    break
                self.market.append(card)

    def take_face_up(self, i):
        card = self.market.pop(i)
        self.refill()
        return card

    def take_blind(self):
        return self._pop()

    def remaining_share(self, wanted: set[str]) -> float:
        pool = self.draw if self.draw else self.discard
        if not pool:
            return 0.0
        return sum(1 for c in pool if c in wanted) / len(pool)


def turns_to_collect(counts: dict[str, int], length: int, grey: bool, opponents: int = 2,
                     trials: int = 4000, seed: int = 0, target: str | None = None,
                     loco_policy: str = "smart", start_hand: int = 0,
                     opp_hold: float = 0.0) -> Result:
    """loco_policy: "smart" (1 > 2q rule), "never" (ExampleBot), "always" (whenever no match).

    opp_hold: mean number of turns an opponent keeps a drawn card before it
    reaches the discard pile (exponential). 0 = straight to discard. Real
    opponents hoard, which takes cards out of circulation and makes long
    single-color routes harder on decks with few locomotives.
    """
    rng = random.Random(seed)
    colors = [c for c, n in counts.items() if c != "L" and n > 0]
    outcomes = []
    for _ in range(trials):
        deck = _Deck(counts, rng)
        hand = {c: 0 for c in colors}
        locos = 0
        fixed = target or rng.choice(colors)
        for _ in range(start_hand):  # opening hand, dealt blind
            card = deck.take_blind()
            if card == "L":
                locos += 1
            elif card in hand:
                hand[card] += 1
        opp_cards: list[tuple[float, str]] = []  # (release turn, card)

        def opp_take(card, now):
            if card is None:
                return
            if opp_hold <= 0:
                deck.discard.append(card)
            else:
                opp_cards.append((now + rng.expovariate(1.0 / opp_hold), card))

        for _ in range(start_hand * opponents):  # opponents' opening hands
            opp_take(deck.take_blind(), 0)
        turns = 0
        while True:
            lead = max(colors, key=lambda c: (hand[c], deck.market.count(c))) if grey else fixed
            if hand[lead] + locos >= length:
                break
            turns += 1
            if turns > 200:
                break
            for pick in (0, 1):
                lead = max(colors, key=lambda c: (hand[c], deck.market.count(c))) if grey else fixed
                need = length - hand[lead] - locos
                if need <= 0:
                    break
                useful = [i for i, c in enumerate(deck.market) if c == lead]
                if useful:
                    hand[lead] += 1
                    deck.take_face_up(useful[0])
                    continue
                if pick == 0 and "L" in deck.market and loco_policy != "never":
                    q = deck.remaining_share({lead, "L"})
                    if loco_policy == "always" or need == 1 or 1.0 > 2.0 * q:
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
            # opponents churn the market and hold what they draw
            if opp_cards:
                keep = []
                for release, card in opp_cards:
                    (deck.discard.append(card) if release <= turns else keep.append((release, card)))
                opp_cards = keep
            for _ in range(opponents * 2):
                if deck.market and rng.random() < 0.5:
                    opp_take(deck.take_face_up(rng.randrange(len(deck.market))), turns)
                else:
                    opp_take(deck.take_blind(), turns)
        outcomes.append(turns)
    outcomes.sort()
    return Result(statistics.fmean(outcomes), statistics.pstdev(outcomes),
                  outcomes[int(0.9 * (len(outcomes) - 1))], trials)


if __name__ == "__main__":
    classic = {c: 12 for c in "RBUGOPWY"} | {"L": 14}
    for grey in (False, True):
        print("grey" if grey else "colored")
        for L in range(1, 11):
            r = turns_to_collect(classic, L, grey, trials=3000)
            print(f"  L={L:2d}  draw turns {r.mean:5.2f}  sd {r.sd:4.2f}  p90 {r.p90}")
