# What makes a good map: invariants across the published maps

**Date:** 2026-12-20
**Status:** Research result. Map data as of the rules audit (`dc7a32d`,
unchanged on `main` at `33352d9`). Code and raw output:
[`operations/research/map_structure/`](../../operations/research/map_structure/README.md).
**Builds on:** [Route scoring and deck economy](route-scoring-economy.md), whose
turn-cost model `C(L, deck)` is the common currency here, and the
[map data audit](map-data-audit.md), which gave each map its real pieces,
deck, ticket deal and bonuses.

The 19 bundled maps look very different: 17 to 50 cities, 44 to 161 routes,
17 to 60 pieces, decks of 44 to 116 cards, tunnels, ferries, country
tickets. This page asks what they nevertheless share, and which of their
measurable traits predict how they play. Short answer:

- **On graph structure, published maps sit in one narrow band.** About four
  neighbors per city, a loop per city, no hub, and every ticket has a backup
  route about 30% longer.
- **Ticket pricing and color balance follow the same rules everywhere.**
- **One trait predicts how a map plays: the share of a player's trains an
  average ticket needs.** Centrality and connectivity predict nothing.

## Method

**One currency: expected turns.** Every route is priced as `C`, the expected
turns to collect its cards and claim it on *that map's deck* (route-scoring
research, in-game corrected). Special mechanics are folded into the same unit
([`mech_cost.py`](../../operations/research/map_structure/mech_cost.py)
extends the research's collection simulator):

- **Tunnel:** after collecting, the claim reveals 3 deck cards. Each
  locomotive or card of the paid color costs one more card. If the hand
  cannot pay, the claim aborts: the turn is lost, the cards stay, and the
  player retries later. This follows `engine/modules/tunnels.py`, and
  tunnels are priced only on maps that enable the module.
- **Ferry:** `k` of the route's cards must be locomotives. A visible
  locomotive is always taken while the requirement is unmet.

Each cost is also given as *equivalent trains*: the plain colored length with
the same `C`. On the classic deck the simulator matches the research's
closed form to within 0.1 turns at lengths 2–8 and 0.2 at length 1.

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
- economy: points per turn of routes and of tickets, using each map's deck,
  pieces and score table.

**Play.** QualifierBot mirror matches, 300 games per map, two players, all 19
maps, capabilities enforced (tunnels on for Europe, Switzerland and Nordic;
globetrotter bonuses where the bundle sets them). Self-play isolates the map:
any seat bias or degenerate pattern belongs to the map, not to a bot
mismatch. Structure and play were compared with Spearman rank correlation.

**Not in the numbers:** the mechanics the audit lists as unmodelled. These
include Japan's shared bullet trains, UK technology cards, the Rails & Sails
ship economy, and London districts, as well as regional bonuses and bonus
cards. Japan in particular plays as an incomplete game (see
[Japan](#japan)).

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
- **The best tunnel policy is to try with no spare cards.** Holding a buffer
  of 1, 2 or 3 extra cards before claiming costs 3.60 / 4.65 / 5.83 turns
  for a colored 1-tunnel, against 3.45 with no buffer. Aborting and retrying
  is cheaper than insurance.
- **A ferry costs about one turn for each locomotive beyond what the route
  would use anyway.** Long routes already absorb locomotives (44–49% of a
  7–10 route is paid in them, per the route-scoring research), so a
  length-6 ferry needing 2 is almost free. Short, locomotive-dense ferries
  are expensive.

**Verified in play** ([`tunnel_ablation.py`](../../operations/research/map_structure/tunnel_ablation.py),
300 games per arm, same seeds, audited rules):

| map | turns, tunnels off → on | surcharge decisions aborted | aborts per tunnel claimed |
|---|---|---|---|
| Europe | 88.1 → 93.2 | 94% | 1.03 |
| Switzerland | 87.9 → 101.5 | 92% | 1.01 |
| Nordic | 90.6 → 93.2 | 92% | 0.98 |

The bot follows the try-first policy, loses about one turn per tunnel it
claims, and games lengthen by roughly the number of aborts. That matches
the modelled +1.2 turns, with the remaining fraction being extra cards.
Ticket completion moves by at most 0.015, so tunnels act as a tax on tempo
rather than a barrier. The Nordic and Swiss locomotive restrictions (wilds
only on tunnels or ferries) are not modelled, so these costs are lower
bounds there.

**Published tables do not price mechanics.** Tunnels and ferries score the
same as plain routes of their length, so they pay 74–94% of a plain route's
points per turn (Switzerland 0.74, Europe 0.77, Northern Lights 0.80). In
points the gap is small (under one point per route on average) because
mechanic routes are mostly short. In trains it is not: mechanics add the
equivalent of 40 plain trains of cost to Switzerland, 32 to Northern
Lights, 26 to Europe, and 19 to Italy and to Nordic.

## Invariants: what every published map shares

Ranges over the 18 distinct boards (`usa_1910` shares Classic's board).
Japan is listed separately where its missing bullet-train mechanic
distorts a value ([Japan](#japan)).

| property | range (median) | reading |
|---|---|---|
| ticket value vs shortest path, rank correlation | 0.84–1.00 (0.99) | **tickets are priced at their shortest path in trains**; India, London, Nordic and Poland exactly, Classic within 1% |
| detour when the worst link of a ticket path is blocked | 1.19–1.45× (1.31) | **every ticket has a backup about 30% longer**; only 0–4% of tickets can be cut off entirely |
| ticket points per turn ÷ average route points per turn | 1.51–1.95 (1.76) | **a ticket pays ~1.75× routes per turn of investment**, on each map's own deck, mechanics included |
| average ticket distance ÷ pieces | 0.14–0.32 (0.22); Japan 0.54 (0.11 with shared bullet routes) | **an average ticket uses about a fifth of a player's trains** |
| whole board ÷ (pieces × max players) | 1.16–1.96; 9 maps at 1.32–1.42; Japan 2.79 | **at full table the board holds about 1.35× everyone's trains** |
| claimable trains ÷ pieces held, 2 players | 2.0–3.5; Japan 5.9 | the board always has room for a 2-player game to finish |
| trains per color, spread across colors in use | CV 0–0.09 (0.036) | **each color gets the same track** (exceptions below) |
| colors present at each length (normalized entropy) | 0.77–1.00 (0.95) | every color appears at every common length |
| mean degree | 3.0–4.4 (4.1) | about four neighbors per city |
| clustering | 0.19–0.44 (0.35) | many triangles, so local detours exist |
| independent cycles per city | 0.52–1.20 (1.06) | about one loop per city |
| bridges | 0 on 11 maps | dead ends only at borders (Switzerland 16, Poland 7) |
| normalized Fiedler value | 0.016–0.19 (0.055) | no map splits into weakly joined halves (Japan is the narrowest) |
| eigenvector IPR (1 = spread evenly) | 1.4–4.4 (2.1) | centrality is spread, not one hub (Switzerland is the most concentrated) |
| PageRank max × n | 1.4–2.4 (1.56) | the top city is only ~1.5× the average |

**Length mix.** Pooled over all maps, 23% of routes have length 1, 32%
length 2, 23% length 3 and 13% length 4. Lengths 5, 6, 7 and 8+ make up 5%,
3%, 2% and 0.5%. Grey is 20–27% of routes at each length from 1 to 5 and
rises to a third or more for 6 and up.

**Color, more precisely.** Designers balance *track per color*, not *where
the colors sit*. The share of ticket shortest-path load carried by each color
varies far more (CV 0.10–0.68, median 0.26). In other words, the hot
corridors are not color-balanced. The exceptions to equal track are
deliberate:

- **South Korea** colors whole regions alike: the doubles around Busan are
  blue/blue. Distinct colors per incident lane is 0.37 there, against
  0.9–1.0 everywhere else.
- **The UK** puts its long routes in grey: only one color owns a colored
  route of length 4 or more.
- **London and both Rails & Sails maps** use 6 colors, and their audited
  decks match.

## What predicts how a map plays

19 maps against about 1,000 structure × gameplay pairs means roughly 35
correlations above |ρ| = 0.5 by chance. Only |ρ| ≥ 0.7 with a clear mechanism
is reported as a finding (full list in `results/correlate.txt` after a run).
Pieces now differ by map (17 to 60), so raw scores and margins mostly scale
with piece count. Margins are therefore compared as a share of the mean
score.

| gameplay outcome | structural driver | ρ, all 19 | ρ, without Japan |
|---|---|---|---|
| tickets completed | ticket distance ÷ pieces | −0.74 | −0.69 |
| tickets left impossible | ticket distance ÷ pieces | +0.76 | +0.71 |
| margin ÷ mean score | ticket distance ÷ pieces | +0.78 | +0.75 |
| claim spread across routes | number of mechanic routes | +0.82 | — |

1. **Ticket demand relative to train supply is the lever.** Where an average
   ticket needs about a fifth of a player's trains or less, nearly everything gets
   completed and games are close: India 93% completed with margin 21% of
   score, Rails & Sails World 93% / 23%, Poland 91% / 22%. Where tickets need
   a quarter or more: Italy 73% / 75%, Old West 76% / 56%, London 78% / 43%.
   Japan, at 0.54, completes 52% with margin 82%. This one ratio combines
   ticket length and piece count, and it predicts better than either alone.
2. **Absolute swings scale with ticket values.** Mean ticket value predicts
   raw margin (+0.86) and score spread (+0.84), but not margin as a share of
   score (+0.12). Bigger tickets make bigger numbers, not lopsided games.
3. **Mechanics spread claims.** Maps with more tunnels and ferries use more
   of their routes. The tunnel ablation shows they also slow the game.
   Because the link is partly about *which* maps have mechanics, treat it as
   suggestive.
4. **Seat balance is a property of the game, not of maps.** Every map's
   first-seat win rate is 46–59%. No structural metric predicts it, and game
   length only weakly (−0.36). Pooled over 5,400 games on 18 boards, seat 0
   wins **52.1%** (z = 3.1): a small first-player edge shared by every map.
   Japan (59%) and Poland (58%) are the highest, both about 3 standard errors
   from 50%, which is borderline for 19 maps.
5. **Centrality and connectivity do not predict play.** Eigenvector
   centrality, its IPR, PageRank concentration and the Fiedler value stay
   below |ρ| = 0.5 against every outcome. Node betweenness concentration
   reaches 0.52–0.57 against raw margin, score spread, trains left and game
   length. That is below the bar, and only on outcomes that scale with piece
   count. This does not make these metrics irrelevant. Published maps all sit inside the narrow
   band in the invariants table, and within it ticket demand dominates. A
   generated map outside that band is untested.

### What changed from the classic-rules run

The first pass (`c8499b4`) ran every map except the tunnel maps on classic
rules (45 pieces, 110-card deck, longest path). Most results held. One did
not:

- **Held:** ticket length driving completion, the invariants table, seat
  balance (52.2% then, 52.1% now), centrality predicting nothing, and the
  tunnel cost.
- **Vanished:** route points per turn predicted game length (−0.84) and
  impossible tickets (+0.78) under shared classic rules. Under real rules it
  predicts nothing (|ρ| ≤ 0.14). That effect came from every map having the
  same 45 pieces, not from the boards.
- **Sharpened:** ticket length was a good predictor in raw trains (−0.75);
  divided by each map's real piece count, it also predicts closeness of play.

## Scoring tables

The route-scoring model derives a table from each map's deck
(`score_model.score_table`). Against the printed tables:

| deck | maps | printed differs from derived |
|---|---|---|
| classic 110 | Europe, Germany, Italy, Old West, India, Nordic | 7 → 18 vs 20, 8 → 21 vs 26, 9 → 27 vs 33: **long routes are underpaid** |
| London 44 (6 × 6 + 8 wild) | London | 3 → 4 vs 3, 4 → 7 vs 6 |
| Rails & Sails 80 (6 × 11 + 14 wild) | both Rails & Sails | every length from 3: 3 → 4 vs 3, 6 → 15 vs 12, 9 → 27 vs 25 |
| 116 with 20 wild | UK | 4 → 7 vs 6 up to 10 → 40 vs 35 |
| 114 with 18 wild | Northern Lights | 4 → 7 vs 6 |

- **On the classic deck, lengths 7–9 are underpaid.** Points per turn
  flatten at 7–8 (1.74, 1.78) and only jump at 9–10.
- **Small or wild-rich decks overpay** if they keep the classic table:
  cards are cheaper (London `C(4)` is 4.91 turns against 6.08 classic), so
  routes should score less. Every published map kept the classic values. The
  Rails & Sails comparison ignores its ship deck, which the engine does not
  model.
- **Mechanic routes are underpaid** by 6–26% in points per turn, as above.

## London

London was the one map that broke the capacity invariant, and the cause was
its rules, not its board. Up to `c8499b4` its bundle carried classic rules,
45 pieces each. A 2-player game then had 81 claimable trains against 90 held,
and ended only when someone placed 43 of the 81, so **27 of 40 seeds never
ended**. Each stalled with all 35 single lanes taken and only closed second
lanes left. The engine has no rule for a game in which nobody can claim.

The rules audit gave London its real rules, checked against the official
2019 rulebook: 17 buses, a 44-card deck (6 colors × 6 + 8 wild), ticket draws
of 2 keeping at least 1, double lanes closed only with 2 players, and no
longest path. On the shipped bundle now, 0 of 40 seeds stall
([`london_check.py`](../../operations/research/map_structure/london_check.py)).
Over 300 games, first seat wins 56%, 78% of tickets are completed and games
run 33 turns. London's board-to-pieces ratio at four players is 1.40, inside
the band most maps share. Still unmodelled: the 2-card starting hand (the
engine deals 4) and district bonuses.

## Japan

Japan is the outlier in every ticket-demand number above: an average ticket
needs 0.54 of a player's trains, against 0.14–0.32 elsewhere, and
QualifierBot completes only 52% of tickets. The cause is the one mechanic
the engine does not play: **shared Bullet Trains**. The rules below are
checked against the official 2019 rulebook (Map Collection Vol. 7,
pp. 2–3).

- **Supply.** Each player has 20 own trains. A shared supply holds 16 white
  Bullet Train pieces.
- **Claiming a bullet route.** Pay cards of any one color equal to the
  length, with locomotives wild, as on a grey route. Place one shared piece.
  No own trains are used and **no route points are scored**. Instead the
  claimant moves up a Bullet Train Track by the number of cards played.
- **Shared use.** Once claimed, a bullet route counts toward **every
  player's** tickets.
- **Running out.** When the 16 pieces are gone, the unclaimed bullet routes
  become ordinary private grey routes.
- **End.** The final round starts only when a player has 2 or fewer own
  trains **and** the supply has 2 or fewer pieces. So at least 14 of the
  16 pieces are always built.
- **Bonus by track rank** (ties take the rank's points; the next player
  takes the rank after the tied group):

  | players | 1st | 2nd | 3rd | 4th | 5th | built none |
  |---|---|---|---|---|---|---|
  | 5 | +25 | +15 | +5 | −5 | −10 | −20 |
  | 4 | +20 | +10 | 0 | −10 | | −20 |
  | 3 | +15 | +5 | −10 | | | −20 |
  | 2 | +10 | −10 | | | | −20 |

- **Routes.** 23 of the bundle's 25 grey routes, 59 spaces in all, are
  bullet routes. Ginza–Tokyo is plain grey (rulebook Tokyo inset).
  Kokura–Matsuyama is plain grey per the fan wiki only; the rulebook does
  not show it. There is no longest path or globetrotter.

**Priced in own trains**
([`japan_bullet.py`](../../operations/research/map_structure/japan_bullet.py)),
the average ticket changes completely once the network is shared:

| assumption | ticket distance ÷ own trains | tickets routed over bullets | bullet spaces per ticket |
|---|---|---|---|
| every route private (engine today) | 0.535 | 0% | 0 |
| the 16 most useful bullet routes built | **0.109** | 81% | 9.7 |
| all 23 built (not allowed: 16 pieces) | 0.078 | 85% | 10.8 |

With the network shared, Japan moves from far above the 0.14–0.32 band to
below it. The ticket cost does not vanish; it moves. The 16 most useful
bullet routes are 40 spaces of cards that someone must collect and claim
for no route points: about 49 turns of `C` on Japan's deck, spread across
the table. The bonus table makes paying in worthwhile: a player who
builds nothing loses 20, and at 4–5 players the leader gains 20–25. In turn-cost terms each bullet
claim is a route bought with points from the bonus table instead of the
score table, and its benefit goes to every player, opponents included.

Capacity also changes. Counting only routes that consume own trains, the
board holds 2.39× the pieces of a five-player table, down from 2.79. That
is still above every other map's 1.16–1.96: Japan's 20-train supply ends
the game with much of the board unclaimed.

**What this means for the findings.** Japan's self-play numbers (52%
completed, margin 82% of score, first seat 59%) describe a different game
from the published one. The ticket-demand finding holds without Japan
(ρ −0.69, +0.71, +0.75 in the table above), so it does not rest on this
outlier. Japan is the only published map where players share track, so it
tests whether the ratio should count shared routes. The prediction: with
the module, Japan should complete tickets like the low-demand maps
(India, Poland, Rails & Sails World at 91–93%), and its spread should come
from the bonus table rather than from tickets. The module is being built
on the per-map rules work; rerun the gauntlet when it lands.

## A checklist for generated maps

Bands taken from the published maps. Outside them, behavior is untested.

- **Capacity:** the whole board about 1.35× (1.2–2.0) the pieces held at
  the maximum player count, and at least 2× the pieces held with 2 players.
  Never near 1: a game that runs out of claimable routes before the end
  trigger cannot finish.
- **Ticket demand:** average ticket distance about 0.2× pieces (0.14–0.32).
  This is the main dial for completion rate and closeness of play. Count it
  in own trains: shared routes, like Japan's bullet lines, lower it.
- **Ticket pricing:** value equal to the shortest path in trains.
- **Redundancy:** every ticket blockable only to a detour of about 1.2–1.5×.
  About one independent cycle per city, clustering about 0.3–0.4, no bridges
  except deliberate dead ends.
- **Economy:** ticket points per turn about 1.5–1.9× route points per turn.
- **Color:** equal track per color, every color at every common length,
  grey about a quarter of routes and more for long ones.
- **Mechanics:** price them in turns. A tunnel adds about 1.2, a ferry about 1
  per locomotive beyond the natural share. Either raise their score or accept
  that they pay 75–95% per turn.
- **Score table:** derive it from the deck (`score_model.score_table`, or
  `score_table: "derived-v1"` in a bundle) rather than copying the classic
  one, especially for small or wild-rich decks.

## Caveats

- Mechanics the audit lists as unmodelled are absent. Japan is effectively
  a different game without its shared bullet trains ([Japan](#japan)).
- One bot in mirror play: this measures the map, not skill expression, and
  QualifierBot's routing preferences shape claim patterns.
- 19 data points per correlation. Effects at |ρ| ≈ 0.5–0.6 are not claimed.
- The mechanic cost tables use the classic deck and an isolated collector
  with the research's in-game correction. They do not model an opponent
  racing for the same tunnel, or locomotive restrictions.

## Reproduce

```
uv run python operations/research/map_structure/map_structure.py
uv run python operations/research/map_structure/run_gauntlet.py --games 300   # ~25 min
uv run python operations/research/map_structure/correlate.py
uv run python operations/research/map_structure/tunnel_ablation.py --games 300
uv run python operations/research/map_structure/london_check.py --games 300
uv run python operations/research/map_structure/japan_bullet.py
uv run python operations/research/map_structure/mech_cost.py
```
