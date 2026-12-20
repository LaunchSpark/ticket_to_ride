# Ticket to Ride Map Data Audit

**Date:** 2026-12-20
**Branch:** `data/map-data-audit`
**Scope:** All 19 map bundles in `operations/data/maps/*.json`

## Summary

All 19 bundles were audited against official Days of Wonder rulebook details, BoardGameGeek/wiki references, and component/card inventories. Previously, the 17 non-verified maps carried classic defaults (`players: 2-5`, `pieces: train 45`, `longest_path: 10`, classic 110-card deck, `tickets: 3/2/1`, `open_lanes: {2:1, 3:1}`).

- **Base bundles updated:** 17 (`classic.json` and `europe.json` were **not** modified).
- **Sidecar files added:** 19 files in `operations/data/maps/extras/<map_id>.json` plus `extras/README.md`.
- **`meta.verified` status:** Kept `false` on all 17 updated maps because unmodeled mechanics, secondary decks, or unverified card-level details remain (e.g., exact Switzerland country-ticket tables, missing 8 Rails & Sails World tour tickets, Old West 42 vs 50 ticket discrepancy).
- **Key non-issues verified:**
  - Prompt mentioned a suspected "Nordic: 52 locomotives" value; official *Ticket to Ride: Nordic Countries* has **14 locomotives** in a 110-card deck (`12 × 8 + 14 = 110`).
  - `classic.json`'s 4 ticket values that differ from `usa_1910.json` (`Oklahoma City–Sault St. Marie: 9`, `Los Angeles–Miami: 20`, `Los Angeles–New York: 21`, `Seattle–New York: 22`) are authentic 2004 base-game values (rebalanced to 8, 19, 20, 20 in USA 1910).
  - Official *Iberia* rules confirm `Francia` is treated as a normal city node (not a non-transit country leaf).

## Findings in Locked Verified Maps (Not Modified)

| Map | Finding |
|---|---|
| `classic` | **No errors found.** All 30 tickets, player range (2–5), 45 trains, 110-card deck, Longest Path (10), 3/2/1 ticket deal/keep, and `{2: 1, 3: 1}` lane limits match the original 2004 edition. |
| `europe` | **`rules.tickets.deal` is `3`, should be `4`** (official setup deals 1 blue-backed long ticket + 3 tan regular tickets, keep at least 2). Also missing from schema: **3 stations per player** (+4 pts each unused) and the **6 long / 40 regular** ticket split (`t001`–`t006` are long). Left untouched because `europe.json` is locked by golden replay tests. |

## Per-Map Audit Table

