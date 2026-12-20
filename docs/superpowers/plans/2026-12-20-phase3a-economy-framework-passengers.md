# Phase 3A: Economy Module Framework and Passengers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give rule modules the hooks economy mechanics need (setup, post-claim, score terms, visible module state), and prove them with the Germany passengers mechanic.

**Architecture:** Extend the Phase 2 `Module` base class with five no-op-by-default hooks, which the engine calls at coarse points only: game setup, after a committed claim, each score pass, and view construction. Passengers is the first module to use them. Its rule values come from the map data audit's sidecar, not from memory.

**Tech Stack:** Python 3.13 via uv, Pydantic v2 (frozen, `extra="forbid"`), unittest.

**Spec:** `docs/superpowers/specs/2026-12-19-modular-map-rules-design.md`, sections "Extensibility for economy modules", "Phase 3 economy: sub-projects" and "3A design: passengers".

**Later sub-projects** (3B tech cards, 3C dual mode + harbors, 3D Poland country cards, 3E stations / city ownership) get their own plans once 3A lands and their sidecar data is sourced. See the spec's sub-project table.

## Global Constraints

- Every command runs with `export PATH=/opt/homebrew/bin:$PATH UV_PYTHON=3.13` from the repo root.
- Test command: `uv run python -m unittest discover -s quality/tests`. The baseline at plan start is 475 OK, 3 skipped.
- Commit messages carry no `Co-Authored-By` trailer and no "Generated with" footer (`CLAUDE.md`).
- `quality/tests/fixtures/parity/classic.json` and `europe.json` must stay byte-identical. `uv run python -m unittest quality.tests.test_rules_parity` must pass after every task.
- Engine speed must stay within 5% of the speed measured at plan start, using `uv run python operations/research/profile_engine.py --games 20` (classic). Record the start value in Task 1.
- All randomness goes through `GameContext.rng`. Every bot decision goes through `Player.__choose`, so `(seed, action_log)` replays exactly.
- Module code runs only at coarse points: once per setup, per claim, per score pass, and per view. It never runs inside per-route claimability checks.
- Config models are Pydantic, `ConfigDict(frozen=True, extra="forbid")`, registered in `engine/modules/configs.py`, which imports only pydantic.
- Bot files under `integrations/external/bots/` may be marimo notebooks. Edit only the class code.
- Rule values for Germany come from `operations/data/maps/extras/germany.json`, written by the map data audit on branch `data/map-data-audit`. That branch must be on `main` before Task 4 starts.

## Review Focus

- A claim that a module cancels (a tunnel abort) must not trigger `after_claim`. Nothing is picked up and nothing is logged. Pinned in Task 1.
- A claimed route whose end cities have no passengers left asks no question and logs nothing. Pinned in Task 3.
- Majority points are recomputed on every score pass, not accumulated, so an opponent overtaking a player lowers that player's live score. Pinned in Task 3.
- A config whose `city_slots` need more passengers than the bag holds, or name a city that isn't on the map, fails at load with a message naming the city or the shortfall. Pinned in Task 2.
- Germany with passengers ablated (`bundle_without(..., {"passengers"})`) plays to the end with QualifierBot, and the bot does not read a missing `module_public["passengers"]`. Pinned in Task 4.

---

### Task 1: Module hooks for setup, after-claim, score terms and views

**Files:**
- Modify: `services/native-runtime/src/ticket_to_ride/engine/modules/__init__.py`
- Modify: `services/native-runtime/src/ticket_to_ride/engine/state/game_context.py`
- Modify: `services/native-runtime/src/ticket_to_ride/engine/player.py` (`__apply_claim`)
- Modify: `services/native-runtime/src/ticket_to_ride/engine/game.py` (`_score_game`)
- Modify: `services/native-runtime/src/ticket_to_ride/engine/state/views.py` (`PlayerView`, `GlobalPublicView`)
- Test: `quality/tests/test_module_hooks.py` (new)

