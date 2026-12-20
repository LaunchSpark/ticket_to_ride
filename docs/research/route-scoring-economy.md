# Route scoring and deck economy

**Date:** 2026-12-19
**Status:** Research result. Calibration code and raw sweeps live in
[`operations/research/route_scoring/`](../../operations/research/route_scoring/README.md).
**Used by:** `engine/state/route_economy.py`, `rules.score_table: "derived-v1"`,
`operations/tools/generate_map.py`, ExampleBot's draw rule
(plan: [`2026-12-19-route-score-economy.md`](../superpowers/plans/2026-12-19-route-score-economy.md)).

A map's route score table should follow from its train deck. A deck with
more locomotives, or fewer colors, makes every route cheaper to collect, so
routes should score less. A sparse deck makes long routes much harder. This
page records the model, its constants, and the evidence behind them, so
generated maps with any deck get a sensible table for lengths 1–10.

## Cost model

`C(L, deck)` is the expected number of turns a player spends on one route
of length `L`: draw turns to collect the cards from an empty hand, plus the
claim turn.

It is measured by a Monte Carlo of the real deck: finite deck, 5-card
market, 3-locomotive mulligan, face-up locomotive takes the whole turn, two
opponents churning the market. The policy is "take a matching face-up card;
on the first pick take a face-up locomotive if one sure wild beats a blind
pair (`1 > 2q`); else draw blind." See
[`collection_model.py`](../../operations/research/route_scoring/collection_model.py).

Findings:

- Collection is **linear in length**. Each deck has a rate `r` of useful
  cards per turn: classic 0.78, no locomotives 0.52, 5 colors 1.08.
- Costs bend upward only when a route nearly uses up its color
  (`n + l` ≲ 14 cards able to pay it, at length ≥ 8).
- Grey routes cost the same per card but start about one turn cheaper.

## Closed form