| Map | Changes Applied to JSON | Unverified / Remaining Gaps | Confidence |
|---|---|---|---|
| `classic` | *(Locked — unchanged)* | None | High |
| `europe` | *(Locked — unchanged)* | `tickets.deal` is 3 vs official 4 (1 long + 3 regular); 3 stations unmodeled | High |
| `germany` | `score_table` 1–7, `endgame.bonuses` → `globetrotter: 15`, `tickets.deal` 3→4, `meta.notes` | Short/long draw mix & mid-game draw count (3 vs 4); edge-ticket split inferred from `<=11` (55) / `>=12` (34); 60 passenger meeples unmodeled | High (rules) / Medium (ticket tier IDs) |
| `iberia` | `score_table` 1–5, `pieces.train` 45→35, `bonuses` → `[]`, `tickets` 3/2/1→6/4/1, `meta.notes` | 54 Festival cards, 1 Ticket Draft card (replaces standard draw), festival scoring unmodeled | High |
| `india` | `players.max` 5→4, `score_table` 1–6 & 8, `tickets.deal` 3→4, `meta.notes` | Grand Tour / Mandala loop bonus (+5/+5/+10/+10/+10, cap +40) unmodeled | High |
| `italy` | `score_table` 1–7, `bonuses` → `[]`, `tickets` 3/2/1→5/3/1, `meta.notes` | 17 Regions bonus (up to 56 pts) and 10-card Ferry deck unmodeled; **`Svizzera` topology bug** (currently `kind=city` with 4 neighbors instead of dead-end country leaves) | High |
| `japan` | `score_table` 1–6, `pieces.train` 45→20, `bonuses` → `[]`, `tickets.deal` 3→4, `meta.notes` | 16 shared Bullet Trains, Shinkansen route tags, exact bonus/penalty table, dual trigger unmodeled | High (constants) / Medium (Shinkansen details) |
| `legendary_asia` | `score_table` 1–6, `bonuses` → `[]`, `tickets.deal` 3→4, `meta.notes` | 6 long / 30 regular split (inferred from value ≥16: `t001`–`t006`), Mountain X counts (+2 pts/extra train), Asian Explorer (10 pts, most cities in 1 network) unmodeled | High (constants) / Medium (long ticket IDs) |
| `london` | `players.max` 5→4, `pieces.train` 45→17, `score_table` 1–4, `bonuses` → `[]`, `decks.train` 44 cards (6×6 no R/W + 8 L), `tickets` 3/2/1→2/1/1, `meta.notes` | 2-card starting hand, mid-game draw 2 keep 1, District bonuses (city-to-district mapping not in JSON) | High |
| `nordic_countries` | `players.max` 5→3, `pieces.train` 45→40, `score_table` 1–6 & 9, `bonuses` → `globetrotter: 10`, `mulligan_at_locomotives` 3→6 (disabled), `tickets.deal` 3→5, `meta.notes` | Restricted locomotives, face-up L as 1 draw, 3-for-1 ferry substitution, 9-space Murmansk–Lieksa wildcard rule, removed discarded tickets | High |
| `northern_lights` | `pieces.train` 45→40, `score_table` 1–5, `bonuses` → `[]`, `decks.train.counts.L` 14→18 (114 cards), `tickets.deal` 3→4, `meta.notes` | Full text/points of 11 random Bonus Cards (4 drawn per game); triple routes allow 2 lanes at 3p (double stay 1 lane); score offset 100 | Medium–High |
| `old_west` | `players.max` 5→6, `pieces.train` 45→40, `score_table` 1–7, `bonuses` → `globetrotter: 15`, `tickets` 3/2/1→5/3/1, `meta.notes` | **Ticket count gap: JSON has 42 tickets (matches Fandom wiki) vs 50 listed in rulebook** (not invented); Home City + 3 City Markers, Alvin the Alien optional | High (rules) / Medium (42 vs 50 tickets) |
| `poland` | `players.max` 5→4, `pieces.train` 35, `score_table` 1–5, `bonuses` → `[]`, `tickets.deal` 3→4, `meta.notes` | 7 neighboring Country Card decks unmodeled; border country routes (incl. 3–4 lane groups) open at all player counts unlike internal double routes | High |
| `rails_and_sails_great_lakes` | `pieces.train` 45→50, `trigger_pieces_remaining` 2→6, `bonuses` → `[]`, `decks.train` 80 cards (11×6 no O/U + 14 L), `market_size` 5→6, `tickets` 3/2/1→5/3/1, `meta.notes` | Dual train+ship pools (50 from 33T+32S), 60-card Ship deck (24 single + 36 double), route modes, 3 Harbors, 3T+7S start, draw 4 keep 1, 2 final turns | High |
| `rails_and_sails_world` | `pieces.train` 45→60, `trigger_pieces_remaining` 2→6, `bonuses` → `[]`, `decks.train` 80 cards (11×6 no O/U + 14 L), `market_size` 5→6, `tickets` 3/2/1→5/3/1, `meta.notes` | **Missing 8 Tour Tickets** (57 regular / 65 official total; not invented due to incomplete primary sequences/scores); same dual-mode/ship/harbor/2-final-turns gaps as Great Lakes | High (rules) / Medium (missing 8 tours) |
| `south_korea` | `score_table` 1–6, `bonuses` → `[]`, `tickets` 3/2/1→6/4/1, `meta.notes` | Province Mat regional scoring (over-building optional) and 3 Express Train cards (+1/+2/+3) unmodeled | High |
| `switzerland` | `players.max` 5→3, `pieces.train` 45→40, `score_table` 1–6, `tickets.deal` 3→5, `open_lanes` `{2:1,3:1}`→`{2:1}`, `meta.notes` | Exact per-country point tables for 12 country tickets (`t035`–`t046`, flattened to max value in JSON) not sourced verbatim; tunnel-only locomotives; face-up L as 1 draw; removed discards | High (rules) / Low (exact variable-ticket tables) |
| `united_kingdom` | `players.max` 5→4, `pieces.train` 45→35, `score_table` 1–6 & 10=40, `bonuses` → `[]`, `decks.train.counts.L` 14→20 (116 cards), `mulligan_at_locomotives` 3→6 (disabled), `tickets` 3/2/1→5/3/1, `open_lanes` `{2:1,3:1}`→`{2:1}`, `meta.notes` | Technology tree (concessions, length unlocks, upgrades), starting extra locomotive (4+1L) | High |
| `usa_1910` | `score_table` 1–6, `bonuses` → `longest_path: 10` + `globetrotter: 15`, `tickets` 3/2/1→5/3/1, `meta.notes` | Configured for Mega variant (all 69 tickets: 30 classic + 35 1910 + 4 Mystery Train; verified 15+19+1=35 Big Cities). Mid-game draw is 4 keep 1; alternate 1910 & Big Cities decks in sidecar | High |