**Interfaces:**
- Consumes: `Module`, `ClaimResolution`, `build_modules` (Phase 2); `MODULE_CONFIGS` in `modules/configs.py`.
- Produces:
  - New methods on `Module`, each a no-op by default:
    - `score_term_names: tuple[str, ...] = ()`
    - `setup(self, context: GameContext, player_ids: list[str]) -> None`
    - `after_claim(self, claim: ClaimResolution) -> None`
    - `score_terms(self, context: GameContext, player_id: str, final: bool) -> dict[str, int]`, default `{}`
    - `public_state(self, context: GameContext) -> dict[str, Any]`, default `{}`, must return a fresh copy
    - `private_state(self, context: GameContext, player_id: str) -> dict[str, Any]`, default `{}`
  - `MODULE_CLASSES: dict[str, str]` at module level in `modules/__init__.py`, mapping a name to `"module.path:ClassName"`, starting as `{"tunnels": "ticket_to_ride.engine.modules.tunnels:TunnelsModule"}`. `build_modules` imports lazily from it. Tests extend it with `unittest.mock.patch.dict`.
  - `PlayerView.module_public: dict[str, dict]`, holding `public_state` for each module, keyed by module name.
  - `PlayerView.module_private: dict[str, dict]`, holding `private_state` for each module.
  - `GlobalPublicView.module_public` property, with the same shape.
  - `GameContext.score_parts[pid]` gains a `0` entry for every name in each module's `score_term_names`.

- [ ] **Step 1: Record the starting speed.** Run `uv run python operations/research/profile_engine.py --games 20` and note the seconds per game in the report.
- [ ] **Step 2: Write the failing tests** in `quality/tests/test_module_hooks.py`. Define a test-only `CountingModule(Module)` with `name = "counting"` and `score_term_names = ("counting",)`, plus a config model `CountingConfig(points: int = 100)`:
  - `setup` stores `{"claims": {pid: 0}}` in `module_state["counting"]`.
  - `after_claim` adds 1 to the claiming player's count.
  - `score_terms` returns `{"counting": claims * points}`.
  - `public_state` returns a deep copy.

  Register it with `patch.dict(MODULE_CLASSES, {"counting": f"{__name__}:CountingModule"})` and `patch.dict(MODULE_CONFIGS, {"counting": CountingConfig})`. Build the bundle with `raw_bundle(rules={"modules": {"counting": {}}})`.

```python
def test_setup_runs_once_with_player_ids(self):
    context = GameContext(["p0", "p1"], bundle=self.bundle, seed=1)
    self.assertEqual(context.module_state["counting"], {"claims": {"p0": 0, "p1": 0}})
    self.assertEqual(context.score_parts["p0"]["counting"], 0)

def test_after_claim_and_score_terms_flow_into_scores(self):
    harness = initialize_game([RandomBot(), RandomBot()], bundle=self.bundle, seed=3)
    harness.play()
    ctx = harness.game.context
    for pid, claims in ctx.module_state["counting"]["claims"].items():
        self.assertEqual(claims, len(ctx.get_map().get_claimed_routes(pid)))
        self.assertEqual(ctx.score_parts[pid]["counting"], claims * 100)
        self.assertEqual(ctx.scores[pid], sum(ctx.score_parts[pid].values()))

def test_aborted_claim_skips_after_claim(self):
    # a second test module whose resolve_claim returns False, listed before "counting"
    ...  # assert every claim count stays 0 after a full game

def test_views_expose_copies_of_module_state(self):
    view = PlayerView("p0", context, players)
    view.module_public["counting"]["claims"]["p0"] = 99
    self.assertEqual(context.module_state["counting"]["claims"]["p0"], 0)
    self.assertEqual(GlobalPublicView(context, players).module_public.keys(), {"counting"})

def test_classic_has_no_module_views(self):
    self.assertEqual(PlayerView(...classic...).module_public, {})
```

