# Modular Map Rules (Phases 0–2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the CSV map format with validated JSON map bundles that carry per-map rules. Make the engine play by those rules (scoring, pieces, deck, ticket counts, parallel lanes, country endpoints). Then add tunnels as the first opt-in module, including the mid-claim decision pattern and bot capability gating.

**Architecture:** A Pydantic `MapBundle` (`engine/state/map_bundle.py`) is loaded once and attached to `GameContext` as `bundle`/`rules`. The engine compiles rules into plain values at load (`MapGraph.lane_limit`, deck specs). Module code runs only at claim time and scoring, never inside per-route claimability checks. Modules are registered by name: config models live in `engine/modules/configs.py`, implementations in `engine/modules/<name>.py`. A golden-parity test keeps classic and europe behavior byte-identical until Phase 2 changes europe on purpose.

**Tech Stack:** Python 3.12, Pydantic v2 (already installed via FastAPI; made explicit here), unittest (`uv run python -m unittest`), existing bots (QualifierBot, FableBestBot, RandomBot).

**Spec:** `docs/superpowers/specs/2026-12-19-modular-map-rules-design.md`

## Global Constraints

- Every `rules` field defaults to today's classic values:
  - `score_table` `{1:1, 2:2, 3:4, 4:7, 5:10, 6:15, 7:18, 8:21}`
  - `pieces` `{"train": 45}`
  - `endgame.trigger_pieces_remaining` `2`
  - `endgame.bonuses` `[{"type": "longest_path", "points": 10}]`
  - `decks.train.counts` `W B U G Y O R P = 12`, `L = 14`
  - `decks.train.market_size` `5`
  - `decks.train.mulligan_at_locomotives` `3`
  - `tickets` `{"deal": 3, "initial_keep": 2, "draw_keep": 1}`
  - `open_lanes` `{2: 1, 3: 1}`
  - `modules` `{}`
- The route `cost` string is the only source of truth for a route's cost. `Route.color` and `Route.locomotives` are derived from it.
- Converted maps keep the legacy route IDs: `f"{city1.replace(' ','_')}-{city2.replace(' ','_')}-{n}"`, where `n` counts per `(sorted city pair, length)` in file order, as the CSV loader does today.
- A module present in `rules.modules` means it is enabled. There are no `"enabled": false` entries.
- All randomness goes through `GameContext.rng`. Every bot decision goes through `Player.__choose`, so it lands in `action_log`.
- Hot paths (`_route_claimable_by`, `contract_map`, claim enumeration) may only read precomputed ints and dicts. No module hooks are called there.
- Performance budget: at most 5% regression in s/game on `uv run python operations/research/profile_engine.py --games 20` against the Task 1 baseline, on the same machine.
- `MapGraph.map_name` stays whatever the caller passed (a map id or a file path), so replays reload the same source. `bundle.id` is separate.
- Bots keep working through `trains_remaining`, `Game.SCORE_TABLE` (kept as the classic constant) and `view.player_count`. New data is added alongside the old, not as a replacement.

## Review Focus

1. **A tunnel reveal when the draw and discard piles are both empty.** The reveal should show fewer cards (possibly zero) without raising. The surcharge is computed from what was revealed. (Task 11: `test_reveal_with_exhausted_piles_reveals_fewer`.)
2. **A tunnel claim where the hand covers only the base cost and the surcharge is above 0.** Only `AbortTunnel` is legal. No cards are spent, the route stays unclaimed, and the revealed cards are discarded. (Task 11: `test_abort_when_surcharge_unaffordable`.)
3. **A country ticket where every leaf of that country is cut off by opponents.** The ticket is marked impossible, and `closest_pair` returns `None`. Neither raises `KeyError`. (Task 9: `test_country_ticket_impossible_when_all_leaves_blocked`.)
4. **A hand-written bundle with string keys (`"1": 1`), an unknown module key, or a length missing from `score_table`.** String keys coerce to ints. The other two fail with a `MapBundleError` that names the problem. (Task 2: `test_string_keys_coerce`, `test_unknown_module_rejected`, `test_missing_score_length_rejected`.)
5. **Replaying a record made under different rules** (europe before tunnels, or an ablation variant). This should fail loudly, not diverge silently. (Task 12: `test_replay_rejects_fingerprint_mismatch`.)

---

## File Structure

| Path | Responsibility |
|---|---|
| `services/native-runtime/src/ticket_to_ride/engine/state/map_bundle.py` (new) | Pydantic models, defaults, semantic validator, `load_bundle`, `available_maps`, `resolve_map_path` |
| `services/native-runtime/src/ticket_to_ride/engine/modules/__init__.py` (new) | `Module` base, `ClaimResolution`, `build_modules(rules)` |
| `services/native-runtime/src/ticket_to_ride/engine/modules/configs.py` (new) | `MODULE_CONFIGS`, `BOT_SUPPORT_REQUIRED`; no engine imports, so `map_bundle` can import it |
| `services/native-runtime/src/ticket_to_ride/engine/modules/tunnels.py` (new, Phase 2) | `TunnelsModule`, `tunnel_surcharge`, `legal_tunnel_actions` |
| `services/native-runtime/src/ticket_to_ride/engine/capabilities.py` (new, Phase 2) | `missing_capabilities`, `UnsupportedCapabilityError` |
| `engine/state/map.py`, `decks.py`, `game_context.py`, `views.py`, `engine/game.py`, `player.py`, `actions.py`, `replay.py`, `legacy_adapter.py` | Read the bundle and rules |
| `operations/tools/convert_maps.py` (new) | One-shot CSV → JSON converter (kept after the CSVs are deleted) |
| `operations/data/maps/<id>.json` (new ×19) | Map bundles |
| `quality/tests/fixtures/bundles.py` (new) | `write_bundle(...)` test helper |
| `quality/tests/fixtures/parity/{classic,europe}.json` (new) | Golden parity records |

---

# Phase 0 — Format, converter, parity

### Task 1: Golden parity baseline

Captures today's behavior before anything changes. Every later task must keep this test green, except where Task 13 deliberately re-baselines europe.

**Files:**
- Create: `quality/tests/test_rules_parity.py`
- Create: `quality/tests/fixtures/parity/classic.json`, `quality/tests/fixtures/parity/europe.json` (generated)

**Interfaces:**
- Produces: `run_batch(map_name: str, batch: str) -> list[dict]`, where each dict is `{"seed", "scores", "turns", "actions": [[player_id, action_dict], ...]}`. Also `BATCHES = {"mixed4": [FableBestBot, QualifierBot, RandomBot, RandomBot], "qualifier2": [QualifierBot, QualifierBot]}` and `SEEDS = [20261219 + i for i in range(6)]`. Running `python -m quality.tests.test_rules_parity --regenerate [--map NAME]` rewrites the fixtures.

- [ ] **Step 1: Write the test module.** `run_batch` calls `random.seed(seed)` before each game (RandomBot uses the global `random`). It builds the game with `initialize_game(bots, map_name=map_name, seed=seed)` and calls `.play()`. Actions are serialized with `engine.replay.action_to_dict`. The test:

```python
class RulesParityTests(unittest.TestCase):
    def test_classic_matches_golden(self):
        self._check("classic")

    def test_europe_matches_golden(self):
        self._check("europe")

    def _check(self, map_name):
        golden = json.loads((FIXTURES / f"{map_name}.json").read_text())
        for batch in BATCHES:
            self.assertEqual(run_batch(map_name, batch), golden[batch], f"{map_name}/{batch}")
```

