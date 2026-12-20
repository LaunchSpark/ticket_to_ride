# Route scoring vs deck economy

> Write-up: [docs/research/route-scoring-economy.md](../../../docs/research/route-scoring-economy.md).
> Engine integration: [docs/superpowers/plans/2026-12-19-route-score-economy.md](../../../docs/superpowers/plans/2026-12-19-route-score-economy.md).
>
> **Engine version:** the sweep scripts (`game_sweep.py`, `force_sweep.py`) were run against the
> pre-refactor engine at `52cfc47` (CSV maps, class-attribute deck counts). They do not run on the
> bundle engine until plan Task 5 ports them. `collection_model.py` and `score_model.py` are
> engine-independent. Raw sweep output (`results/`) is not committed; re-run the scripts to regenerate it.

Goal: a route score table that follows from the train-deck composition, and
extends to lengths 7-10, so randomly generated maps with any deck get
sensible route values.

## Result

    points(L) = 0.2737 * L * C(L, deck) + 0.251    (rounded, >= 1, strictly increasing)
    C = C_isolated * (1 + 0.215 * L * max(0, 0.17 - pl))   # in-game correction

`C` = expected turns to collect one colored route's cards from an empty hand
(competent policy: matching face-up cards, face-up locomotives when one sure
wild beats a blind pair) + 1 claim turn. Fitted on the classic table
(RMSE 0.20 on lengths 1-6). Classic deck prediction for 7-10: 20, 26, 33, 40
(published 18, 21, 27, 40 -- not used in the fit).

`python score_model.py --counts R=12,...,L=14` or `--map bundle.json [--simulate]`.

Closed form for C (within 0.43 turns of the simulator for 95% of cases;
use `--simulate` for decks with ~no locomotives at length 9-10):

    r = 0.102 + 3.314*pc + 2.776*pl - 2.385*pl^2     useful cards / turn
    C = max(1, (L + off)/r) + 0.02*max(0, L - 0.3*(n+l))^2 + 1

pc = one color's share of the deck, pl = locomotive share.

## Findings

* Collection cost is linear in length: ~1/r draw turns per card. Classic
  r = 0.78; no locomotives 0.52; 5 colors 1.08. Convexity only appears when
  a route nearly exhausts its color (n + l <= ~14 at length >= 8).
* The classic table is convex because points scale with L x C (trains x
  turns), not because cards get harder to collect.
* Never taking face-up locomotives (ExampleBot) costs ~22% more turns on the
  classic deck at every length (+2.6 turns at L=10); ~12% on a 5-color deck.
  When chasing one color, taking a visible locomotive is always right;
  with several colors needed, blind draws win -- hence the loco-aware bot
  decides on q = P(blind card is needed color or wild).
* Long routes are locomotive sinks: 44-49% of a 7-10 colored route's cost is
  paid in locomotives (5% for lengths 1-3).
* In ExampleBot games (13 decks x 40 generated maps x 15 games, both bots),
  the in-game card-holding cost per route moves with deck as the model's C
  does (e.g. 5 colors: 0.70 in-game vs 0.77 model, relative to classic).

## Forced-route attempts (force_sweep.py, analyze_force.py)

To avoid only seeing the lucky claims, bot_0 is forced to pursue one colored
route of length 4/6/8/10 (13 decks x 40 maps x 3 games x 2 modes = 12,480
games). Blocked/unfinished attempts are kept (Kaplan-Meier restricted mean).

* Dedicated mode (chase only the target): in-game turns match the isolated
  model within ~5% on locomotive-rich decks; on decks with < ~17%
  locomotives games run slower, growing with length (classic +6% at 10,
  6 locos +15%, 20/color +17%). That is the in-game correction above.
  Opponent card hoarding is NOT the cause (fit_hold.py: no effect except
  on the no-locomotive deck).
* No locomotives: only 41% of dedicated 10-attempts ever succeed (47 turns
  restricted mean). Don't put 8+ colored routes on decks with ~no wilds.
* Embedded mode (target added to the normal ticket plan): 10s left
  unfinished 1% (36 locos), 4% (8/color), 10% (24 locos), 18% (classic),
  38% (20/color), 54% (6 locos), 98% (none). Failure risk tracks the
  locomotive share.
* Forcing a 10 worth 40 on the classic deck is about break-even against
  normal play (-3 dedicated, -8 embedded, noise ~+-4).

## Caveats

* ExampleBot uses route points as path *cost*, so raising a route's score
  makes it plan around it; its claim rates are not a fairness signal.
* One table per map is calibrated on colored routes; grey routes are ~1 turn
  cheaper (a grey table is printed for reference).
* London is excluded from real-map runs: the engine gives 45 trains on every
  map (per-map pieces are Phase 1), so London games never end.

## Files

mapgen.py (random fair-ish maps, lengths 1-10), collection_model.py
(isolated Monte Carlo), game_sweep.py (instrumented ExampleBot /
LocoAwareExampleBot games), iso_sweep.py, surrogate_data.py, analyze.py,
score_model.py, force_sweep.py, analyze_force.py, fit_hold.py.