- [ ] **Step 3: Run them.** Run `uv run python -m unittest quality.tests.test_module_hooks -v`. Expected: FAIL, because `MODULE_CLASSES` and the hooks don't exist yet.
- [ ] **Step 4: Implement the hooks and wire them in:**
  - `GameContext.__init__` calls each module's `setup(self, list(player_ids))` after the ticket deck is built and before `score_parts`, which then adds the module term names.
  - `Player.__apply_claim` calls `after_claim(claim)` on every module after `update_longest_path`, only when the claim was committed.
  - `Game._score_game` merges each module's `score_terms(context, pid, penalize_incomplete_tickets)` into `parts` before summing.
- [ ] **Step 5: Run the focused tests, parity and the full suite.** Expected: all PASS, and parity is unchanged.
- [ ] **Step 6: Re-run the profiler.** Expected: within 5% of Step 1.
- [ ] **Step 7: Commit:** `feat(modules): setup, after-claim, score-term and view hooks`.

---

### Task 2: Passengers config, validation and setup placement

**Files:**
- Modify: `services/native-runtime/src/ticket_to_ride/engine/modules/configs.py`
- Create: `services/native-runtime/src/ticket_to_ride/engine/modules/passengers.py`
- Modify: `services/native-runtime/src/ticket_to_ride/engine/modules/__init__.py` (add the `MODULE_CLASSES` entry)
- Modify: `services/native-runtime/src/ticket_to_ride/engine/state/map_bundle.py` (`validate_bundle`)
- Test: `quality/tests/test_passengers.py` (new)

**Interfaces:**
- Consumes: Task 1 hooks and `MODULE_CLASSES`.
- Produces:
  - `PassengersConfig` with these fields:
    - `colors: dict[str, int]`, each count ≥ 1, non-empty
    - `city_slots: dict[str, int]`, each value ≥ 1, non-empty
    - `rank_points: tuple[int, ...]`, non-empty
    - `tie_rule: Literal["dense", "skip"] = "dense"`
  - `MODULE_CONFIGS["passengers"] = PassengersConfig`, and `"passengers"` added to `BOT_SUPPORT_REQUIRED`.
  - `PassengersModule(Module)` with `name = "passengers"` and `score_term_names = ("passengers",)`. Its `setup` writes `module_state["passengers"] = {"cities": {city: Counter}, "held": {pid: Counter()}}`. Its `public_state` returns plain dicts: `{"cities": {city: {color: n}}, "held": {pid: {color: n}}}`.
  - `validate_bundle` reports each of these problems:
    - `"passengers: unknown city {city!r}"`
    - `"passengers: city_slots need {need} passengers but colors hold {have}"`

- [ ] **Step 1: Write the failing tests.**

```python
CONFIG = {"colors": {"R": 3, "B": 3}, "city_slots": {"A": 2, "B": 1, "C": 2}, "rank_points": [20, 10]}

def test_unknown_city_rejected(self):
    with self.assertRaisesRegex(ValueError, "passengers: unknown city 'Z'"):
        validate_bundle(MapBundle.model_validate(raw_bundle(rules={"modules": {"passengers": {**CONFIG, "city_slots": {"Z": 1}}}})))

def test_oversubscribed_bag_rejected(self):
    ...  # city_slots totalling 7 > 6 → "need 7 passengers but colors hold 6"

def test_empty_rank_points_rejected(self): ...  # ValidationError

def test_setup_fills_slots_deterministically(self):
    a = GameContext(["p0", "p1"], bundle=bundle, seed=5).module_state["passengers"]
    b = GameContext(["p0", "p1"], bundle=bundle, seed=5).module_state["passengers"]
    self.assertEqual(a, b)
    self.assertEqual({c: sum(v.values()) for c, v in a["cities"].items()}, {"A": 2, "B": 1, "C": 2})
    self.assertEqual(a["held"], {"p0": Counter(), "p1": Counter()})
```

