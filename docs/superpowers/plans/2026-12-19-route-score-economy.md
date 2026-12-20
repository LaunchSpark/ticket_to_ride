# Route Score Economy Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Map bundles can derive their route score table from their own train deck (`"score_table": "derived-v1"`), a map generator emits such bundles, and ExampleBot reads the per-map table and takes face-up locomotives when they pay.

**Architecture:** The research result is frozen into a pure, stdlib-only engine module, `engine/state/route_economy.py` (closed-form cost model + score formula). `Rules` resolves `"derived-v1"` into a concrete table at bundle load and records where it came from, so fingerprints and replays stay exact. The Monte Carlo simulator stays in `operations/research/route_scoring/` as calibration tooling; the engine never imports it.

**Tech Stack:** Python 3.12, pydantic v2, unittest (`uv run test`).

**Spec:** [`docs/research/route-scoring-economy.md`](../../research/route-scoring-economy.md) (model, constants, evidence). Builds on [`2026-12-19-modular-map-rules.md`](2026-12-19-modular-map-rules.md), which is merged into `main` (8c6fc70) with Task 12's `initialize_game(bundle=...)` in `applications/notebook_harness/game_runner.py`. Work on branch `feat/route-score-economy` from `main`.

## Changes since the plan was written (2026-12-20)

- **The refactor is done.** Nothing blocks Task 5.
- **Official bundle decks were placeholders when this plan was written** (since fixed for most maps by the map-data audit merged on 2026-12-20). `convert_maps.py` `_build_rules` stamps the classic 110-card deck on all 19 bundles. Their score tables (including the published 7:18, 8:21, 9:27, 10:40) stay explicit, and no task here compares them to derived tables.
- **Calibration range is documented** at `#calibration-range`. Real London (44 cards, 2-card hand, 17 buses) is outside it. Starting hand and pieces are not model inputs. `derive_score_table`'s docstring must say so and link the anchor. No code refuses decks outside the range.
- **Engine commit `2366e3d`** (discards recycle under the draw pile, never shuffled in) postdates the sweeps. Task 5 adds a check: classic forced length-10 dedicated cost against `isolated_route_cost`. A gap over 10% is reported in the README, and `derived-v1` stays unchanged. A new fit would be `derived-v2`.
- **A Phase 3 economy-modules plan (several decks, route modes) is being written in parallel** and may also edit `Rules`. `derived-v1` covers the `train` deck only. Task 2 keeps its change inside `Rules` to one field and one validator so a later rebase is easy.

## Global Constraints

- The engine (`services/native-runtime/src/ticket_to_ride/`) imports nothing from `operations/` or `integrations/`. `route_economy.py` uses the standard library only (no numpy).
- Constants are copied verbatim from the spec: `SCORE_A = 0.2737`, `SCORE_B = 0.251`, `GAME_K = 0.215`, `GAME_PL0 = 0.17`, `DEPLETION_RHO = 0.30`, the closed-form table (colored `r = (0.102, 3.314, 2.776, -2.385)`, `off = (-0.293, 0.390, 0.016, 2.139)`, `g = 0.020`; grey `r = (0.132, 3.217, 2.848, -2.830)`, `off = (-2.065, 3.800, 4.655, -4.889)`, `g = 0.045`), `LOW_LOCO_SHARE = 0.04`, `LOW_LOCO_MAX_LENGTH = 7`.
- `DERIVED_SCORE_VERSION = "derived-v1"`. `MAX_DERIVED_LENGTH = 10`. Changing any constant means a new version string. Never edit `v1` in place.
- Every public function and constant block in new or changed code carries a comment or docstring line `Docs: docs/research/route-scoring-economy.md#<anchor>`. Anchors: `cost-model`, `closed-form`, `in-game-correction`, `score-formula`, `face-up-locomotives`, `long-route-limits`, `calibration-range`.
- The 19 official bundles keep their explicit, published `score_table`. None switches to `derived-v1`.
- The golden parity tests (modular-map-rules Task 1) stay green. `profile_engine.py` regresses by no more than 5%.
- Tests are unittest. Run one file with `uv run python -m unittest discover -s quality/tests -p <file>.py`, and everything with `uv run test`.

## Review Focus

