# Modular Map Rules — Design (Revised)

**Date:** 2026-12-19
**Status:** Draft, for review. Not yet broken into an implementation plan.
**Supersedes:** the Antigravity draft `modular_map_rules_plan.md` (2026-12)

## Goal

Make each map's rules data instead of code, so that:

1. The 19 maps in `operations/data/maps/` play by their own constants
   (scoring, train count, deck, number of parallel lanes) instead of the
   classic ones.
2. A map generator can switch mechanics on and off.
3. `map_eval.py` can measure what each mechanic does to a map, using bots
   that actually understand that mechanic.

## Non-goals (for now)

- Implementing the economy mechanics yet. Passengers, festivals, tech cards,
  harbors, city ownership, train+ship decks and collectibles are valuable
  and will be built after Phases 0–2. The framework built in Phases 0–2 must
  be able to take them without redesign (see "Extensibility for economy
  modules").
- Pairwise "conflict lab" sweeps. The first sweeps turn on one mechanic at a
  time on a fixed base map.

## What changed from the draft

| Draft | Revised | Why |
|---|---|---|
| ~20 modules across 5 phases | Phases 0–2 have exit criteria; economy modules come next, on a framework already shaped for them | Each module is a real engine feature, and sweeps over 15+ modules blow up |
| Hook protocol with 7 hooks | Config compiled into precomputed structures at load; module hooks run only at turn, claim and scoring points, never per route | Claimability checks are hot loops tuned around caches |
| Tunnels listed among "claim modifiers" | Tunnels are built first, to prove the **mid-claim decision** pattern | It is the hardest pattern; stations and the rest reuse it |
| Generic fallback for unknown actions | Bots **declare** the modules they support; research runs exclude bots that don't | Otherwise sweeps measure bot incompetence, not the mechanic |
| `color`, `cost`, `flags.ferry`, `meta.locomotives` all on a route | `cost` string is the only source of truth | Prevents a generator from writing values that contradict each other |
| New `r_001` route IDs | The converter writes the current `City1-City2-N` IDs | Keeps stored replays and route lookups valid |
| `no_transit` traversal rule | Country nodes are authored as **leaves**; the validator enforces it | A leaf can't be passed through, so union-find and Dijkstra need no change |
| Conflict table stated as fact | Relabeled as hypotheses, each with a test | None of it has been measured yet |

## Design principles

1. **Compile, don't hook, in hot paths.** Load JSON → validate → build a
   frozen `MapRules` plus the precomputed indexes the engine already uses
   (sibling groups, adjacency). Route-level checks read plain ints and dicts.
   Module code runs only at coarse points: once per turn, per decision, per
   claim, and at scoring.
2. **One source of truth per fact.** Anything that can be derived (route
   color from cost, `required_capabilities` from modules) is derived, never
   stored.
3. **A module present in the file means it is enabled.** There are no
   `"enabled": false` entries.
4. **All randomness goes through `GameContext.rng`.** Every new decision is
   logged in `action_log`, so `(seed, action_log)` keeps replaying exactly.
5. **No mechanic enters research sweeps until at least one benchmark bot
   declares support for it.**

## Map file format

One file per map: `operations/data/maps/<id>.json`, validated by a Pydantic
model in `engine/state/map_bundle.py`.

```jsonc
{
  "schema_version": 1,
  "id": "switzerland",
  "meta": {
    "name": "Switzerland",
    "players": { "min": 2, "max": 3 },
    "source": "official",            // official | generated
    "verified": false                // true only after a human checks it against the rulebook
  },

  "rules": {
    "score_table": { "1": 1, "2": 2, "3": 4, "4": 7, "5": 10, "6": 15 },
    "pieces": { "train": 40 },        // dict of pools; e.g. {"train": 25, "ship": 50} later
    "endgame": {
      "trigger_pieces_remaining": 2,
      "bonuses": [{ "type": "longest_path", "points": 10 }]
    },
    "decks": {                        // keyed by deck name; a "ship" deck slots in later
      "train": {
        "counts": { "W": 12, "B": 12, "U": 12, "G": 12, "Y": 12, "O": 12, "R": 12, "P": 12, "L": 14 },
        "market_size": 5,
        "mulligan_at_locomotives": 3
      }
    },
    "tickets": { "deal": 3, "initial_keep": 2, "draw_keep": 1 },
    "open_lanes": { "2": 1, "3": 1 },  // player count -> usable lanes per group; missing = all lanes
    "modules": {
      "tunnels": { "reveal": 3 }
    }
  },

  "nodes": [
    { "id": "Zürich", "kind": "city", "xy": [53.9, 25.8] },
    { "id": "Deutschland (Basel)", "kind": "country", "country": "Deutschland" }
  ],

  "routes": [
    { "id": "Basel-Deutschland_(Basel)-1", "city1": "Basel", "city2": "Deutschland (Basel)",
      "length": 1, "cost": "1U", "tunnel": true }
    // optional: "group": "<key>" overrides the default parallel group (the sorted city pair)
    // reserved: "mode": "train" (default); "ship" etc. once dual mode exists
  ],

  "tickets": [
    { "id": "t01", "city1": "Basel", "city2": "Bern", "value": 5 },
    { "id": "t02", "city1": "Basel", "city2": { "country": "Deutschland" }, "value": 6 }
  ]
}
```

**Defaults:** every `rules` field defaults to today's classic value. A
minimal generated map can therefore be just `nodes`, `routes` and `tickets`.

**Validator checks:**

- Every route `cost` parses (`costs.parse_cost`) and adds up to `length`.
- Every route length appears in `score_table`.
- Route IDs are unique.
- The graph is connected.
- Every ticket endpoint resolves (to a city, or to at least one node of
  that country).
- Every `kind: country` node is a leaf (degree 1).
- `open_lanes` values are between 1 and the largest group size.
- Every key under `modules` is a module the engine knows.

## Phase 0 — Format, converter, parity

1. Add the `MapBundle` model, the validator, and `load_map(id)`.
2. Write `operations/tools/convert_maps.py` (CSV → JSON). It:
   - writes the current route IDs: the `City1-City2-N` scheme from
     `map.py`, with N counted per `(pair, length)` exactly as it is today;
   - turns the `Color` column into `cost` (`"{length}{color}"`) unless a
     `Cost` column is present;
   - splits a collapsed country node into one leaf per route that touches
     it (`Italia` → `Italia (Lugano)`, …) and rewrites tickets aimed at it
     to `{"country": ...}`;
   - writes `"verified": false` for every map except classic and europe;
   - gives classic an explicit `tickets` list, ending the silent fallback to
     `Destination_tickets.csv`.
3. Make `MapGraph`, `TicketDeck`, `available_maps()` (which currently only
   looks for `*.csv`), `map_eval.py` and the notebook harness read the
   bundle.
4. Once the parity tests pass, **delete the CSV loader and the CSVs**. Keep
   the converter script. There is no long period of supporting both formats.

**Exit criteria:**

- All 19 maps convert and validate.
- Golden test: for classic and europe, 20 seeds × QualifierBot mirror
  matches produce action logs and final scores identical to the CSV engine.
- `map_eval.py` profiles for classic and europe are unchanged.

## Phase 1 — Constants and topology

| Change | Files |
|---|---|
| `score_table`, `endgame.bonuses` (`longest_path`, plus `globetrotter` as the second evaluator to prove the list works) | `game.py` |
| `rules.pieces` → `pieces_remaining: dict`; `trains_remaining` stays as a property because views and bots read it | `player.py`, `views.py` |
| `endgame.trigger_pieces_remaining` | `game.py:_is_game_over` |
| `decks.train` counts, market size, mulligan threshold (the context holds decks in a dict keyed by name, with `get_train_deck()` kept as a shortcut) | `decks.py`, `game_context.py` |
| Score kept as named terms (`routes`, `tickets`, `longest_path`, …) and summed, so modules can add terms | `game.py:_score_game`, `views.py` |
| `tickets` deal and keep counts | `player.py` (`min_keep` is hardcoded at line 57) |
| Parallel group = sorted city pair, or `group` override (length dropped from the key) | `map.py:Route._sibling_group_key` |
| `open_lanes` replaces `player_count <= 3` | `map.py:_route_claimable_by` |
| The same two changes in the bot-side copy of the sibling rules | `integrations/external/ml/xgb_features.py:199-209` |
| Ticket endpoints that are sets of nodes (`{"country": X}`): completion = any pair connected; cost = cheapest connection from several starting nodes | `decks.py:DestinationTicket`, `map.py:CulledMap.cheapest_connection`, `views.py:ticket_costs` |

The new claim rule: a route is claimable if it is unclaimed, the player
owns no lane in its group, and fewer than `open_lanes[player_count]` lanes
in the group are claimed (missing key means all lanes). This gives today's
behavior on classic and europe, where every group has at most 2 lanes.

**Performance budget:** at most 5% regression on `profile_engine.py`
(classic, 4 players).

**Exit criteria:**

- Phase 0 golden tests still pass.
- New unit tests cover triple lanes (old_west, poland), mixed-length groups
  (japan, nordic, UK, great_lakes) and country tickets (switzerland).
- `map_eval.py` runs on all 19 maps without errors.

## Phase 2 — Tunnels (the decision-phase pattern)

Tunnels are the template for every mechanic that asks the player a question
partway through an action.

**Flow:**

1. The player picks a `ClaimRoute` for a route with `tunnel: true`. Legality
   is unchanged: they must be able to afford the base cost.
2. The engine reserves the payment (cards stay in hand until committed).
   It reveals `reveal` cards with `deck.draw_face_down()`. Their order comes
   from the shuffled deck, so replays reproduce it.
3. Surcharge rule: each revealed card that matches a color used in the
   payment, or is a locomotive, adds 1 card. The surcharge is paid with that
   color or with locomotives. If the payment was all locomotives, only
   revealed locomotives count.
4. If the surcharge is above 0, the engine asks a new decision through the
   existing `__choose(legal, "tunnel_surcharge", reveal=...)`. The legal
   options are:
   - `PayTunnel(payment=...)`, one per payment the player can afford;
   - `AbortTunnel()`, always legal.
   The menu is ordered so that `legal[0]` is the cheapest payment if one is
   affordable, otherwise abort.
5. On pay, base cost and surcharge are spent and the route is claimed. On
   abort, nothing is spent and the turn ends. Either way, the revealed cards
   go to the discard pile.

**Wiring:**

- Register `PayTunnel` and `AbortTunnel` in `replay.py`'s action registry,
  the bot API models and views, and `game_logger`.
- Revealed cards are public: put them in the decision kwargs and the log.
- Add an expected-surcharge helper to `PlayerView` (from `unknown_pool`) so
  bots can price tunnel risk.

**Bot capability gating** (built in this phase):

- Add `BaseBot.supported_modules: frozenset[str]`, empty by default.
- `MapRules.required_capabilities` is the set of enabled modules that add
  decisions or change how claims work. Plain constants never require
  anything.
- `bot_lab` and `map_eval` refuse a match where any bot lacks a required
  capability. A `--allow-unsupported` flag allows smoke tests.
- QualifierBot gains `tunnels` support: it values a tunnel route with the
  expected surcharge, and pays if it can afford to, otherwise aborts.

**Exit criteria:**

- Tunnel replays are exact (round-trip test on 20 seeds).
- europe, switzerland and nordic run with tunnels on.
- An ablation run compares europe with and without tunnels in map_eval, and
  each result row is tagged with the modules that were on.

## Extensibility for economy modules

Economy modules come after Phase 2, but Phases 0–2 must leave room for them.
Each item below is either built now or reserved in the format now, so the
later work adds code without reshaping the schema or the engine core.

| Need (example modules) | Built in Phases 0–2 | Added later |
|---|---|---|
| Several piece pools (train+ship) | `rules.pieces` is a dict; the player stores `pieces_remaining: dict`, with `trains_remaining` as a property | End-game trigger over several pools; pool-exchange action |
| Several decks (ship deck, ferry deck) | `rules.decks` keyed by name; the context holds a dict of decks | Draw actions that name a deck |
| Route modes | `mode` reserved on routes, default `train` | Mode-specific pieces and decks |
| New turn actions (buy tech, place station, claim city, exchange pieces) | A `Module` protocol with `turn_actions(player) -> list[Action]` and `apply(player, action)`; `legal_turn_actions` appends the actions of enabled modules. Tunnels are the first user | One module class per mechanic |
| Questions partway through an action | The tunnel decision pattern: `__choose(legal, "<decision>", **public_info)` plus logged follow-up actions | Station's borrowed-route choice, harbor placement |
| Per-game and per-player state (tech owned, tokens, collected passengers) | `GameContext.module_state[module][...]`, serializable; each module declares which fields are public and which are private, and views expose them on that basis | Module-specific state |
| Extra score terms (tech, collectibles, harbors, unused stations) | Named score terms (Phase 1); `Module.score_terms(player) -> dict[str, int]` | Each module's own terms |
| Rules that block or reprice claims (tech locks, special-only locomotives) | `Module.claim_filter` / `Module.payment_options`, called once per turn to filter the menu, never inside per-route claimability checks | The module logic |
| Config validation | Each module registers its own Pydantic config model; unknown module keys are rejected | New models |
| Bots | `supported_modules` gating (Phase 2) | Bot support per module |

The `Module` protocol is defined in Phase 2, with only the methods tunnels
need. The rest are added with the first module that needs them. The table
above is the target shape, so no method added later should require
reshaping the parts built now.

## Phase 3 and beyond — after the Phase 2 results are reviewed

Candidates, in rough order of cost relative to value:

| Mechanic | Kind | Needs bot support? | Notes |
|---|---|---|---|
| Ticket tiers (long/short initial deal) | setup constant | no | Europe and others |
| Variable-country tickets | ticket kind | yes (valuation) | Switzerland. Builds on Phase 1's set endpoints |
| Mountains / extra pieces per route | claim modifier | light | Legendary Asia. Separate `cards_spent` from `pieces_placed` |
| Stations | decision (placement) plus a choice at scoring | yes | Reuses the decision pattern; the borrowed-route choice is a decision at scoring time |
| Tour tickets | ticket kind | yes | Rails & Sails World |
| Mandala, Shinkansen, network-connected claims | scoring or claim rule | yes | Niche; only if the generator needs them |
| Dual mode (train+ship), tech cards, ferry deck, city ownership, collectibles | economy | yes, heavy | Planned next after Phase 2. Each is a sub-project on the framework above |

### Phase 3 economy: sub-projects

Each economy mechanic is its own plan, built on the shared framework and
landed in this order. Each one adds only the `Module` methods it needs
(principle: the table in "Extensibility for economy modules" is the target
shape; methods arrive with their first user).

| Sub-project | Maps | Framework it adds | Exit criterion |
|---|---|---|---|
| **3A: framework + passengers** (collectibles) | Germany | `Module.setup`, `after_claim`, `score_terms`, public/private module state in views | Germany ablation (passengers on/off, 40 games) reported |
| 3B: tech cards | United Kingdom | `turn_actions` + `apply` (module turn actions), `claim_filter`, `payment_options` | UK ablation reported |
| 3C: dual mode + harbors | Rails & Sails World, Great Lakes | Route `mode`, piece pools per mode, deck named in draw actions, pool-split setup decision, multi-pool end trigger | R&S ablation reported |
| 3D: country cards | Poland | none new (setup + after_claim + score_terms) | Poland ablation reported |
| 3E: stations / city ownership | Europe (stations), Old West | Scoring-time decision; claim rules that depend on owned cities | Ablations reported |

Rule values for every sub-project come from the per-map sidecars in
`operations/data/maps/extras/` written by the map data audit
(`docs/research/map-data-audit.md`), never from memory. A sub-project whose
sidecar values are missing or unsourced stops at its "enable on the map"
task and reports back.

### 3A design: passengers

Rules (Germany): at setup, passengers of several colors are drawn at random
and placed on cities; each city with a printed slot count gets that many.
When a player claims a route, they take one passenger from each end city
that still has any, choosing the color. At scoring, for each color, the
players with the most passengers of that color score the first rank's
points and the next group scores the second rank's points.

- **Config** (`PassengersConfig`): `colors: dict[str, int]` (bag
  contents), `city_slots: dict[str, int]` (node id → passengers placed),
  `rank_points: tuple[int, ...]` (points for 1st, 2nd, … group),
  `tie_rule: "dense" | "skip"`. `dense`: tied players share a rank, and the
  next distinct count takes the next rank. `skip`: tied players share a
  rank, and the next distinct count skips one rank per extra tied player
  (standard competition ranking). Players with zero of a color never score
  for it.
- **Validation:** every `city_slots` key is a node; `sum(city_slots) <=
  sum(colors)`; `rank_points` is non-empty.
- **State:** `module_state["passengers"] = {"cities": {city: Counter},
  "held": {player_id: Counter}}`. All of it is public.
- **Randomness:** setup builds the bag as sorted elements, shuffles it with
  `GameContext.rng` after decks and tickets are built, and fills cities in
  sorted id order. Classic consumes no extra randomness.
- **Decision:** `"passenger_pickup"` with `decision_info = {"city": id,
  "available": {color: n}}` and legal `TakePassenger(city, color)` actions,
  one per color present, sorted by color. When only one color is present
  the engine takes it without asking (deterministic, so replay stays exact).
  Cities are resolved in `route.city1`, `route.city2` order.
- **Score term:** `"passengers"`, recomputed every turn like the other terms.
- **Bots:** `passengers` needs bot support. QualifierBot picks the color
  with the largest gain in its own majority points, ties broken by color
  name.

## Generator integration

- `MapProfile` gains `rules_fingerprint` (a hash of `rules`) and `modules`
  (a sorted list), so results with different rules never get mixed up.
- Sweeps are **ablations**: one base topology, one mechanic toggled, N
  seeds. Pairwise interactions are tested only for pairs an ablation flags.
- Calibration bands use only maps with `meta.verified: true`.

## Interaction hypotheses (unmeasured)

| Hypothesis | How to test |
|---|---|
| Mountains plus a small piece pool shorten games too much | Ablation over the piece pool; watch game length and the end-trigger turn |
| Tunnels on routes that need pairs make claims too swingy | Not on any official map; defer until pair routes exist |
| Stations reduce the effect of blocking | Ablation on europe: blocking-event rate versus score spread |
| Stacking end-game bonuses weakens the route and ticket score signal | Score breakdown in map_eval with 0, 1 and 2 bonuses |
| Several decks increase branching and slow games | Backlog; measure decisions per turn if dual mode is built |

## Decisions (proposed; confirm before the plan is written)

1. **CSV or JSON:** convert in one step, delete the CSVs after the parity
   tests pass, keep the converter.
2. **Bot actions:** a normalized legal-action menu (as today), plus
   `supported_modules` gating for research runs.
3. **Border nodes:** un-collapsed leaves with a `country` field. No transit
   rule is needed.
4. **First slice:** Phases 0, 1 and 2.

## Open questions

- **Data accuracy:** who checks the 17 new map and ticket CSVs (route counts,
  total train spaces, ticket counts) against the published components before
  they are marked `verified`?
- Are any stored PocketBase matches on maps other than classic and europe?
  That decides how strictly their IDs must be preserved. The converter keeps
  them anyway.
- External HTTP bots: do new decision types need a protocol version bump in
  `clients/bot_api`, or is `supported_modules` gating enough?