- [ ] **Step 2: Run them.** Run `uv run python -m unittest quality.tests.test_passengers -v`. Expected: FAIL.
- [ ] **Step 3: Implement.** The bag is `sorted(Counter(colors).elements())`, shuffled with `context.rng`. Cities are filled in `sorted(city_slots)` order, and leftover passengers are discarded.
- [ ] **Step 4: Run the focused tests, parity and the full suite.** Expected: all PASS.
- [ ] **Step 5: Commit:** `feat(modules): passengers config, validation and setup`.

---

### Task 3: Passenger pickup decision, majority scoring and replay

**Files:**
- Modify: `services/native-runtime/src/ticket_to_ride/engine/actions.py` (`TakePassenger`)
- Modify: `services/native-runtime/src/ticket_to_ride/engine/modules/passengers.py`
- Modify: `services/native-runtime/src/ticket_to_ride/engine/replay.py` (action serialization list)
- Modify: `services/native-runtime/src/ticket_to_ride/engine/state/views.py` (docstring: the `"passenger_pickup"` decision)
- Test: `quality/tests/test_passengers.py`

**Interfaces:**
- Consumes: `ClaimResolution.choose(legal, decision, **info)` (Phase 2); `PassengersModule` from Task 2.
- Produces:
  - `TakePassenger(Action)`, a frozen dataclass with `city: str` and `color: str`.
  - `PassengersModule.after_claim`: for `route.city1`, then `route.city2`:
    - If the city has no passengers, skip it.
    - If it has one color, take it without asking.
    - Otherwise call `claim.choose([TakePassenger(city, c) for c in sorted(colors)], "passenger_pickup", city=city, available={c: n})`.
    - Then move one passenger of the chosen color from the city to `held[pid]`.
  - `passenger_points(held: Mapping[str, Mapping[str, int]], rank_points: Sequence[int], tie_rule: str) -> dict[str, int]`, a module-level pure function. `score_terms` uses it, and QualifierBot uses it in Task 4.

- [ ] **Step 1: Write the failing tests.**

```python
def test_dense_ties(self):
    held = {"p0": {"R": 3}, "p1": {"R": 3}, "p2": {"R": 1}, "p3": {}}
    self.assertEqual(passenger_points(held, (20, 10), "dense"), {"p0": 20, "p1": 20, "p2": 10, "p3": 0})

def test_skip_ties(self):
    held = {"p0": {"R": 3}, "p1": {"R": 3}, "p2": {"R": 1}, "p3": {}}
    self.assertEqual(passenger_points(held, (20, 10), "skip"), {"p0": 20, "p1": 20, "p2": 0, "p3": 0})

def test_points_sum_over_colors(self):
    held = {"p0": {"R": 2, "B": 1}, "p1": {"B": 2}}
    self.assertEqual(passenger_points(held, (20, 10), "dense"), {"p0": 30, "p1": 20})

def test_single_color_taken_without_decision(self):
    ...  # stub choose that fails the test if called; city A holds only R; held[p0]["R"] == 1 afterwards

def test_multiple_colors_ask_with_sorted_legal_actions(self):
    ...  # choose receives [TakePassenger("A","B"), TakePassenger("A","R")], "passenger_pickup", city="A", available={"B":1,"R":1}

def test_empty_end_city_asks_nothing(self): ...

def test_live_score_drops_when_overtaken(self):
    ...  # after p1 passes p0 in R, score_terms(ctx, "p0", False)["passengers"] falls from 20 to 10

def test_take_passenger_round_trips(self):
    self.assertEqual(action_from_dict(action_to_dict(TakePassenger("A", "R"))), TakePassenger("A", "R"))

def test_passenger_game_replays_exactly(self):
    harness = initialize_game([PickFirstBot(), PickFirstBot()], bundle=passenger_bundle, seed=7)
    harness.play()
    replayed = replay_game(record_of(harness.game), bundle=passenger_bundle)
    self.assertEqual(replayed.context.scores, harness.game.context.scores)
    self.assertEqual(replayed.context.module_state["passengers"], harness.game.context.module_state["passengers"])
```

