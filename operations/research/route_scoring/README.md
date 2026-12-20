# Route scoring vs deck economy

> Write-up: [docs/research/route-scoring-economy.md](../../../docs/research/route-scoring-economy.md).
> Engine integration: [docs/superpowers/plans/2026-12-19-route-score-economy.md](../../../docs/superpowers/plans/2026-12-19-route-score-economy.md).
>
> **Engine version:** the sweep scripts (`game_sweep.py`, `force_sweep.py`) run on the
> `MapBundle` engine via `initialize_game(..., bundle=...)` and `operations/tools/generate_map.py`
> (no CSV maps, no class-attribute patches). Generated maps use their bundle's `derived-v1`
> score table; real maps (`--real-maps`) keep their own explicit score table with only the
> train deck counts replaced.
>
> **Comparability note:** sweeps before this port patched the published table
> (`{1:1, 2:2, 3:4, 4:7, 5:10, 6:15, 7:18, 8:21, 9:27, 10:40}`) onto every map, so old and new
> results are not directly comparable on long routes.
>
> `collection_model.py` and `score_model.py` are engine-independent. Raw sweep output
> (`results/`) is not committed; re-run the scripts to regenerate it.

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

## Commands

```bash
# Instrumented game sweep on generated bundles (bots: example, no_face_up_loco)
uv run python operations/research/route_scoring/game_sweep.py --out /tmp/rs_check --decks classic,col5 --gen-maps 4 --games-per-cell 3

# Include real maps (keep explicit score tables, replace deck counts only)
uv run python operations/research/route_scoring/game_sweep.py --out /tmp/rs_real --decks classic --real-maps classic --gen-maps 0 --games-per-cell 3

# Forced-route sweep
uv run python operations/research/route_scoring/force_sweep.py --out /tmp/rs_recal --decks classic --lengths 10 --modes dedicated --gen-maps 40 --games-per-cell 2 --players 3

# Score table from the closed-form model (or simulator)
uv run python operations/research/route_scoring/score_model.py --map path/to/bundle.json [--simulate]
```

## Recalibration check (post-bundle port)

80 games (`force_sweep.py --decks classic --lengths 10 --modes dedicated --gen-maps 40 --games-per-cell 2 --players 3`, output in `/tmp/rs_recal`): 80/80 claimed, `errors=0`, 4s.

* Dedicated attempts (the player chases only the target) are compared with
  the **isolated** cost, `isolated_route_cost(classic, 10)` = **13.672**: the
  in-game correction (`game_factor`, giving `route_cost` = 14.928) applies to
  normal and embedded play, not to dedicated attempts. See
  [`#in-game-correction`](../../../docs/research/route-scoring-economy.md#in-game-correction).
* Measured: Kaplan-Meier restricted mean (horizon 60) of `claim_turn` =
  **13.675**, a gap of **+0.02%**. `claim_turn` is 1-indexed, so it already
  includes the claim turn. No drift from the discard-recycling change
  (`2366e3d`).
* `card_turns` is a different quantity: the sum of held-card ages over the
  10 spent cards (mean 75.8). It is not a turn count for one route.
* `derived-v1` constants were left unchanged.

## Caveats

* ExampleBot uses route points as path *cost*, so raising a route's score
  makes it plan around it; its claim rates are not a fairness signal.
* One table per map is calibrated on colored routes; grey routes are ~1 turn
  cheaper (a grey table is printed for reference).
* London is still excluded from real-map runs. The harness now reads each
  bundle's piece count (`trains_used` uses `bundle.rules.pieces["train"]`),
  but the London bundle still gives 45 trains on 44 routes (the real game
  has 17 buses), so its games hit the turn cap.

## Files

`operations/tools/generate_map.py` (bundle generator, lengths 1-10, `derived-v1`; replaces the deleted `mapgen.py`),
`collection_model.py` (isolated Monte Carlo),
`game_sweep.py` (instrumented `example` / `no_face_up_loco` games on bundles),
`force_sweep.py` (forced-route attempts on bundles),
`iso_sweep.py`, `surrogate_data.py`, `analyze.py`, `analyze_force.py`,
`score_model.py`, `fit_hold.py`.
