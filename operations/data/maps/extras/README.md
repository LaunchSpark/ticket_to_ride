# Map Data Extras (Sidecar Files)

Sidecar JSON files in this directory capture official *Ticket to Ride* map data that the current Phase 1–2 `MapBundle` schema (`services/native-runtime/src/ticket_to_ride/engine/state/map_bundle.py`) cannot express. They are inputs for planned Phase 3 schema and module work.

`available_maps()` scans only `operations/data/maps/*.json` (non-recursive), so files in `extras/` are ignored by the current engine loader.

## File Format

Each `<map_id>.json` contains a subset of the following top-level fields:

| Field | Type | Description |
|---|---|---|
| `map_id` | `string` | Stem matching `operations/data/maps/<map_id>.json`. |
| `schema_version` | `int` | Sidecar format version (`1`). |
| `status` | `string` (optional) | Set to `reference_only_base_bundle_verified` on `classic` and `europe` (locked base bundles). |
| `ticket_tiers` | `object` | Maps tier/deck name (`long`, `regular`, `short`, `big_cities`, `new_1910`, `mystery_train`, ...) to lists of ticket IDs from the base bundle. |
| `variants` | `object` (optional) | Alternate official rulesets bundled in the same box (e.g., `usa_1910`: `mega`, `1910`, `big_cities`). |
| `variable_tickets` | `array` (optional) | Country or multi-option tickets whose official cards carry multiple target values (`options: null` marks tables not yet transcribed from primary card scans). |
| `tour_tickets` | `object` (optional) | Metadata for multi-city tour tickets missing from the base JSON. |
| `pieces` | `object` (optional) | Non-train or secondary piece pools (e.g., `station`, `bus`, `passenger_meeples`, `shared_bullet_trains`, `city_markers`, `harbors`, combined train+ship allocation). |
| `decks` | `object` (optional) | Secondary card decks (`ship`, `ferry`, `festival`) not representable in single-deck play. |
| `deck_notes` | `object` (optional) | Draw/market tweaks such as `mulligan_disabled` or `face_up_locomotive_counts_as_one_draw`. |
| `open_lanes_override` | `object` (optional) | Per-route-group lane rules where official rules differ between double/triple/border routes (e.g., `northern_lights`, `poland`). |
| `setup` | `object` (optional) | Starting hand size, tiered initial ticket deals, mid-game ticket draw counts (`draw_ticket_deal`), discard behavior (`removed_from_game`), `final_turns_after_trigger`, and score-track offsets. |
| `mechanics` | `array` | List of `{id, summary}` entries describing rules/modules the engine does not yet simulate. |
| `unverified` | `array` (optional) | Specific gaps or discrepancies not yet confirmed from a primary source. |
| `notes` | `string` (optional) | Short clarifications on intentional design choices or edge cases. |
| `sources` | `array` | Source URLs consulted during the audit. |

## Maintenance Rules

- Never invent missing ticket lists or exact multi-value card tables; record gaps under `unverified` or with `null` values instead.
- Do not modify `../classic.json` or `../europe.json` — they are locked by golden replay tests.
- Keep ticket IDs synchronized with the base bundle whenever tickets are edited.