- [ ] **Step 2: Generate the fixtures.** Run `uv run python -m quality.tests.test_rules_parity --regenerate`. Expected: two JSON files written, each with keys `mixed4` and `qualifier2` holding 6 games each.
- [ ] **Step 3: Run the test.** Run `uv run python -m unittest quality.tests.test_rules_parity -v`. Expected: 2 tests PASS.
- [ ] **Step 4: Record the performance baseline.** Run `uv run python operations/research/profile_engine.py --games 20` and note the `s/game` figure for the commit message.
- [ ] **Step 5: Commit** with message `test: golden parity baseline for classic and europe (baseline X.XXXs/game)`.

### Task 2: MapBundle models, validator, loader

**Files:**
- Create: `services/native-runtime/src/ticket_to_ride/engine/state/map_bundle.py`
- Create: `services/native-runtime/src/ticket_to_ride/engine/modules/__init__.py` (empty for now), `.../engine/modules/configs.py`
- Modify: `pyproject.toml` (add `"pydantic>=2.7,<3"` to `dependencies`)
- Create: `quality/tests/fixtures/bundles.py` with `raw_bundle(**overrides) -> dict`, which returns a valid 3-city triangle bundle dict (A–B 2 `2R`, B–C 1 `1X`, A–C 3 `3X`, ticket A–C 4). Top-level keys in `overrides` replace the defaults; `rules=` is passed through as-is. Task 4 adds `write_bundle` to the same file.
- Test: `quality/tests/test_map_bundle.py`

**Interfaces:**
- Produces, in `map_bundle.py` (all models are `frozen=True`, `extra="forbid"`):
  - `DeckSpec(counts: dict[str,int], market_size: int, mulligan_at_locomotives: int)`
  - `EndgameBonus(type: Literal["longest_path","globetrotter"], points: int)`
  - `EndgameRules(trigger_pieces_remaining: int, bonuses: tuple[EndgameBonus, ...])`
  - `TicketRules(deal: int, initial_keep: int, draw_keep: int)`
  - `Rules(score_table: dict[int,int], pieces: dict[str,int], endgame: EndgameRules, decks: dict[str, DeckSpec], tickets: TicketRules, open_lanes: dict[int,int], modules: dict[str, BaseModel])`. Every field defaults per Global Constraints.
    - `Rules.lane_limit(player_count: int) -> int | None` returns `None` for "all lanes".
    - `Rules.fingerprint() -> str` returns the first 12 hex characters of the sha256 of `model_dump_json()`, with keys sorted.
  - `MapMeta(name: str, players: PlayerRange = PlayerRange(min=2, max=5), source: Literal["official","generated"] = "official", verified: bool = False, notes: str = "")`
  - `NodeSpec(id: str, kind: Literal["city","country"] = "city", country: str | None = None, xy: tuple[float,float] | None = None)`
  - `CountryRef(country: str)`
  - `RouteSpec(id: str, city1: str, city2: str, length: int, cost: str, tunnel: bool = False, group: str | None = None, mode: Literal["train"] = "train")`
  - `TicketSpec(id: str, city1: str | CountryRef, city2: str | CountryRef, value: int)`
  - `MapBundle(schema_version: Literal[1], id: str, meta: MapMeta, rules: Rules = Rules(), nodes: tuple[NodeSpec,...], routes: tuple[RouteSpec,...], tickets: tuple[TicketSpec,...])`
    - `MapBundle.endpoint_groups() -> dict[str, frozenset[str]]` maps each country name to its leaf node ids.
    - `MapBundle.required_capabilities() -> frozenset[str]` is filled in by Task 12. For now it returns `frozenset()`.
  - `CLASSIC_OPEN_LANES = {2: 1, 3: 1}`, `CLASSIC_SCORE_TABLE`, `CLASSIC_DECK_COUNTS`
  - `class MapBundleError(ValueError)`
  - `validate_bundle(bundle: MapBundle) -> None` raises `MapBundleError` listing every problem found, one per line.
  - `load_bundle(map_name: str | Path | None) -> MapBundle` parses, then validates. It is cached on `(resolved path, mtime_ns)`.
  - `resolve_map_path(map_name) -> Path`: `None` → classic; an existing `.json` path → that path; otherwise `MAPS_DIR / f"{name}.json"`. An unknown name raises `ValueError` listing `available_maps()`.
  - `available_maps() -> list[str]` returns the sorted stems of `MAPS_DIR/*.json`.
  - `MAPS_DIR`, `DEFAULT_MAP_NAME = "classic"`
- Produces, in `modules/configs.py`: `MODULE_CONFIGS: dict[str, type[BaseModel]] = {}` and `BOT_SUPPORT_REQUIRED: frozenset[str] = frozenset()`.
  - `Rules.modules` uses a `mode="before"` validator: each key is validated with `MODULE_CONFIGS[key].model_validate(value)`, and an unknown key raises.

`validate_bundle` checks:
- every `cost` passes `costs.parse_cost(cost, length)`;
- every route length is a key of `score_table`;
- route IDs are unique, and ticket IDs are unique;
- every route endpoint is a node ID;
- the graph is connected;
- every ticket string endpoint is a node ID, and every `CountryRef` names a country with at least one leaf;
- every `kind: country` node has a non-null `country` and exactly one distinct neighbor city;
- no country name equals a node ID;
- each `open_lanes` value is at least 1.

- [ ] **Step 1: Write failing tests** in `quality/tests/test_map_bundle.py`. Build bundles with `raw_bundle` from `quality.tests.fixtures.bundles`.

```python
def test_defaults_are_classic(self):
    rules = MapBundle.model_validate(raw_bundle()).rules
    self.assertEqual(rules.score_table[8], 21)
    self.assertEqual(rules.pieces, {"train": 45})
    self.assertEqual(rules.decks["train"].counts["L"], 14)
    self.assertEqual(rules.lane_limit(2), 1)
    self.assertIsNone(rules.lane_limit(4))

def test_string_keys_coerce(self):
    bundle = MapBundle.model_validate(raw_bundle(rules={"score_table": {"1": 1, "2": 2, "3": 4}, "open_lanes": {"4": 2}}))
    self.assertEqual(bundle.rules.score_table[3], 4)
    self.assertEqual(bundle.rules.lane_limit(4), 2)

def test_unknown_module_rejected(self):
    with self.assertRaises(ValidationError):
        MapBundle.model_validate(raw_bundle(rules={"modules": {"teleporters": {}}}))

def test_missing_score_length_rejected(self):
    bundle = MapBundle.model_validate(raw_bundle(rules={"score_table": {"1": 1}}))
    with self.assertRaisesRegex(MapBundleError, "length 2 .*score_table"):
        validate_bundle(bundle)

def test_bad_cost_rejected(self):  # A-B cost "3R" on a length-2 route
    with self.assertRaisesRegex(MapBundleError, "A-B-1"): validate_bundle(bundle)

def test_disconnected_rejected(self):  # add an isolated D-E route
    with self.assertRaisesRegex(MapBundleError, "not connected"): validate_bundle(bundle)

def test_country_node_with_two_neighbors_rejected(self):  # leaf "X (A)" with routes to A and B
    with self.assertRaisesRegex(MapBundleError, "X \\(A\\).*neighbor"): validate_bundle(bundle)

def test_ticket_to_unknown_city_rejected(self):  # ticket A -> Z
    with self.assertRaisesRegex(MapBundleError, "t001.*Z"): validate_bundle(bundle)
def test_country_ticket_resolves_to_leaves(self):
    # nodes "X (A)", "X (C)" kind=country country="X"; a ticket A -> {"country": "X"}
    self.assertEqual(bundle.endpoint_groups(), {"X": frozenset({"X (A)", "X (C)"})})

def test_fingerprint_changes_with_rules(self):
    self.assertNotEqual(Rules().fingerprint(), Rules(pieces={"train": 40}).fingerprint())
    self.assertEqual(Rules().fingerprint(), Rules().fingerprint())
def test_load_bundle_reads_path_and_reloads_on_change(self): ...  # write tmp file, load, rewrite, load again
```