1. **A deck that can't pay any route:** no colors, or only locomotives (`{"L": 14}`), or all counts zero. Expect `ValueError` naming the deck, not `ZeroDivisionError`. (Task 1: `test_rejects_deck_without_colors`.)
2. **Missing color keys and zero counts mean the same deck.** `{"R": 12, …}` without `"Y"` must equal the same deck with `"Y": 0`. (Task 1: `test_absent_and_zero_colors_equivalent`.)
3. **A derived bundle with a route longer than 10.** Expect `MapBundleError` naming the route and length 11. (Task 2: `test_derived_rejects_length_beyond_table`.)
4. **Round trip and tampering.** Re-dumping a derived bundle and loading it again must work. Hand-editing one number while keeping `score_table_source: "derived-v1"` must be rejected. (Task 2: `test_derived_round_trip`, `test_derived_tampered_table_rejected`.)
5. **Generator on extreme decks.** With zero locomotives, no route is longer than 7. With 5 colors, no cost uses a letter outside the deck. (Task 3: `test_no_long_routes_without_locomotives`, `test_only_deck_colors_used`.)

---

## File Structure

| File | Responsibility |
|---|---|
| Create `services/native-runtime/src/ticket_to_ride/engine/state/route_economy.py` | Closed-form cost model, in-game correction, score formula, generator length cap |
| Modify `services/native-runtime/src/ticket_to_ride/engine/state/map_bundle.py` | `Rules` accepts `score_table: "derived-v1"`; adds `score_table_source` |
| Create `operations/tools/generate_map.py` | Random planar map → `MapBundle` dict (port of research `mapgen.py`) |
| Modify `integrations/external/bots/example_bot.py` | Per-map score table; face-up locomotive rule |
| Modify `operations/research/route_scoring/{game_sweep,force_sweep,README}.*` | Run on bundles; drop class-attribute patches |
| Tests | `quality/tests/test_route_economy.py`, `test_derived_score_table.py`, `test_generate_map.py`, `test_example_bot.py` (extend), `test_route_scoring_research.py` |

---

### Task 1: `route_economy` closed-form model

**Files:**
- Create: `services/native-runtime/src/ticket_to_ride/engine/state/route_economy.py`
- Test: `quality/tests/test_route_economy.py`

**Interfaces:**
- Produces (all take `counts: Mapping[str, int]`, the `DeckSpec.counts` shape; color letters plus `"L"`):
  - `useful_rate(counts, kind: Literal["colored", "grey"] = "colored") -> float`. Docs anchor `closed-form`.
  - `isolated_route_cost(counts, length: int, kind="colored") -> float`: `C_isolated`, claim turn included. Anchor `closed-form`.
  - `game_factor(counts, length: int) -> float`. Anchor `in-game-correction`.
  - `route_cost(counts, length: int, kind="colored") -> float` = `game_factor · isolated_route_cost`. Anchor `cost-model`.
  - `derive_score_table(counts, max_length: int = MAX_DERIVED_LENGTH) -> dict[int, int]`: colored costs, `max(1, round(A·L·C + B))`, then forced strictly increasing. Anchors `score-formula` and `calibration-range` (the docstring states the calibrated deck range and that starting hand and pieces are not inputs).
  - `max_route_length(counts) -> int`: `LOW_LOCO_MAX_LENGTH` if the locomotive share is below `LOW_LOCO_SHARE`, else `MAX_DERIVED_LENGTH`; never more than (smallest nonzero color count + locomotives). Anchor `long-route-limits`.
  - The constants listed in Global Constraints. Do not import from `map_bundle`: it imports this module (Task 2). Tests build the classic deck themselves.

The reference implementation is `operations/research/route_scoring/score_model.py` (`_isolated_cost`, `game_factor`, `score_table`). Port it. Use Python's `round` (banker's rounding) to match the research output exactly.

- [ ] **Step 1: Write the failing tests**

