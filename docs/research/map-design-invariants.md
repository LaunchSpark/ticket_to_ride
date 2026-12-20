# What makes a good map: invariants across the published maps

**Date:** 2026-12-20
**Status:** Research result, measured on `main` at `c8499b4`. Code and raw
output: [`operations/research/map_structure/`](../../operations/research/map_structure/README.md).
**Builds on:** [Route scoring and deck economy](route-scoring-economy.md), whose
turn-cost model `C(L, deck)` is the common currency here.

The 19 bundled maps look very different: 17 to 50 cities, 44 to 161 routes,
tunnels, ferries, country tickets. This page asks what they nevertheless
share, and which of their measurable traits predict how they play. The
answer is that published maps sit inside a narrow band on graph structure,
and inside that band **ticket length and the points-per-turn economy decide
how a game plays**, not centrality or connectivity.

## Method

**One currency: expected turns.** Every route is priced as `C`, the expected
turns to collect its cards and claim it (route-scoring research, in-game
corrected). Special mechanics are folded into the same unit
([`mech_cost.py`](../../operations/research/map_structure/mech_cost.py)
extends the research's collection simulator):

- **Tunnel:** after collecting, the claim reveals 3 deck cards. Each
  locomotive or card of the paid color costs one more card. If the hand
  cannot pay, the claim aborts: the turn is lost, the cards stay, and the
  player retries later. This follows `engine/modules/tunnels.py`.
- **Ferry:** `k` of the route's cards must be locomotives. A visible
  locomotive is always taken while the requirement is unmet.

Each cost is also given as *equivalent trains*: the plain colored length with
the same `C`. The simulator matches the research's closed form to within
0.1 turns at lengths 2–8 and 0.2 at length 1.

**Structure** ([`map_structure.py`](../../operations/research/map_structure/map_structure.py),
numpy only) covers:

- topology: degree, clustering, cycle rank, bridges, articulation points;
- spectra: eigenvector centrality and its inverse participation ratio
  (IPR), PageRank, the normalized Fiedler value and the conductance of its
  cut;
- distances: length-weighted betweenness;
- tickets: shortest-path load per edge, and the detour when the worst
  link on a ticket's path is blocked;
- colors: per color, per length, and per ticket corridor;
- economy: points per turn of routes and of tickets.

**Play.** QualifierBot mirror matches, 300 games per map, two players,
capabilities enforced (tunnels on for Europe, Switzerland and Nordic).
Self-play isolates the map: any seat bias or degenerate pattern belongs to
the map, not to a bot mismatch. 18 maps were played. London is excluded
because it cannot finish under its current bundle (see [London](#london)).
Structure and play were compared with Spearman rank correlation.

**Scope.** Apart from the three tunnel maps, every bundle still carries the
classic rules that `operations/tools/convert_maps.py` stamps on every map:
45 pieces, the 110-card 8-color deck and the longest-path bonus. Results
describe each board *under classic rules*, and should be re-run when per-map
rules land.

## Mechanics as turn costs

Classic deck, 3-card reveal:

| route | plain `C` | with mechanic | extra turns | equivalent trains |
|---|---|---|---|---|
| colored tunnel, L = 1 | 2.24 | 3.45 | +1.22 | 2.07 |
| colored tunnel, L = 3 | 4.62 | 5.85 | +1.23 | 3.90 |
| colored tunnel, L = 6 | 8.79 | 10.14 | +1.35 | 6.91 |
| grey ferry, L = 1, 1 loco | 2.02 | 2.93 | +0.91 | 1.61 |
| grey ferry, L = 2, 1 loco | 2.29 | 3.53 | +1.25 | 2.13 |
| grey ferry, L = 2, 2 locos | 2.29 | 5.16 | +2.88 | 3.40 |
| grey ferry, L = 4, 3 locos | 4.70 | 7.71 | +3.01 | 5.21 |
| grey ferry, L = 6, 2 locos | 7.39 | 7.55 | +0.16 | 5.09 |

- **A tunnel costs a flat ~1.2 turns at every length**, about one extra
  train. Relative to the route, it hurts short tunnels most: a 1-tunnel
  costs as much as a plain 2.
- **The best tunnel policy is to try with no spare cards.** Holding a
  buffer of 1, 2 or 3 extra cards before claiming costs 3.6 / 4.65 / 5.83
  turns for a colored 1-tunnel, against 3.45 with no buffer. Aborting and
  retrying is cheaper than insurance.
- **A ferry costs about one turn for each locomotive beyond what the
  route would use anyway.** Long routes already absorb locomotives (44–49% of
  a 7–10 route is paid in them, per the route-scoring research), so a
  length-6 ferry needing 2 is almost free. Short, locomotive-dense ferries
  are expensive.

**Verified in play** ([`tunnel_ablation.py`](../../operations/research/map_structure/tunnel_ablation.py),
300 games per arm, same seeds):

| map | turns, tunnels off → on | surcharge decisions aborted | aborts per tunnel claimed |
|---|---|---|---|
| Europe | 88.1 → 93.2 | 94% | 1.03 |
| Switzerland | 98.1 → 116.3 | 92% | 1.01 |
| Nordic | 101.3 → 105.1 | 90% | 0.94 |

The bot follows the try-first policy, loses about one turn per tunnel
it claims, and games lengthen by roughly the number of aborts. That
matches the modelled +1.2 turns, with the remaining fraction being extra
cards. Ticket completion barely moves (±0.015), so tunnels act as a tax on
tempo rather than a barrier.

**Published tables do not price mechanics.** Tunnels and ferries score the
same as plain routes of their length, so they pay 74–94% of a plain route's
points per turn (Switzerland 0.74, Northern Lights 0.75, Europe 0.77). In
points the gap is small (under one point per route on average) because
mechanic routes are mostly short. In trains it is not: they add the
equivalent of about 40 plain trains of cost to Switzerland and Northern
Lights, 26 to Europe, and 19 to Italy and to Nordic.

## Invariants: what every published map shares

Ranges over the 18 distinct boards (`usa_1910` shares Classic's board).

| property | range (median) | reading |
|---|---|---|
| ticket value vs shortest path, rank correlation | 0.84–1.00 (0.99) | **tickets are priced at their shortest path in trains**; India, London, Nordic and Poland exactly, Classic within 1% |
| detour when the worst link of a ticket path is blocked | 1.19–1.45× (1.31) | **every ticket has a backup about 30% longer**; only 0–4% of tickets can be cut off entirely |
| ticket points per turn ÷ average route points per turn | 1.56–1.95 (1.80) | **a ticket pays ~1.8× routes per turn of investment**, mechanics included |
| trains per color, spread across 8 colors | CV 0–0.09 (0.036) | **each color gets the same track** (exceptions below) |
| colors present at each length (normalized entropy) | 0.77–1.00 (0.95) | every color appears at every common length |
| mean degree | 3.0–4.4 (4.1) | about four neighbors per city |
| clustering | 0.19–0.44 (0.35) | many triangles, so local detours exist |
| independent cycles per city | 0.52–1.20 (1.06) | about one loop per city |
| bridges | 0 on 11 maps | dead ends only at borders (Switzerland 16, Poland 7) |
| normalized Fiedler value | 0.016–0.19 (0.055) | no map splits into weakly joined halves (Japan is the narrowest) |
| eigenvector IPR (1 = spread evenly) | 1.4–4.4 (2.1) | centrality is spread, not one hub (Switzerland is the most concentrated) |
| PageRank max × n | 1.4–2.4 (1.56) | the top city is only ~1.5× the average |
| ticket distance ÷ pieces | 0.11–0.25 (0.21) | an average ticket uses about a fifth of a player's trains |
| claimable trains ÷ pieces held, 2 players | 1.7–3.4 (2.6), London 0.9 | **the board always has room to finish** (see London) |

**Length mix.** Pooled over all maps, 23% of routes have length 1, 32%
length 2, 23% length 3 and 13% length 4. Lengths 5, 6, 7 and 8+ make up 5%,
3%, 2% and 0.5%. Grey is 20–27% of routes at each length from 1 to 5 and
rises to a third or more for 6 and up.

**Color, more precisely.** Designers balance *track per color*, not *where
the colors sit*. The share of ticket shortest-path load carried by each color
varies far more (CV 0.10–0.68, median 0.26). In other words, the hot
corridors are not color-balanced. The 8-color exceptions are deliberate
features of those maps:

- **South Korea** colors whole regions alike: the doubles around Busan are
  blue/blue. Distinct colors per incident lane is 0.37 there, against
  0.9–1.0 everywhere else.
- **The UK** puts its long routes in grey: only one color owns a colored
  route of length 4 or more.
- **London and both Rails & Sails maps** use 6 colors, so 24 of the 110
  cards in the stamped classic deck are dead for colored routes.

## What predicts how a map plays

18 maps against about 1,000 structure × gameplay pairs means roughly 35
correlations above |ρ| = 0.5 by chance. Only |ρ| ≥ 0.7 with a clear mechanism
is reported as a finding (full list in `results/correlate.txt` after a run).

| gameplay outcome | strongest structural driver | ρ |
|---|---|---|
| tickets completed | share of tickets 15+ trains long | −0.75 |
| tickets completed | mean distance between cities, in trains | −0.74 |
| tickets left impossible | mean route length | +0.78 |
| tickets left impossible | average route points per turn | +0.78 |
| game length (turns) | average route points per turn | −0.84 |
| score spread / victory margin | turns needed for an average ticket | +0.71 / +0.70 |
| claim spread across routes | number of mechanic routes | +0.82 |
| trains left at the end | extra turns from mechanics | +0.75 |

1. **Ticket length is the main lever.** Short-ticket maps complete almost
   everything: Poland 96%, Iberia 95%, India 93%. Long-ticket maps don't:
   Europe 77%, Italy 79%, Classic 81%. Scores fall with them.
2. **Long-route economies turn the game into a race.** When routes pay more
   per turn (more long routes, higher mean length), games are shorter and
   more tickets die unfinished. Points per turn climb steeply with length on
   the classic table (0.49 for a 1, 1.69 for a 6), so long routes pull
   players away from tickets.
3. **Expensive tickets make blowouts.** The turns a typical ticket needs
   predict margin and score spread. Italy is the extreme: margin 65 against
   26–48 elsewhere, from long tickets plus 7-length ferries that need 4
   locomotives.
4. **Mechanics spread claims and slow the endgame.** Mechanic-heavy maps
   use more of their routes and finish with more trains unplaced. The
   tunnel ablation shows the slowdown directly. The claim-spread link is
   partly about *which* maps have mechanics; treat it as suggestive.
5. **Seat balance is a property of the game, not of maps.** Every map's
   first-seat win rate is 48–57%, within noise, and no structural metric
   predicts it (all |ρ| ≤ 0.53). Pooled over 5,100 games on 17 boards, seat 0
   wins **52.2%** (z = 3.1): a small first-player edge shared by every map.
6. **Centrality and connectivity do not predict play.** Eigenvector
   centrality, its IPR, PageRank concentration, the Fiedler value and node
   and edge betweenness all stay within |ρ| ≤ 0.34 of every gameplay outcome.
   This does not make them irrelevant. Published maps all sit inside the
   narrow band in the invariants table, and within it the ticket and route
   economy dominates. A generated map outside that band is untested.

## Scoring tables

The route-scoring model derives a table from the deck. Against it:

- **Lengths 7–8 are underpaid on the classic deck:** published 18 and 21,
  derived 20 and 26. Points per turn flatten at 7–8 (1.74, 1.78) and jump
  at 9–10 (2.02, 2.68).
- **Mechanic routes are underpaid** by 6–26% in points per turn, as above.
- **London's real deck** (6 colors × 6 + 8 wilds) makes routes about 20%
  cheaper (`C(4)` 4.91 against 6.08 classic). Its derived table is 1, 2, 3, 6
  against the printed 1, 2, 4, 7, so London pays slightly over the model per
  turn.

## London

London is the one map that breaks the capacity invariant, and the reason is
its rules, not its board. Checked against the official 2019 rulebook (text
confirmed directly for pieces, deck, end trigger, double lanes and ticket
draws; starting hand, opening deal and districts from secondary sources):

| | real game | bundle |
|---|---|---|
| pieces | 17 buses | 45 |
| deck | 44 cards: 6 colors × 6 + 8 wild | 110: 8 × 12 + 14 |
| ticket draw | 2, keep ≥ 1 | 3 (opening keep 2) |
| second lane of a double closed | 2 players only | 2 and 3 players |
| end bonus | districts, 1–5 points | longest path, 10 |
| players | 2–4 | 2–5 |
| starting hand | 2 cards | engine deals 4 |

With 45 pieces, a 2-player London has 81 claimable trains against 90 held.
The game ends only when someone places 43 of those 81, so in
[`london_check.py`](../../operations/research/map_structure/london_check.py)
**27 of 40 seeds never end**. Each one stalls with all 35 single lanes taken
and only closed second lanes left. A corrected copy (17 buses, real deck,
ticket and lane rules) finishes all 300 games: first seat wins 55%, 77% of
tickets are completed and games run 33 turns. The starting hand and districts
are not modelled yet.

The engine has no rule for a game in which nobody can claim. Any map whose
capacity falls near the players' supply can stall the same way.

## A checklist for generated maps

Bands taken from the published maps. Outside them, behavior is untested.

- **Capacity:** claimable trains in a 2-player game at 1.7–3.4× the pieces
  held, and the whole board at 0.9–1.8× the pieces at the maximum player
  count. Never below 1.
- **Tickets:** value equal to the shortest path in trains. Mean ticket
  distance about 0.2× the pieces. Tune completion with the share of
  tickets 15+ trains long (0–24% on published maps).
- **Redundancy:** every ticket blockable only to a detour of about 1.2–1.5×.
  About one independent cycle per city, clustering about 0.3–0.4, no bridges
  except deliberate dead ends.
- **Economy:** ticket points per turn about 1.6–1.9× route points per turn.
  Use the length mix (most routes 1–3, under 10% at 5+) to set how much the
  game is a route race.
- **Color:** equal trains per color, every color at every common length,
  grey about a quarter of routes and more for long ones.
- **Mechanics:** price them in turns. A tunnel adds about 1.2, a ferry about 1
  per locomotive beyond the natural share. Either raise their score or accept
  that they pay 75–95% per turn.
- **Score table:** derive it from the deck (`score_model.score_table`) rather
  than copying the classic one, especially for non-classic decks.

## Caveats

- Classic rules on 15 of 18 maps. Re-run when per-map pieces, decks and
  bonuses land.
- One bot in mirror play: this measures the map, not skill expression, and
  QualifierBot's routing preferences shape claim patterns.
- 18 data points per correlation. Effects at |ρ| ≈ 0.5–0.6 are not claimed.
- The mechanic costs use the classic deck and an isolated collector with the
  research's in-game correction. They do not model an opponent racing for
  the same tunnel.

## Reproduce

```
uv run python operations/research/map_structure/map_structure.py
uv run python operations/research/map_structure/run_gauntlet.py --games 300   # ~20 min
uv run python operations/research/map_structure/correlate.py
uv run python operations/research/map_structure/tunnel_ablation.py --games 300
uv run python operations/research/map_structure/london_check.py --games 300
uv run python operations/research/map_structure/mech_cost.py
```