- [ ] **Step 2: Run them.** Run `uv run python -m unittest quality.tests.test_map_bundle -v`. Expected: FAIL, because the import of `map_bundle` fails.
- [ ] **Step 3: Implement** `map_bundle.py`, `modules/configs.py`, an empty `modules/__init__.py`, and the `pyproject.toml` dependency line.
- [ ] **Step 4: Run the tests again.** Expected: all PASS. Then run `uv run python -m unittest quality.tests.test_rules_parity`. Expected: PASS (nothing in the engine uses the new module yet).
- [ ] **Step 5: Commit** with message `feat(maps): MapBundle schema, validator and loader`.

### Task 3: CSV → JSON converter and the 19 bundles

**Files:**
- Create: `operations/tools/convert_maps.py`
- Create: `operations/data/maps/*.json` (19, generated)
- Test: `quality/tests/test_map_conversion.py` (temporary; deleted in Task 5)
- Commit the 17 currently untracked map/ticket CSVs in this task. **They are not in git yet, and Task 5 deletes them.** Committing them keeps the converter's source in history.

**Interfaces:**
- Consumes: `MapBundle`, `validate_bundle`, `costs.parse_cost`, `costs.cost_to_str`
- Produces:
  - `legacy_route_ids(rows: list[dict]) -> list[str]`
  - `convert_map(map_id: str) -> dict`, which returns raw bundle JSON and raises `ValueError` on inconsistent data
  - `main()`, which handles `--map NAME`, defaults to all `maps/*.csv`, and writes `json.dumps(bundle, indent=2, ensure_ascii=False) + "\n"`

Converter rules:
- `cost = cost_to_str(parse_cost(row["Cost"].strip() or f"{length}{color}", length))`.
- `tunnel` comes from the `Tunnel` column (`1/true/yes`).
- Raise if `int(row["Locomotives"] or 0)` differs from the number of `L` cards in the cost.
- Tickets come from `operations/data/tickets/<id>.csv`. Classic uses `operations/data/Destination_tickets.csv`. Ticket IDs are `t001`, `t002`, … in file order.
- `COUNTRY_NODES` (input table; the single place to change after data verification):
  - `switzerland: {"Deutschland", "Italia", "Österreich", "France"}`
  - `germany: {"Österreich"}`
  - `italy: {"Austria"}`
  - `united_kingdom: {"France"}`
  - `poland`: the 7 names shown in the CSV (`"Białoruś (Belarus)"`, …)
  - A comment says that everything except switzerland needs confirming.
  - Each route endpoint in the set is renamed to `f"{country} ({other_city})"` and gets a `kind: "country", country: <name>` node. Ticket endpoints that name a country become `{"country": name}`. A route with countries at both ends raises.
- `SCORE_TABLE_EXTRAS`: lengths missing from the classic table are `nordic_countries: 9`, `rails_and_sails_great_lakes: 9`, `united_kingdom: 10`. **Fill these from each map's rulebook. If a value can't be found, stop and ask the user. Don't guess.**
- `meta`: `name = map_id.replace("_", " ").title()`, `source = "official"`, `verified = map_id in {"classic", "europe"}`. `rules` is the full classic defaults plus `SCORE_TABLE_EXTRAS`, written out explicitly. No `modules`.
- Before writing, the converter validates with `MapBundle.model_validate` and `validate_bundle`.

- [ ] **Step 1: Write failing tests.**

```python
class ConversionTests(unittest.TestCase):
    def test_every_csv_map_converts_and_validates(self):
        for map_id in CSV_MAPS:
            with self.subTest(map_id):
                validate_bundle(MapBundle.model_validate(convert_map(map_id)))

    def test_route_ids_and_costs_match_csv_loader(self):
        for map_id in CSV_MAPS:
            with self.subTest(map_id):
                legacy = MapGraph(player_count=2, map_name=str(MAPS / f"{map_id}.csv")).routes
                converted = convert_map(map_id)["routes"]
                self.assertEqual([r["id"] for r in converted], [r.route_id for r in legacy])
                self.assertEqual([r["cost"] for r in converted], [cost_to_str(r.cost) for r in legacy])
                self.assertEqual([r["tunnel"] for r in converted], [r.is_tunnel for r in legacy])

    def test_ticket_counts_preserved(self): ...  # classic count == rows in Destination_tickets.csv

    def test_switzerland_countries_are_split_into_leaves(self):
        bundle = MapBundle.model_validate(convert_map("switzerland"))
        ids = {n.id for n in bundle.nodes}
        self.assertNotIn("Deutschland", ids)
        self.assertIn("Deutschland (Basel)", ids)
        self.assertTrue(any(isinstance(t.city2, CountryRef) or isinstance(t.city1, CountryRef) for t in bundle.tickets))

    def test_written_files_match_converter(self):
        for map_id in CSV_MAPS:
            self.assertEqual(json.loads((MAPS / f"{map_id}.json").read_text()), convert_map(map_id))
```

- [ ] **Step 2: Run them.** Run `uv run python -m unittest quality.tests.test_map_conversion -v`. Expected: FAIL (the module is missing).
- [ ] **Step 3: Implement** `convert_maps.py`, then run `uv run python operations/tools/convert_maps.py`. Expected: 19 files written and no exceptions.
- [ ] **Step 4: Run the tests again.** Expected: all PASS.
- [ ] **Step 5: Commit** the converter, the 19 JSON files, all map/ticket CSVs, and the test, with message `feat(maps): convert all maps to JSON bundles`.

### Task 4: Engine and every caller read bundles

**Files:**
- Modify:
  - `engine/state/map.py` (constructor, loading, re-exports)
  - `engine/state/decks.py` (`TicketDeck` sources, `load_tickets`; remove `resolve_tickets_path`, `TICKETS_CSV_PATH`, `TICKETS_DIR`, `_load_tickets_from_csv`)
  - `engine/state/game_context.py`
  - `integrations/external/ml/xgb_features.py:276` (`_load_topology`)
  - `integrations/external/bots/bayesian_utility_bot.py:24,588`
  - `operations/research/map_eval.py:32,145`, plus a new `--no-append` flag
- Create: `quality/tests/fixtures/bundles.py`
- Modify tests that build temp CSV maps or use ticket paths: `test_mixed_map_bots.py`, `test_route_costs.py`, `test_europe_map.py:11,52,96-102`, `test_ticket_deck.py:7,20`