```python
CLASSIC = {c: 12 for c in "RBUGOPWY"} | {"L": 14}

def test_classic_table_reproduced(self):
    self.assertEqual(derive_score_table(CLASSIC),
                     {1: 1, 2: 2, 3: 4, 4: 7, 5: 10, 6: 15, 7: 20, 8: 26, 9: 33, 10: 41})

def test_reference_decks(self):
    no_loco = {c: 12 for c in "RBUGOPWY"} | {"L": 0}
    loco24 = {c: 12 for c in "RBUGOPWY"} | {"L": 24}
    five = {c: 12 for c in "RBUGO"} | {"L": 14}
    self.assertEqual(list(derive_score_table(no_loco).values())[5:], [25, 35, 47, 61, 78])
    self.assertEqual(list(derive_score_table(loco24).values())[5:], [13, 17, 22, 27, 33])
    self.assertEqual(list(derive_score_table(five).values())[5:], [11, 14, 18, 23, 28])

def test_rate_and_cost_values(self):
    self.assertAlmostEqual(useful_rate(CLASSIC), 0.7782, places=3)
    self.assertAlmostEqual(isolated_route_cost(CLASSIC, 10), 13.672, places=2)
    self.assertAlmostEqual(game_factor(CLASSIC, 10), 1.0919, places=3)
    self.assertAlmostEqual(route_cost(CLASSIC, 10), 14.928, places=2)

def test_no_correction_on_locomotive_rich_decks(self):
    self.assertEqual(game_factor({c: 12 for c in "RBUGOPWY"} | {"L": 24}, 10), 1.0)

def test_grey_never_costs_more_than_colored(self):   # all L in 1..10, CLASSIC
def test_more_locomotives_never_raise_scores(self):  # L=0,6,14,24,36: tables pointwise non-increasing
def test_table_strictly_increasing(self):            # for each reference deck
def test_absent_and_zero_colors_equivalent(self):    # five-color deck with/without P,W,Y: 0
def test_rejects_deck_without_colors(self):          # {"L": 14} and {} -> assertRaisesRegex(ValueError, "no colored cards")
def test_max_route_length(self):
    self.assertEqual(max_route_length(CLASSIC), 10)
    self.assertEqual(max_route_length({c: 12 for c in "RBUGOPWY"} | {"L": 0}), 7)
    self.assertEqual(max_route_length({c: 5 for c in "RBUGOPWY"} | {"L": 14}), 10)
    self.assertEqual(max_route_length({c: 4 for c in "RBUGOPWY"} | {"L": 4}), 8)  # share 4/36 passes; card ceiling 4 + 4
```

- [ ] **Step 2: Run, expect FAIL (`ModuleNotFoundError: route_economy`)**

Run: `uv run python -m unittest discover -s quality/tests -p test_route_economy.py`

- [ ] **Step 3: Implement the module** with the signatures above. The module docstring opens with `Docs: docs/research/route-scoring-economy.md`.

- [ ] **Step 4: Run, expect PASS**, then `uv run test` (full suite green).

- [ ] **Step 5: Commit** `feat(economy): closed-form route cost and derived score table`

---

### Task 2: `score_table: "derived-v1"` in bundles

**Files:**
- Modify: `services/native-runtime/src/ticket_to_ride/engine/state/map_bundle.py` (`Rules`)
- Test: `quality/tests/test_derived_score_table.py`

**Interfaces:**
- Consumes: `derive_score_table`, `DERIVED_SCORE_VERSION` (Task 1).
- Produces:
  - `Rules.score_table_source: Literal["explicit", "derived-v1"] = "explicit"`.
  - A `model_validator(mode="before")` on `Rules`:
    - `score_table == "derived-v1"`: compute it from `decks["train"].counts` (classic counts when absent) and set the source.
    - Dict table with source `"derived-v1"`: must equal the recomputed table, else `ValueError("score_table does not match derived-v1 for this deck")`.
    - Any other string: `ValueError` naming it.
  - `Rules.fingerprint()` is unchanged in code; it now covers the source because the field is part of the dump.
  - Comment on the validator: `Docs: docs/research/route-scoring-economy.md#score-formula`.

- [ ] **Step 1: Write the failing tests** (use the `raw_bundle(rules=...)` helper from `quality/tests/fixtures/bundles.py`)

```python
def test_derived_table_resolves(self):
    b = MapBundle.model_validate(raw_bundle(rules={"score_table": "derived-v1"}))
    self.assertEqual(b.rules.score_table[10], 41)
    self.assertEqual(b.rules.score_table_source, "derived-v1")

def test_derived_uses_bundle_deck(self):
    deck = {c: 12 for c in "RBUGO"} | {"L": 14}
    b = MapBundle.model_validate(raw_bundle(rules={"score_table": "derived-v1",
                                                   "decks": {"train": {"counts": deck}}}))
    self.assertEqual(b.rules.score_table[10], 28)

def test_explicit_tables_unchanged(self):            # classic bundle: source "explicit", table[8] == 21
def test_unknown_version_rejected(self):             # "derived-v9" -> ValidationError mentioning derived-v9
def test_derived_round_trip(self):                   # model_dump_json -> model_validate_json -> equal rules
def test_derived_tampered_table_rejected(self):      # dump, set score_table[10]=99, reload -> ValidationError "does not match derived-v1"
def test_fingerprint_records_source(self):           # same numbers, explicit vs derived -> different fingerprints
def test_derived_rejects_length_beyond_table(self):  # derived bundle with an 11-long route -> validate_bundle raises MapBundleError matching "length 11"
def test_all_official_maps_stay_explicit(self):      # every available_maps() bundle: score_table_source == "explicit"
```