Fitted to the simulator on 57 deck compositions. Within 0.43 turns of the
simulator for 95% of (deck, length, kind) cases.

    pc = cards per color / deck size        (one color's share)
    pl = locomotives / deck size
    n  = mean cards per color,  l = locomotives

    r   = r0 + r1·pc + r2·pl + r3·pl²       useful cards per draw turn
    off = o0 + o1·pc + o2·pl + o3·pl²       head start, in cards
    C_isolated(L) = max(1, (L + off) / r) + g·max(0, L − 0.30·(n + l))² + 1

| kind | r0 | r1 | r2 | r3 | o0 | o1 | o2 | o3 | g |
|---|---|---|---|---|---|---|---|---|---|
| colored | 0.102 | 3.314 | 2.776 | −2.385 | −0.293 | 0.390 | 0.016 | 2.139 | 0.020 |
| grey | 0.132 | 3.217 | 2.848 | −2.830 | −2.065 | 3.800 | 4.655 | −4.889 | 0.045 |

The `−pl²` term is there because a face-up locomotive uses up the whole
turn, so extra locomotives stop helping. The closed form drifts for decks
with almost no locomotives at lengths 9–10 (up to 3 turns). Use the
simulator there, or avoid such routes (see [Long-route limits](#long-route-limits)).

## In-game correction

Forced-route games (one seat must claim a given colored route; failed
attempts kept, Kaplan-Meier restricted mean) match `C_isolated` within ~5%
on locomotive-rich decks. On decks with under ~17% locomotives they run
slower, and more so for longer routes:

    C(L) = C_isolated(L) · (1 + 0.215 · L · max(0, 0.17 − pl))

This halves the error (10% → 5% RMSE across 12 decks × lengths 4–10).
Opponents holding cards in hand was tested and is **not** the cause
([`fit_hold.py`](../../operations/research/route_scoring/fit_hold.py)).

## Score formula

    points(L) = round(0.2737 · L · C(L) + 0.251),  at least 1,
                strictly increasing in L

Fitted so the classic deck reproduces 1, 2, 4, 7, 10, 15 (RMSE 0.20). Classic
lengths 7–10 come out at 20, 26, 33, 41 (published: 18, 21, 27, 40; not
used in the fit).

Why `L · C` (trains × turns) rather than `C²`: on one deck both fit the
classic table, because `C` is proportional to `L`. They differ only when the
deck changes. `L · C` makes points per turn depend only on length, in any
deck, so a deck change rescales points per train, not the reward for a turn.
It is also the quantity ExampleBot games measure: the card-turns a route
ties up in hand.

The table is calibrated on **colored** routes. Grey routes are cheaper but
score the same, as in the published games.

| deck | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|
| classic (8 × 12 + 14 L) | 15 | 20 | 26 | 33 | 41 |
| no locomotives | 25 | 35 | 47 | 61 | 78 |
| 24 locomotives | 13 | 17 | 22 | 27 | 33 |
| 5 colors × 12 + 14 L | 11 | 14 | 18 | 23 | 28 |

## Face-up locomotives

When chasing one color, a visible locomotive always beats a blind pair
(`2q < 1` for any single color). Never taking one costs about 22% more turns
on the classic deck at every length (+2.6 turns for a 10), and about 12% on
a 5-color deck. When the plan needs several colors, `q` rises above 0.5 and
blind draws win. The rule compares `1` with `2q`, where `q` is the
probability that a blind card is a needed color or a locomotive.

Long routes are where locomotives get spent: on the classic deck, 44–49% of
a length 7–10 colored route was paid in locomotives, versus 5% for
lengths 1–3.

## Long-route limits

Share of forced length-10 colored attempts never finished, when the route is
added to a normal ticket plan:

| deck | 36 L | 8/color | 24 L | classic | 20/color | 6 L | 0 L |
|---|---|---|---|---|---|---|---|
| never finished | 1% | 4% | 10% | 18% | 38% | 54% | 98% |

With no locomotives, only 41% of attempts succeed even when the player
chases nothing else. A generator should not place colored routes of length
≥ 8 on a deck whose locomotive share is below 0.04. 0.04 is interpolated
between the 0-locomotive deck (fails) and the 6-locomotive deck (`pl` 0.059,
works when dedicated).

The score formula prices cost in turns, not this risk of failure.

## Calibration range

Added 2026-12-20, after the map balance audit.

- **Isolated model:** 4–8 colors, 6–24 cards per color, 0–40 locomotives.
- **In-game correction and ExampleBot sweeps:** decks of 74–174 cards, 45
  trains per player, a 4-card starting hand, 2–3 players.
- **Not inputs:** starting hand size and pieces per player. Both change
  how much of a route the opening hand pays for and how long a game runs.

Outside that range the table is an extrapolation. The known case is
London's real rules: 6 colors × 6 + 8 wilds (44 cards), a 2-card starting
hand and 17 buses. The isolated model covers the deck (`pl` 0.18, so no
in-game correction applies) and prices its routes at 1, 2, 3, 6. The
printed table is 1, 2, 4, 7, the classic table reused. The model pays less
because London's deck is cheaper to collect. Whether London's designers
meant to pay more per turn, or the 2-card hand and short game offset it,
has not been measured.

The map-data audit ([`map-data-audit.md`](map-data-audit.md), 2026-12-20)
entered most published decks and piece counts. London now carries its
44-card deck and 17 buses; United Kingdom (116 cards, 20 wilds),
Northern Lights (114) and both Rails & Sails maps (80) differ from the
classic deck too. These are the first real checks of deck effects, but
`meta.verified` is still false on them.

## Calibration data

| run | what | size |
|---|---|---|
| `iso_sweep.py`, `surrogate_data.py` | simulator on 13 + 44 decks, lengths 1–10, both kinds | 3000 / 1200 trials per cell |
| `game_sweep.py` | ExampleBot and locomotive-aware ExampleBot, 13 decks × 40 generated maps, 18 real maps | ~18,000 games |
| `force_sweep.py` | forced colored routes of length 4/6/8/10, dedicated and embedded | 12,480 games |

Bot caveat: ExampleBot uses route points as its path *cost*, so a higher
score makes it avoid a route. Its claim rates are not a fairness signal. The
sweeps measure turns and cards, not choices.