**Interfaces:**
- Consumes: `load_bundle`, `resolve_map_path`, `available_maps`, `DEFAULT_MAP_NAME` (Task 2)
- Produces:
  - `MapGraph(player_count: int = 4, map_name: str | None = None, bundle: MapBundle | None = None)` with attributes `bundle`, `rules`, `map_name` (as passed, defaulting to `"classic"`).
  - `map.py` keeps re-exporting `available_maps`, `resolve_map_path` and `DEFAULT_MAP_NAME`, since `game_runner` imports them from there.
  - `Route(..., group: str | None = None)` is stored only. The grouping change comes in Task 8.
  - `Route.locomotives` is derived as the sum of `L` component counts.
  - `load_tickets(source: str | Path | MapBundle) -> list[DestinationTicket]`. A `CountryRef` endpoint becomes the country name string.
  - `TicketDeck(source: str | Path | MapBundle | Iterable[DestinationTicket] | None = "classic", rng=None)`. A str, Path or bundle goes through `load_tickets`. `None` gives an empty deck.
  - `GameContext(player_ids, map_name=None, seed=None, bundle=None)` with `self.bundle`, `self.rules`, and the map graph and ticket deck built from the bundle. RNG consumption order is unchanged: train deck first, then ticket deck.
  - `write_bundle(routes, tickets=(), rules=None, countries=None, map_id="test_map") -> Path` in `quality/tests/fixtures/bundles.py`:
    - `routes` items are `(city1, city2, length, cost)` or `(city1, city2, length, cost, {"tunnel": bool, "group": str})`.
    - `tickets` items are `(city1, city2, value)`; an endpoint may be `{"country": X}`.
    - `countries` maps a leaf node ID to its country.
    - Nodes are derived from routes. Route IDs use the legacy scheme. The file is written into a fresh `tempfile.mkdtemp()`.

- [ ] **Step 1: Write failing tests.** Add them to `test_map_bundle.py`:

```python
def test_mapgraph_loads_bundle_by_name(self):
    graph = MapGraph(player_count=2, map_name="europe")
    self.assertEqual(len(graph.routes), 101)
    self.assertEqual(graph.rules.score_table[8], 21)

def test_mapgraph_loads_bundle_path_and_keeps_map_name(self):
    path = write_bundle([("A", "B", 2, "2R"), ("B", "C", 1, "1X")], tickets=[("A", "C", 4)])
    graph = MapGraph(map_name=str(path))
    self.assertEqual(graph.map_name, str(path))
    self.assertEqual([r.route_id for r in graph.routes], ["A-B-1", "B-C-1"])

def test_available_maps_lists_json(self):
    self.assertIn("switzerland", available_maps())

def test_ticket_deck_from_map_name(self):
    self.assertEqual(len(load_tickets("europe")), 46)
```

Then rewrite `test_mixed_map_bots.py` and `test_route_costs.py` to use `write_bundle` in place of their CSV writers, keeping their assertions. Update `test_europe_map.py` and `test_ticket_deck.py` to use `load_tickets`.
- [ ] **Step 2: Run them.** Run `uv run python -m unittest quality.tests.test_map_bundle -v`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement the engine changes.** The `MapGraph` loader builds `Route(spec.city1, spec.city2, spec.length, None, spec.id, is_tunnel=spec.tunnel, cost=parse_cost(spec.cost, spec.length), group=spec.group)`. Delete `_load_routes_from_csv`. Update `xgb_features._load_topology` to build `RouteInfo` from `load_bundle(name).routes`. Update the bayesian bot and map_eval to use `load_tickets(map_name)`. `map_eval --no-append` skips `append_profile`.
- [ ] **Step 4: Run the full suite.** Run `uv run python -m unittest discover -s quality/tests`. Expected: all PASS, including `test_rules_parity` (classic and europe unchanged).
- [ ] **Step 5: Commit** with message `feat(maps): engine loads JSON map bundles`.

### Task 5: Delete the CSVs

**Files:**
- Delete: `operations/data/maps/*.csv`, `operations/data/tickets/` (the whole directory), `operations/data/Destination_tickets.csv`, `quality/tests/test_map_conversion.py`
- Modify: docstrings that mention `maps/<map>.csv`: `operations/research/decision_export.py:10,71`, `README.md` and `docs/repository-layout.md` if they mention it
- Keep: `operations/tools/convert_maps.py`. Add a module docstring line saying its CSV inputs live in git history at the Task 3 commit.

- [ ] **Step 1: Delete the files and update the docstrings.**
- [ ] **Step 2: Check for leftover references.** Run `grep -rn "Destination_tickets\|resolve_tickets_path\|TICKETS_CSV_PATH\|maps/.*\.csv\|tickets/.*\.csv" --include="*.py" --include="*.md" services integrations applications operations quality README.md docs/repository-layout.md`. Expected: matches only in `operations/tools/convert_maps.py` and in `docs/superpowers/`.
- [ ] **Step 3: Run the full suite.** Run `uv run python -m unittest discover -s quality/tests`. Expected: all PASS.
- [ ] **Step 4: Commit** with message `chore(maps): remove CSV map data; JSON bundles are the source of truth`.