- [ ] **Step 2: Run, expect FAIL**: `uv run python -m unittest discover -s quality/tests -p test_derived_score_table.py`
- [ ] **Step 3: Implement** the field and validator in `Rules`.
- [ ] **Step 4: Run, expect PASS**, then `uv run test`. Also run `uv run python operations/research/profile_engine.py` and confirm it is within 5% of the 0.186 s/game baseline.
- [ ] **Step 5: Commit** `feat(rules): score_table "derived-v1" resolved from the train deck`

---

### Task 3: Map generator tool

**Files:**
- Create: `operations/tools/generate_map.py` (port of `operations/research/route_scoring/mapgen.py`)
- Test: `quality/tests/test_generate_map.py` (load via `importlib.util.spec_from_file_location`, as `test_map_eval.py` does)

**Interfaces:**
- Consumes: `max_route_length` (Task 1). `MapBundle` and `validate_bundle` are used only in tests.
- Produces: `generate_bundle(seed: int, deck_counts: Mapping[str, int] | None = None, *, length_mix: Mapping[int, float] | None = None, n_regions: int = 7, per_region: tuple[int, int] = (5, 7), target_degree: float = 4.2, grey_share: float = 0.33, double_share: float = 0.25, n_tickets: int = 45, ticket_range: tuple[int, int] = (6, 22)) -> dict`
  - Returns a bundle dict: `schema_version` 1, `id` `f"gen_{seed}"`, `meta.source` `"generated"`, `rules.decks.train.counts` = the deck (classic counts when `None`), `rules.score_table` `"derived-v1"`.
  - Lengths use the research `DEFAULT_LENGTH_MIX`, truncated to `max_route_length(deck)` and renormalized.
  - Route colors come only from the deck's nonzero colors.
  - Route ids follow the `City1-City2-N` scheme.
- CLI: `python operations/tools/generate_map.py --seed 7 [--counts R=12,...,L=14] --out path.json`.
- Docs line on `generate_bundle`: `Docs: docs/research/route-scoring-economy.md#long-route-limits`.

- [ ] **Step 1: Write the failing tests**

```python
def test_bundle_validates(self):            # MapBundle.model_validate(generate_bundle(1)); validate_bundle(...) raises nothing
def test_deterministic(self):               # generate_bundle(3) == generate_bundle(3)
def test_long_routes_present(self):         # classic deck: every length 7..10 appears at least once
def test_no_long_routes_without_locomotives(self):
    b = generate_bundle(5, {c: 12 for c in "RBUGOPWY"} | {"L": 0})
    self.assertLessEqual(max(r["length"] for r in b["routes"]), 7)
def test_only_deck_colors_used(self):       # 5-color deck: every cost letter in {"R","B","U","G","O","X"}
def test_color_load_balanced(self):         # colored train-length per deck color: max - min <= 10
def test_ticket_values_in_range(self):      # all values within (6, 22); endpoints are node ids
```

- [ ] **Step 2: Run, expect FAIL**: `uv run python -m unittest discover -s quality/tests -p test_generate_map.py`
- [ ] **Step 3: Implement** by porting `mapgen.py` (planar greedy edges, rank-mapped lengths, balanced colors, tickets at moderate distance) and emitting the bundle dict.
- [ ] **Step 4: Run, expect PASS**, then `uv run test`.
- [ ] **Step 5: Commit** `feat(tools): generate_map emits bundles with derived score tables`

---

### Task 4: ExampleBot uses the map's table and face-up locomotives

**Files:**
- Modify: `integrations/external/bots/example_bot.py` (inside the `@app.class_definition` block; keep the file a valid marimo notebook)
- Test: `quality/tests/test_example_bot.py` (extend)

**Interfaces:**
- Consumes: `view.rules.score_table`, `view.draw_odds()`, `DrawFaceUp(index, card)`.
- Produces:
  - `ExampleBot._route_points(route)` returns `self._view.rules.score_table.get(route.length, route.length)`. Delete `_ROUTE_POINTS`.
  - `ExampleBot.TAKE_FACE_UP_LOCOMOTIVES: bool = True`. The research harness subclasses with `False` to reproduce the old baseline.
  - `_draw_action`, first pick only: if the default pick is `DrawBlind`, a face-up `"L"` is in the market, the plan's longest route still has a deficit, and `2 * q < 1` (`q` = `draw_odds()["L"]` plus the odds of every color with a positive deficit), return the face-up locomotive. Comment: `Docs: docs/research/route-scoring-economy.md#face-up-locomotives`. Reference: `LocoAwareExampleBot` in `operations/research/route_scoring/game_sweep.py`.