## Schema Gaps for Phase 3

1. **Ticket tiers & multi-deck setup (`TicketRules`):** Need separate pools (e.g., `long`/`regular` on Europe & Legendary Asia; `short`/`long` with declared draw mix on Germany; `mega`/`1910`/`big_cities` variants on USA 1910).
2. **Mid-game ticket draw count (`draw_deal`):** `TicketRules` only has `deal`, `initial_keep`, and `draw_keep` — the engine hardcodes drawing 3 tickets mid-game, which is wrong for `london` (2), `usa_1910` (4), `rails_and_sails_*` (4), and `iberia` (draft-only via deck event card).
3. **Starting hand size & composition:** Engine assumes 4 cards; `london` uses 2, `united_kingdom` uses 4 + 1 Locomotive, `rails_and_sails_*` uses 3 Train + 7 Ship.
4. **Ticket discard destination:** `removed_from_game` (`europe`, `nordic_countries`, `switzerland`, `legendary_asia`) vs `bottom_of_deck` (classic and most others).
5. **Variable-value / multi-option country tickets:** `TicketSpec.value` is a single `int`, flattening Switzerland's 12 country-choice tickets (`score highest connected, penalize lowest if none`).
6. **Multi-city Tour tickets:** `rails_and_sails_world` has 8 tickets with 3–5 cities in sequence and two point values (ordered vs unordered).
7. **Dual-mode pieces, decks, and card values:** `rails_and_sails_*` needs simultaneous `train` + `ship` piece pools (with player-chosen split and mid-game exchange), a second `ship` deck with double-value cards, route `mode: "ship"`, and a split 3+3 market. `italy` needs a separate 10-card `ferry` deck (max 2 held, 2 wave icons each). `iberia` needs mixed-in Festival cards and a Ticket Draft event card.
8. **Secondary piece types & non-route pools:** `station` (Europe), `passenger_meeples` (Germany), `shared_bullet_trains` (Japan), `city_markers` (Old West), `harbors` (Rails & Sails), `bus` labeling (London).
9. **Deck / locomotive draw & mulligan rules:** Explicit `mulligan_at_locomotives: null` (currently hacked via `6 > market_size=5` on Nordic & UK), `face_up_locomotive_counts_as_one_draw` (Nordic, Switzerland), `restricted_locomotives` (Nordic: tunnels+ferries; Switzerland: tunnels only), and ferry card substitution rules (Nordic: 3-for-1; Murmansk–Lieksa: 4-for-1).
10. **Per-group `open_lanes` overrides:** `northern_lights` (triple routes allow 2 lanes at 3p while double routes stay 1 lane) and `poland` (border routes always open at all player counts while internal double routes lock at 2–3p).
11. **Endgame triggers & final turn count:** `rails_and_sails_*` takes **2** final turns after trigger (not 1); `japan` uses a dual trigger involving shared Bullet Trains.
12. **Additional endgame bonuses & scoring modules:** `asian_explorer` (most cities in 1 network, Legendary Asia), `districts` (London), `regions` (Italy), `mandala` (India), `passengers` (Germany), `shinkansen` contribution track (Japan), `country_card_decks` (Poland), `festivals` (Iberia), `province_mat` + `express_train_cards` (South Korea), `harbors` (Rails & Sails), `technology_cards` (UK), `city_ownership` / `network_expansion` / `alvin` (Old West), and `random_bonus_cards` (Northern Lights).
13. **Route modifiers beyond tunnels:** Mountain `X` extra-piece costs with +2 pts/extra train (Legendary Asia), and `Svizzera` topology cleanup in `italy.json` (currently `kind=city` instead of dead-end country leaves).

## Sources

- Days of Wonder official game pages & rules portals: `https://www.daysofwonder.com/tickettoride/`
- Ticket to Ride Wiki (Fandom): USA, Europe, Germany, Nordic Countries, Switzerland, India, Legendary Asia, United Kingdom, Old West, Poland, Japan, Italy, Iberia, South Korea, Northern Lights, Rails & Sails, Mystery Train
- Asmodee / UltraBoardGames / Order of Gamers / BoardGameQuest / Board's Eye View / Geeks Under Grace / Gamers-HQ USA 1910 Rules PDF