**Phase 0 gate:** all 19 bundles validate (Task 3's tests). The parity test passes. Run `uv run python operations/research/map_eval.py --maps classic,europe --games 40 --no-append` and compare with the last stored classic/europe rows in `operations/research/results/map_profiles.jsonl`. Expected: identical `gameplay` values.

---

# Phase 1 — Constants and topology

### Task 6: Scoring, pieces, end-game trigger, score parts

**Files:**
- Modify: `engine/game.py` (`_score_game`, `_is_game_over`, `__init__`), `engine/player.py:26` and `:178`, `engine/state/game_context.py`, `engine/state/views.py` (`PlayerView.rules`), `integrations/external/bots/qualifier_bot.py:86-87`
- Test: `quality/tests/test_map_rules.py`

**Interfaces:**
- Consumes: `GameContext.rules` (Task 4)
- Produces:
  - `Player.pieces_remaining: dict[str, int]`, default `{"train": 45}`.
  - `Player.trains_remaining` becomes a property with getter and setter backed by `pieces_remaining["train"]`.
  - `Game.__init__` sets `p.pieces_remaining = dict(context.rules.pieces)` after `attach`. Tests that skip `Game` keep the default.
  - `GameContext.score_parts: dict[str, dict[str, int]]` per player. Keys are `"routes"`, `"tickets"`, plus one key per enabled bonus type. `context.scores[pid] == sum(parts.values())`.
  - `Game.SCORE_TABLE` stays as the classic constant (bots import it). Scoring reads `context.rules.score_table`.
  - Bonus winners:
    - `longest_path`: `{map.longest_path_holder}` if it is non-empty.
    - `globetrotter`: every player tied for the most completed tickets, provided that number is at least 1.
  - `PlayerView.rules: Rules`.
  - QualifierBot `_route_points` uses `self._view.rules.score_table.get(length, length)`.

- [ ] **Step 1: Write failing tests.** Build games with `write_bundle` and drive claims directly through `context.get_map().claim_route` plus `game._score_game(...)`.

```python
def test_custom_score_table_is_used(self):  # score_table {"1": 5, "2": 9}; claim a length-2 route
    self.assertEqual(game.context.score_parts["p0"]["routes"], 9)

def test_pieces_come_from_rules(self):  # pieces {"train": 12}
    self.assertEqual(game.players[0].trains_remaining, 12)

def test_endgame_trigger_from_rules(self):  # trigger_pieces_remaining 5; set trains_remaining = 5
    self.assertTrue(game._is_game_over())

def test_globetrotter_bonus(self):  # bonuses [{"type": "globetrotter", "points": 15}]; p0 completes 2 tickets, p1 completes 1
    self.assertEqual(game.context.score_parts["p0"]["globetrotter"], 15)
    self.assertNotIn("longest_path", game.context.score_parts["p0"])
    self.assertEqual(game.context.score_parts["p1"]["globetrotter"], 0)

def test_scores_equal_sum_of_parts(self):
    for pid, parts in game.context.score_parts.items():
        self.assertEqual(game.context.scores[pid], sum(parts.values()))
```

- [ ] **Step 2: Run them.** Run `uv run python -m unittest quality.tests.test_map_rules -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the changes listed under Interfaces.
- [ ] **Step 4: Run the tests again, plus the parity and full suites.** Expected: all PASS.
- [ ] **Step 5: Commit** with message `feat(rules): per-map scoring, pieces, end-game trigger and bonuses`.

### Task 7: Deck spec and ticket deal/keep counts

**Files:**
- Modify: `engine/state/decks.py` (`TrainCardDeck`), `engine/state/game_context.py`, `engine/state/views.py:181-195` (`unknown_pool`), `engine/player.py:57,76,122-133`, `engine/actions.py:77` (the `>= 3` check)
- Test: `quality/tests/test_map_rules.py`

**Interfaces:**
- Produces:
  - `TrainCardDeck(rng=None, spec: DeckSpec | None = None)`, with instance attributes `counts`, `market_size` and `mulligan_at_locomotives`.
  - `TrainCardDeck.COLOR_COUNTS` stays as the classic alias.
  - The literal `5`s at `decks.py:79,117` become `market_size`. `_too_many_locomotives` uses `mulligan_at_locomotives`. `_mulligan_can_help` requires at least `market_size - mulligan_at_locomotives + 1` non-locomotives in circulation.
  - `GameContext.decks: dict[str, TrainCardDeck]`, built in `rules.decks` order. `get_train_deck()` returns `decks["train"]`.
  - `unknown_pool` starts from `context.get_train_deck().counts`. The view stores it at construction.
  - Setup deals `rules.tickets.deal` with `min_keep=rules.tickets.initial_keep`. Later draws deal `rules.tickets.deal` with `min_keep=rules.tickets.draw_keep`. `DrawTickets` is legal when the ticket deck holds at least `rules.tickets.deal`.

- [ ] **Step 1: Write failing tests.**

```python
def test_deck_counts_and_market_from_spec(self):
    deck = TrainCardDeck(rng=random.Random(1), spec=DeckSpec(counts={"R": 6, "L": 2}, market_size=3, mulligan_at_locomotives=2))
    self.assertEqual(len(deck.get_face_up()), 3)
    self.assertEqual(len(deck) + 3, 8)

def test_unknown_pool_uses_map_deck(self): ...  # bundle with counts {"R": 20, "B": 20, "L": 4}; sum(view.unknown_pool().values()) == 44 - visible

def test_ticket_deal_and_keep_from_rules(self):  # tickets {"deal": 4, "initial_keep": 3, "draw_keep": 2}
    # capture the keep_tickets legal list via a bot that records it
    self.assertEqual(min(len(a.indices) for a in recorded_setup_legal), 3)
    self.assertEqual(len(recorded_offer), 4)
```

- [ ] **Step 2: Run them.** Run `uv run python -m unittest quality.tests.test_map_rules -v`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests again, plus the parity and full suites** (including `test_engine_determinism`). Expected: all PASS.
- [ ] **Step 5: Commit** with message `feat(rules): per-map train deck and ticket deal counts`.

### Task 8: Parallel groups and open lanes

**Files:**
- Modify:
  - `engine/state/map.py:75,118-137` (key and rule), `:225-262` (`contract_map`), `:365-375`, `:415`
  - `engine/actions.py` (`claimable_routes`, `enumerate_claim_actions`, `affordable_route_options`, `legal_claim_actions`)
  - `engine/player.py:204`, `engine/state/views.py:125,211`
  - `applications/notebook_harness/stored_match.py:91`, `applications/notebook_harness/game_runner.py:109`, `services/native-runtime/src/ticket_to_ride/backend/service.py:274`
  - `integrations/external/bots/bayesian_utility_bot.py:254`, `integrations/external/bots/qualifier_bot.py:142`, `integrations/external/bots/fable_best_bot.py:216`
  - `integrations/external/ml/xgb_features.py:158-210`
- Test: `quality/tests/test_parallel_lanes.py`

**Interfaces:**
- Produces:
  - `Route.sibling_group_key() -> Hashable`: `group` if it is set, otherwise `tuple(sorted((city1, city2)))`. Length is no longer part of the key.
  - `_route_claimable_by(route, siblings, claim_of, player_id, player_count, open_lanes: Mapping[int,int] = CLASSIC_OPEN_LANES) -> bool`. The rule: the route is unclaimed, the player owns no sibling, and, when `limit = open_lanes.get(player_count)` is not `None`, fewer than `limit` siblings are claimed.
  - The same `open_lanes=` keyword (default `CLASSIC_OPEN_LANES`) is added to `contract_map`, `claimable_routes`, `enumerate_claim_actions` and `affordable_route_options`. Every caller that has a `MapGraph` or view passes `rules.open_lanes`.
  - `MapGraph.lane_limit: int | None` and `PlayerView.lane_limit: int | None`.
  - QualifierBot and FableBestBot replace `view.player_count <= 3` with `view.lane_limit is not None and view.lane_limit < len(siblings)`.
  - xgb: `RouteInfo.group: str | None`. `sibling_key` follows the same rule. `MapTopology(routes, open_lanes)` and `route_claimable_by` use the new rule.

- [ ] **Step 1: Write failing tests.**

```python
TRIPLE = [("A", "B", 2, "2R"), ("A", "B", 2, "2U"), ("A", "B", 2, "2G"), ("B", "C", 1, "1X")]

def test_four_players_all_three_lanes_open(self):  # default open_lanes
    graph = MapGraph(player_count=4, map_name=str(write_bundle(TRIPLE)))
    a, b, c = graph.routes[:3]
    graph.claim_route(a, "p0"); graph.claim_route(b, "p1")
    self.assertTrue(graph.is_route_claimable(c, "p2"))
    self.assertFalse(graph.is_route_claimable(c, "p0"))

def test_open_lanes_limit_applies(self):  # rules {"open_lanes": {"4": 2}}
    ...claim a by p0, b by p1 -> c not claimable by p2

def test_three_players_single_lane(self):  # default {2: 1, 3: 1}
    ...claim a by p0 -> b not claimable by p1

def test_mixed_length_parallel_routes_are_siblings(self):  # ("A","B",2,"2R"), ("A","B",3,"3U"), 2 players
    ...claim the length-2 route -> the length-3 route is not claimable

def test_group_override_separates_same_pair(self):  # two A-B routes with groups "north" and "south", 2 players
    ...claiming one leaves the other claimable

def test_xgb_topology_agrees_with_engine(self):
    # For TRIPLE with player_count 4 and the claims above,
    # MapTopology.route_claimable_by == MapGraph.is_route_claimable for every route and player.
```

- [ ] **Step 2: Run them.** Run `uv run python -m unittest quality.tests.test_parallel_lanes -v`. Expected: FAIL.
- [ ] **Step 3: Implement** and update every listed call site.
- [ ] **Step 4: Run the tests again, plus the parity suite** (classic and europe have no mixed-length or 3+ lane groups, so goldens must be unchanged) **and the full suite.** Expected: all PASS.
- [ ] **Step 5: Commit** with message `feat(rules): explicit parallel groups and per-player-count open lanes`.

### Task 9: Country ticket endpoints

**Files:**
- Modify:
  - `engine/state/map.py`: `CulledMap`, `contract_map`, `MapGraph.are_connected`, plus new `MapGraph.endpoint_groups` and `resolve_endpoint`
  - `engine/state/views.py:125` (pass the groups to the fallback `contract_map`)
  - `applications/notebook_harness/stored_match.py:91`, `applications/notebook_harness/game_runner.py:109`, `backend/service.py:274` (pass the groups)
  - `operations/research/map_eval.py` (`_ticket_bridges`), `operations/research/bot_lab.py:132-140` (`connects`)
  - `integrations/external/bots/qualifier_bot.py:190,293,303,500,533`
- Test: `quality/tests/test_country_tickets.py`

**Interfaces:**
- Consumes: `MapBundle.endpoint_groups()` (Task 2)
- Produces:
  - `MapGraph.endpoint_groups: dict[str, frozenset[str]]` and `MapGraph.resolve_endpoint(name: str) -> frozenset[str]`, which returns `{name}` for a city.
  - `contract_map(..., endpoint_groups: Mapping[str, frozenset[str]] = {})`, with the result stored as `CulledMap.groups`.
  - `CulledMap.connected(a, b)` is true if any member of `a` shares a merged node with any member of `b`.
  - `CulledMap.cheapest_connection(a, b)` is a multi-source, multi-target Dijkstra over merged nodes. It returns 0 when the two sets intersect.
  - `CulledMap.closest_pair(a: str, b: str) -> tuple[str, str] | None` returns the concrete member names with the lowest `cheapest_connection`, breaking ties by sorted name. It returns `None` when there is no connection.
  - `MapGraph.are_connected` resolves groups the same way.
  - Ticket objects are unchanged: `ticket.city2` may be a country name, and all view queries accept it.
  - QualifierBot gets `_terminals(ticket) -> tuple[str, str] | None`, which wraps `self._culled().closest_pair(ticket.city1, ticket.city2)`. Every place that passes ticket cities into `_steiner_tree` or `city_to_node` uses it first, and skips the ticket when it returns `None`.
  - map_eval and bot_lab ticket-connection helpers treat a ticket as connected when any pair from `map_graph.resolve_endpoint(city1)` × `resolve_endpoint(city2)` is connected.

- [ ] **Step 1: Write failing tests.** The fixture map has cities A, B, C and leaves `X (A)` and `X (C)` (country X). Routes: A–B 2, B–C 2, A–`X (A)` 1, C–`X (C)` 1. Ticket: A → {"country": "X"}, worth 7.

```python
def test_country_ticket_completes_via_any_leaf(self):
    # p0 claims A-"X (A)" -> ticket completed
    self.assertTrue(ticket.is_completed)

def test_cheapest_connection_to_country_uses_nearest_leaf(self):
    self.assertEqual(culled.cheapest_connection("B", "X"), 3)

def test_cannot_transit_through_country(self):
    # bundle with A-"X (A)" 1, "X (C)"-C 1, A-C 5; ticket A-C
    self.assertEqual(culled.cheapest_connection("A", "C"), 5)

def test_country_ticket_impossible_when_all_leaves_blocked(self):
    # 2 players: p1 claims both leaf routes -> p0's ticket is impossible
    self.assertTrue(ticket.is_impossible)
    self.assertIsNone(view.culled_map().closest_pair("A", "X"))

def test_closest_pair_returns_concrete_names(self):
    self.assertEqual(culled.closest_pair("B", "X"), ("B", "X (A)"))

def test_qualifier_bot_finishes_switzerland(self):
    harness = initialize_game([QualifierBot(), QualifierBot()], map_name="switzerland", seed=7)
    harness.play()  # completes without an exception
    self.assertEqual(len(harness.game.context.scores), 2)
```

- [ ] **Step 2: Run them.** Run `uv run python -m unittest quality.tests.test_country_tickets -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests again, plus the parity and full suites.** Expected: all PASS.
- [ ] **Step 5: Commit** with message `feat(rules): country ticket endpoints over un-collapsed border leaves`.

**Phase 1 gate:**
1. Run `uv run python operations/research/map_eval.py --maps $(ls operations/data/maps | sed 's/.json//' | paste -sd, -) --games 2 --no-append`. Expected: every map completes without an exception.
2. Run `uv run python operations/research/profile_engine.py --games 20`. Expected: s/game within 5% of the Task 1 baseline. If it is slower than that, profile and fix before Phase 2.

---

# Phase 2 — Tunnels and capability gating

### Task 10: Module framework, tunnel config and tunnel actions

**Files:**
- Modify: `engine/modules/configs.py`, `engine/modules/__init__.py`, `engine/actions.py`, `engine/replay.py:15-24`, `engine/legacy_adapter.py:34-39`
- Create: `engine/modules/tunnels.py` (the pure helpers only; `TunnelsModule.resolve_claim` comes in Task 11)
- Test: `quality/tests/test_tunnels.py`

**Interfaces:**
- Produces:
  - In `configs.py`: `TunnelsConfig(reveal: int = 3, ge=1)`, `MODULE_CONFIGS = {"tunnels": TunnelsConfig}`, `BOT_SUPPORT_REQUIRED = frozenset({"tunnels"})`.
  - In `actions.py`: `@dataclass(frozen=True) class PayTunnel(Action): extra: tuple[tuple[str, int], ...]`, where the pairs are sorted and every count is greater than 0. Also `@dataclass(frozen=True) class AbortTunnel(Action)`.
  - In `tunnels.py`:
    - `tunnel_surcharge(spend: Counter[str], reveal: list[str]) -> Counter[str]`. Each revealed `L` adds `L`. Each revealed card whose color is in `{c for c, n in spend.items() if n > 0 and c != "L"}` adds that color. Nothing else counts.
    - `legal_tunnel_actions(available: Counter[str], surcharge: Counter[str]) -> list[Action]`. One `PayTunnel` per distinct affordable payment: each color requirement is paid in that color or with `L`, and each `L` requirement only with `L`. Payments are sorted by `(locomotives used, extra)`, and `AbortTunnel()` always comes last.
  - In `modules/__init__.py`:
    - `class Module` with class variables `name: str` and `requires_bot_support: bool`, `__init__(self, config)`, and a default `resolve_claim(self, claim: "ClaimResolution") -> bool` that returns `True`.
    - `@dataclass class ClaimResolution(player_id: str, route: Route, action: ClaimRoute, spend: Counter[str], hand: Counter[str], deck: TrainCardDeck, choose: Callable[..., Action])`, where `choose(legal, decision: str, **decision_info) -> Action`.
    - `build_modules(rules: Rules) -> list[Module]`, which lazily imports implementations in `rules.modules` key order.
  - `replay._ACTION_TYPES` includes `PayTunnel` and `AbortTunnel`. `action_from_dict` converts `extra` lists back into tuples of tuples.
  - `LegacyBotAdapter.act`: when `view.decision == "tunnel_surcharge"` it returns `legal_actions[0]`.
  - The spec also mentions the bot API and `game_logger`. Neither serializes engine `Action` objects today (`grep -rn KeepTickets integrations/external/clients services/native-runtime/src/ticket_to_ride/logging` is empty), so they need no change. Re-run that grep; if it now matches, register the new actions there too.

- [ ] **Step 1: Write failing tests.**

```python
def test_surcharge_counts_used_colors_and_locomotives(self):
    self.assertEqual(tunnel_surcharge(Counter(R=2), ["R", "L", "B"]), Counter(R=1, L=1))

def test_all_locomotive_payment_only_counts_locomotives(self):
    self.assertEqual(tunnel_surcharge(Counter(L=2), ["R", "L", "R"]), Counter(L=1))

def test_legal_payments_sorted_cheapest_first_abort_last(self):
    legal = legal_tunnel_actions(Counter(R=1, L=2), Counter(R=1, L=1))
    self.assertEqual(legal, [PayTunnel((("L", 1), ("R", 1))), PayTunnel((("L", 2),)), AbortTunnel()])

def test_only_abort_when_unaffordable(self):
    self.assertEqual(legal_tunnel_actions(Counter(), Counter(R=1)), [AbortTunnel()])

def test_tunnel_actions_round_trip_through_replay_dicts(self):
    action = PayTunnel((("L", 1), ("R", 1)))
    self.assertEqual(action_from_dict(action_to_dict(action)), action)

def test_tunnels_module_config_validates(self):
    bundle = MapBundle.model_validate(raw_bundle(rules={"modules": {"tunnels": {"reveal": 2}}}))
    self.assertEqual(bundle.rules.modules["tunnels"].reveal, 2)
```

- [ ] **Step 2: Run them.** Run `uv run python -m unittest quality.tests.test_tunnels -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests again, plus the full suite.** Expected: all PASS.
- [ ] **Step 5: Commit** with message `feat(modules): module framework, tunnel config and tunnel actions`.

### Task 11: Tunnel claim flow in the engine

**Files:**
- Modify:
  - `engine/modules/tunnels.py` (`TunnelsModule`)
  - `engine/state/decks.py` (`TrainCardDeck.reveal`)
  - `engine/state/game_context.py` (`self.modules = build_modules(self.rules)`)
  - `engine/player.py` (`__apply_claim`, and `__choose` accepting `**decision_info`)
  - `engine/state/views.py` (`PlayerView(decision_info=...)`, `expected_tunnel_surcharge`)
- Test: `quality/tests/test_tunnels.py`

**Interfaces:**
- Consumes: `ClaimResolution`, `Module`, `tunnel_surcharge`, `legal_tunnel_actions` (Task 10)
- Produces:
  - `TrainCardDeck.reveal(n: int) -> list[str]` draws up to `n` cards using `draw_face_down` semantics and stops without raising when both piles are empty.
  - `TunnelsModule.resolve_claim(claim) -> bool`:
    - Non-tunnel route: return `True`.
    - Otherwise reveal `config.reveal` cards and compute the surcharge. If it is empty, return `True`.
    - Otherwise call `claim.choose(legal_tunnel_actions(claim.hand - claim.spend, surcharge), "tunnel_surcharge", route_id=..., reveal=list(reveal), surcharge=dict(surcharge))`.
    - On `AbortTunnel`, return `False`. On `PayTunnel`, add `extra` into `claim.spend` and return `True`.
    - The revealed cards are always discarded (in a `finally` block).
  - `Player.__apply_claim` builds a `ClaimResolution` with `spend=+claim_spend(action, route)` and `hand=Counter(self.__train_hand)`, then runs `self._game.modules` in order. If any module returns `False`, the claim stops with nothing spent and nothing claimed. Otherwise it spends `claim.spend`, claims the route and updates longest path, as today.
  - `PlayerView.decision_info: dict` (empty by default).
  - `GameContext.module_state: dict[str, dict] = {}`. It is unused by tunnels, but it is the spec's reserved home for per-module state. Public/private visibility is added with the first stateful module.
  - `PlayerView.expected_tunnel_surcharge(colors: Collection[str]) -> float` returns `reveal * sum(draw_odds().get(c, 0) for c in set(colors) | {"L"})`, or `0.0` when the tunnels module is off.

- [ ] **Step 1: Write failing tests.**
  - Helper `_tunnel_game(hand, reveal, script)`:
    - Uses a `write_bundle` map with one tunnel route A–B (`2R`, `{"tunnel": True}`), a filler route B–C, and `rules={"modules": {"tunnels": {}}}`.
    - Uses `GameContext(["p0", "p1"], map_name=str(path), seed=1)` and `Player("p0", ScriptedBot(script), "p0", "red")`, then `attach`.
    - Sets the hand via `player._Player__train_hand.update(hand)`.
    - Appends `list(reversed(reveal))` to `deck._deck` so the reveal pops in the given order.
    - Calls `player.take_turn()`.

```python
def test_no_surcharge_claims_without_decision(self):
    p, ctx = _tunnel_game({"R": 2}, ["B", "G", "W"], [ClaimRoute("A-B-1", "R", 0)])
    self.assertEqual(ctx.get_map().route_by_id("A-B-1").claimed_by, "p0")
    self.assertEqual(len(ctx.action_log), 1)

def test_pay_surcharge(self):
    p, ctx = _tunnel_game({"R": 3}, ["R", "G", "W"], [ClaimRoute("A-B-1", "R", 0), PayTunnel((("R", 1),))])
    self.assertEqual(p.get_hand()["R"], 0)
    self.assertEqual(ctx.get_map().route_by_id("A-B-1").claimed_by, "p0")

def test_abort_when_surcharge_unaffordable(self):
    p, ctx = _tunnel_game({"R": 2}, ["R", "R", "W"], [ClaimRoute("A-B-1", "R", 0), AbortTunnel()])
    self.assertEqual(p.get_hand()["R"], 2)
    self.assertIsNone(ctx.get_map().route_by_id("A-B-1").claimed_by)
    self.assertEqual(sorted(ctx.get_train_deck().get_discard_pile()[-3:]), ["R", "R", "W"])

def test_decision_view_carries_reveal(self): ...  # a recording bot sees view.decision == "tunnel_surcharge" and decision_info["reveal"] == ["R", "G", "W"]

def test_reveal_with_exhausted_piles_reveals_fewer(self):
    deck = TrainCardDeck(rng=random.Random(1)); deck._deck[:] = ["R"]; deck._discard_pile.clear()
    self.assertEqual(deck.reveal(3), ["R"])

def test_tunnel_game_replays_exactly(self):
    path = write_bundle(<6-city map with 3 tunnel routes>, tickets=[...], rules={"modules": {"tunnels": {}}})
    for seed in range(5):
        game = initialize_game([QualifierBot(), RandomBot()], map_name=str(path), seed=seed).game
        game.play()
        self.assertEqual(replay_game(record_of(game)).context.scores, game.context.scores)

def test_tunnels_off_means_tunnel_routes_claim_normally(self): ...  # same map without the module: no reveal, no decision
```

- [ ] **Step 2: Run them.** Run `uv run python -m unittest quality.tests.test_tunnels -v`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests again, plus the parity suite** (classic and europe have no `tunnels` module yet, so goldens are unchanged) **and the full suite.** Expected: all PASS.
- [ ] **Step 5: Commit** with message `feat(modules): tunnel claim flow with surcharge decision`.

### Task 12: Capability gating and rules-tagged records

**Files:**
- Create: `services/native-runtime/src/ticket_to_ride/engine/capabilities.py`
- Modify:
  - `engine/state/map_bundle.py` (`required_capabilities`)
  - `integrations/external/contracts/base_bot.py` (`SUPPORTED_MODULES`)
  - `integrations/external/bots/qualifier_bot.py` (`SUPPORTED_MODULES = frozenset({"country_tickets"})`)
  - `applications/notebook_harness/game_runner.py` (`initialize_game`)
  - `engine/replay.py` (`GameRecord.rules_fingerprint`, `replay_game`, `replay_to_turn`)
  - `operations/research/map_eval.py`, `operations/research/bot_lab.py` (`--allow-unsupported`)
- Test: `quality/tests/test_capabilities.py`

**Interfaces:**
- Produces:
  - `MapBundle.required_capabilities() -> frozenset[str]`: the keys of `rules.modules` that are in `BOT_SUPPORT_REQUIRED`, plus `"country_tickets"` if any ticket endpoint is a `CountryRef`.
  - `BaseBot.SUPPORTED_MODULES: ClassVar[frozenset[str]] = frozenset()`.
  - `missing_capabilities(bot: object, bundle: MapBundle) -> frozenset[str]` uses `getattr(bot, "SUPPORTED_MODULES", frozenset())`, so non-BaseBot bots count as supporting nothing.
  - `class UnsupportedCapabilityError(ValueError)`. Its message names each bot class and its missing capabilities.
  - `initialize_game(bots, map_name=DEFAULT_MAP_NAME, round_number=0, seed=None, bundle: MapBundle | None = None, enforce_capabilities: bool = False)`. When enforcing, it raises before creating any player. The bundle is passed to `GameContext(bundle=...)`.
  - `GameRecord.rules_fingerprint: str | None = None`, serialized as `"rulesFingerprint"` and absent from old records. `record_of` fills it from `context.rules.fingerprint()`.
  - `replay_game(record, bundle=None)` and `replay_to_turn(record, turn_count, bundle=None)` raise `ValueError("rules fingerprint mismatch ...")` when the record has a fingerprint that differs from the loaded bundle's.
  - `map_eval.gauntlet_profile` and `bot_lab` call `initialize_game(..., enforce_capabilities=not args.allow_unsupported)`.

- [ ] **Step 1: Write failing tests.**

```python
def test_required_capabilities(self):
    self.assertEqual(load_bundle("switzerland").required_capabilities(), frozenset({"country_tickets"}))
    self.assertEqual(load_bundle("classic").required_capabilities(), frozenset())
    self.assertIn("tunnels", MapBundle.model_validate(raw_bundle(rules={"modules": {"tunnels": {}}})).required_capabilities())

def test_enforced_game_rejects_unsupported_bot(self):
    with self.assertRaisesRegex(UnsupportedCapabilityError, "RandomBot.*country_tickets"):
        initialize_game([QualifierBot(), RandomBot()], map_name="switzerland", enforce_capabilities=True)

def test_unenforced_game_still_runs(self): ...  # same seats, enforce off -> constructs fine

def test_record_carries_fingerprint(self):
    game = initialize_game([QualifierBot(), QualifierBot()], map_name="classic", seed=3).game; game.play()
    record = GameRecord.from_dict(record_of(game).to_dict())
    self.assertEqual(record.rules_fingerprint, load_bundle("classic").rules.fingerprint())

def test_replay_rejects_fingerprint_mismatch(self):
    record.rules_fingerprint = "000000000000"
    with self.assertRaisesRegex(ValueError, "fingerprint"):
        replay_game(record)

def test_old_record_without_fingerprint_still_replays(self):
    record.rules_fingerprint = None
    self.assertEqual(replay_game(record).context.scores, game.context.scores)
```

- [ ] **Step 2: Run them.** Run `uv run python -m unittest quality.tests.test_capabilities -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests again, plus the parity and full suites.** Expected: all PASS.
- [ ] **Step 5: Commit** with message `feat(bots): capability gating and rules-fingerprinted game records`.

### Task 13: QualifierBot tunnel support, tunnels on in three maps, ablation tagging

**Files:**
- Modify:
  - `integrations/external/bots/qualifier_bot.py` (`act` dispatch, `_route_cost`, `SUPPORTED_MODULES`)
  - `operations/data/maps/europe.json`, `switzerland.json`, `nordic_countries.json` (add `"modules": {"tunnels": {"reveal": 3}}`)
  - `operations/research/map_eval.py` (`map_profile(..., bundle=None)`, `--disable-module`, profile tagging, `PROFILE_SCHEMA_VERSION = 2`)
  - `quality/tests/fixtures/parity/europe.json` (regenerated)
- Test: `quality/tests/test_tunnels.py`, `quality/tests/test_map_eval.py`

**Interfaces:**
- Consumes: `PlayerView.expected_tunnel_surcharge`, `PlayerView.decision_info` (Task 11), `initialize_game(bundle=...)` (Task 12)
- Produces:
  - QualifierBot:
    - `SUPPORTED_MODULES = frozenset({"country_tickets", "tunnels"})`.
    - For `view.decision == "tunnel_surcharge"` it returns the first `PayTunnel` in `legal_actions` if there is one, otherwise `AbortTunnel()`.
    - `_route_cost` adds `view.expected_tunnel_surcharge(colors) / 2` for tunnel routes when `"tunnels" in view.rules.modules`. `colors` is `[route.color]` when `route.color not in (None, "X")`. Otherwise it is the single non-`L` color in `route.payment_colors()` that the bot holds most of, with ties broken alphabetically.
  - map_eval:
    - `map_profile(map_name, games=40, seed_base=20000, bundle: MapBundle | None = None) -> dict`. The profile gains `"rules_fingerprint"`, `"modules": sorted(rules.modules)` and `"verified": bundle.meta.verified`, so calibration can filter on verified maps.
    - `bundle_without(bundle: MapBundle, disabled: set[str]) -> MapBundle` returns `bundle.model_copy(update={"rules": rules.model_copy(update={"modules": {k: v for k, v in rules.modules.items() if k not in disabled}})})`. The `--disable-module NAME` flag (repeatable) uses it.

- [ ] **Step 1: Write failing tests.**

```python
# test_tunnels.py
def test_qualifier_pays_when_affordable_else_aborts(self): ...  # drive the bot's act() with a stub view (decision="tunnel_surcharge") and both legal lists

def test_qualifier_finishes_europe_with_tunnels(self):
    harness = initialize_game([QualifierBot(), QualifierBot()], map_name="europe", seed=11, enforce_capabilities=True)
    harness.play()
    decisions = [a for _, a in harness.game.context.action_log if isinstance(a, (PayTunnel, AbortTunnel))]
    self.assertTrue(decisions)  # tunnels actually exercised

# test_map_eval.py
def test_profile_tags_rules_and_modules(self):
    profile = map_eval.map_profile("europe", games=2)
    self.assertEqual(profile["modules"], ["tunnels"])
    self.assertEqual(profile["schema_version"], 2)

def test_disable_module_ablation(self):
    bundle = map_eval.bundle_without(load_bundle("europe"), {"tunnels"})
    self.assertEqual(map_eval.map_profile("europe", games=2, bundle=bundle)["modules"], [])
```

- [ ] **Step 2: Run them.** Run `uv run python -m unittest quality.tests.test_tunnels quality.tests.test_map_eval -v`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement the QualifierBot and map_eval changes, then add the `tunnels` module to the three JSON files.**
- [ ] **Step 4: Re-baseline europe.** Run `uv run python -m quality.tests.test_rules_parity --regenerate --map europe`. Then run `git diff --stat quality/tests/fixtures/parity/`. Expected: only `europe.json` changed, and `classic.json` is untouched.
- [ ] **Step 5: Run the full suite.** Run `uv run python -m unittest discover -s quality/tests`. Expected: all PASS.
- [ ] **Step 6: Commit** with message `feat(maps): enable tunnels on europe, switzerland, nordic; QualifierBot tunnel support`. The commit body states that the europe golden was re-baselined because tunnels are now enforced, and that europe records made before this commit (which have no fingerprint) will not replay faithfully.

**Phase 2 gate (the spec's exit criterion):**
1. Run the ablation: `uv run python operations/research/map_eval.py --maps europe --games 40` and `uv run python operations/research/map_eval.py --maps europe --games 40 --disable-module tunnels`.
2. Expected: two rows in `map_profiles.jsonl`, tagged `modules: ["tunnels"]` and `modules: []`.
3. Report the differences in `game_length_mean`, `score_mean`, `seat0_win_rate` and `ticket_completion_rate` to the user before any Phase 3 work.