`PickFirstBot` is a test stub: it wraps RandomBot and answers `"passenger_pickup"` with `legal[0]`, following Phase 2 ruling R2.

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** `TakePassenger`, `after_claim`, `passenger_points` and `score_terms`. Register `TakePassenger` in `replay.py`'s action list.
- [ ] **Step 4: Run the focused tests, parity and the full suite.** Expected: all PASS.
- [ ] **Step 5: Commit:** `feat(modules): passenger pickup decision and majority scoring`.

---

### Task 4: QualifierBot passenger support, Germany enablement, ablation gate

**Files:**
- Modify: `integrations/external/bots/qualifier_bot.py`
- Modify: `operations/data/maps/germany.json` (`rules.modules.passengers`)
- Test: `quality/tests/test_passengers.py`

**Interfaces:**
- Consumes:
  - `passenger_points` and `TakePassenger` (Task 3)
  - `PlayerView.module_public` (Task 1)
  - `operations/data/maps/extras/germany.json`, from the audit
  - `map_eval.bundle_without` and `--disable-module` (Phase 2)
- Produces:
  - QualifierBot: `SUPPORTED_MODULES` gains `"passengers"`.
  - On `view.decision == "passenger_pickup"`, it returns the `TakePassenger` whose color maximizes its own `passenger_points` after taking minus before. Ties go to the alphabetically first color.
  - Elsewhere it reads `view.module_public.get("passengers")` and never indexes it directly.

- [ ] **Step 1: Check the data.** Open `operations/data/maps/extras/germany.json`. It needs sourced values for colors and counts, slots per city, rank points and the tie rule. If any of these is missing, or isn't backed by a cited rulebook source, stop and report NEEDS_CONTEXT, naming the missing fields.
- [ ] **Step 2: Write the failing tests.**

```python
def test_qualifier_picks_color_with_largest_gain(self):
    # rank_points (20, 10), dense. held: me {"R": 1}, opponent {"R": 2, "B": 1}; legal R and B.
    # R: 1→2 ties for first, 10→20 (+10). B: 0→1 ties for first, 0→20 (+20). Expect TakePassenger(city, "B").
    ...

def test_qualifier_finishes_germany_with_passengers(self):
    harness = initialize_game([QualifierBot(), QualifierBot()], map_name="germany", seed=11, enforce_capabilities=True)
    harness.play()
    held = harness.game.context.module_state["passengers"]["held"]
    self.assertTrue(any(sum(c.values()) for c in held.values()))

def test_qualifier_plays_germany_with_passengers_ablated(self):
    bundle = map_eval.bundle_without(load_bundle("germany"), {"passengers"})
    harness = initialize_game([QualifierBot(), QualifierBot()], bundle=bundle, seed=11, enforce_capabilities=True)
    harness.play()
    self.assertNotIn("passengers", harness.game.context.module_state)
```

- [ ] **Step 3: Run them.** Expected: FAIL.
- [ ] **Step 4: Implement** the bot change. Copy the sourced values into `germany.json` under `rules.modules.passengers`, using node ids exactly as they appear in the map.
- [ ] **Step 5: Run the focused tests, parity and the full suite.** Expected: all PASS. `classic.json` and `europe.json` in the parity fixtures are unchanged.
- [ ] **Step 6: Commit:** `feat(maps): passengers on germany; QualifierBot passenger support`. The body cites the rulebook source of the values.

**Phase 3A gate:**
1. Run `uv run python operations/research/map_eval.py --maps germany --games 40`.
2. Run `uv run python operations/research/map_eval.py --maps germany --games 40 --disable-module passengers`.
3. Expected: two `map_profiles.jsonl` rows, tagged `modules: ["passengers"]` and `modules: []`.
4. Report the differences in `game_length_mean`, `score_mean`, `seat0_win_rate` and `ticket_completion_rate`, plus the mean passenger score term per player, to the user before writing the 3B plan.