- [ ] **Step 1: Write the failing tests.** Drive `_draw_action` with a stub view (`SimpleNamespace(decision="turn", draw_odds=lambda: {...})`) and patch `_replan`/`_card_needs` on the instance.

```python
def test_takes_face_up_locomotive_when_chasing_one_color(self):
    # planned: one length-6 red route; needs {"R": 4}; odds R .10, L .12 (q = .22)
    # actions: DrawBlind(), DrawFaceUp(0, "L"), DrawFaceUp(1, "G")
    self.assertEqual(choice, DrawFaceUp(0, "L"))
def test_draws_blind_when_many_colors_needed(self):       # needs R,B,U,G,O each 1; odds .1 each, L .12 -> DrawBlind
def test_skips_locomotive_when_longest_route_covered(self):  # longest route deficit 0 -> DrawBlind
def test_never_on_second_pick(self):                     # decision "draw_second" -> no DrawFaceUp "L"
def test_flag_off_restores_old_behavior(self):           # TAKE_FACE_UP_LOCOMOTIVES = False -> DrawBlind
def test_route_points_follow_map_table(self):            # view.rules.score_table {10: 41}: _route_points(length-10 route) == 41
```

- [ ] **Step 2: Run, expect FAIL**: `uv run python -m unittest discover -s quality/tests -p test_example_bot.py`
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run, expect PASS.** Then `uv run test`, including `test_marimo_notebooks_check.py` and the golden parity tests.
- [ ] **Step 5: Commit** `feat(example_bot): per-map score table and face-up locomotive rule`

---

### Task 5: Research harness on bundles

**Files:**
- Modify: `operations/research/route_scoring/game_sweep.py`, `force_sweep.py`, `README.md`
- Delete: `operations/research/route_scoring/mapgen.py` (replaced by `operations/tools/generate_map.py`)
- Test: `quality/tests/test_route_scoring_research.py`

**Interfaces:**
- Consumes: `generate_bundle` (Task 3); `initialize_game(bots, bundle=..., seed=...)` (modular-map-rules Task 12); `ExampleBot.TAKE_FACE_UP_LOCOMOTIVES` (Task 4).
- Produces:
  - `play_one(task: dict) -> dict` and `play_forced(task: dict) -> dict`, with the same row schemas as today.
  - Bots: `"example"` (ExampleBot, now locomotive-aware) and `"no_face_up_loco"` (flag off).
  - Remove every class-attribute patch: `TrainCardDeck.COLOR_COUNTS`, `Game.SCORE_TABLE`, `ExampleBot._ROUTE_POINTS`.
  - Remove CSV writing and `ROUTE_SCORING_GEN_DIR`.
  - Remove `LocoAwareExampleBot`.

- [ ] **Step 1: Write the failing smoke tests** (load the modules with importlib)

```python
def test_play_one_on_generated_bundle(self):   # play_one({"deck": "col5", "map": "gen:1000", "seed": 1, "players": 3, "bot": "example"})
    # no "error" key; every claim row has kind in {"colored","grey"} and paid colors within the 5-color deck
def test_play_forced_records_attempt(self):    # play_forced({... "length": 8, "mode": "dedicated"}) -> outcome in {"claimed","blocked","unfinished"}
def test_no_class_patches(self):               # after both calls: TrainCardDeck.COLOR_COUNTS and Game.SCORE_TABLE equal their import-time values
```

- [ ] **Step 2: Run, expect FAIL**: `uv run python -m unittest discover -s quality/tests -p test_route_scoring_research.py`
- [ ] **Step 3: Port the harness.**
- [ ] **Step 4: Run, expect PASS.** Then run `uv run python operations/research/route_scoring/game_sweep.py --out /tmp/rs_check --decks classic,col5 --gen-maps 4 --games-per-cell 3`. Expect `errors=0`.
- [ ] **Step 5: Recalibration check.** Run `force_sweep.py` on the classic deck, length 10, mode `dedicated`, 3 players, 80 games. Compute the Kaplan-Meier restricted mean of `claim_turn` with `analyze_force.py` (1-indexed, so it already includes the claim turn). Dedicated attempts compare with `isolated_route_cost(classic, 10)` (13.672); `route_cost` (14.928) adds the in-game correction for normal play. Record both numbers and the gap in the README. Over 10%: say so there and leave `derived-v1` alone.
- [ ] **Step 6:** Update the README: remove the "pre-refactor engine" note and list the new commands.
- [ ] **Step 7: Commit** `refactor(research): route scoring sweeps run on bundles`
