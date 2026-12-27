# Map structure vs balance

> Write-up: [docs/research/map-design-invariants.md](../../../docs/research/map-design-invariants.md).
> Builds on [route_scoring/](../route_scoring/README.md) (the turn-cost model `C(L, deck)`).

What do the published maps have in common, and which structural traits
predict how a map plays? Every route, tunnel and ferry is priced in one
currency: expected turns to collect and claim it.

```
uv run python operations/research/map_structure/map_structure.py      # structure -> results/structure.json
uv run python operations/research/map_structure/run_gauntlet.py       # 300-game self-play per map
uv run python operations/research/map_structure/correlate.py          # structure x gameplay, Spearman
uv run python operations/research/map_structure/tunnel_ablation.py    # tunnels on vs off
uv run python operations/research/map_structure/london_check.py       # London stall + real rules
uv run python operations/research/map_structure/mech_cost.py          # tunnel / ferry cost tables
uv run python operations/research/map_structure/japan_bullet.py       # Japan tickets with shared bullet routes
```

Results land in `results/` (gitignored). `mech_cost.py` caches its Monte
Carlo cells in `results/mech_cache.json`; delete it after changing the model.

## Files

| file | what |
|---|---|
| `map_structure.py` | numpy-only metrics per bundle: topology (degree, clustering, cycle rank, bridges), spectra (eigenvector centrality, PageRank, normalized Fiedler value and cut), length-weighted betweenness, ticket geometry (shortest-path load per edge, blocking detours), color balance (per color, per length, per ticket corridor), and the turn-cost economy |
| `mech_cost.py` | extends `route_scoring/collection_model.py` with ferries (k locomotives required) and tunnels (reveal, surcharge, abort and retry, best spare-card buffer); also converts a cost into equivalent plain trains |
| `run_gauntlet.py` | `map_eval.gauntlet_profile` over all maps with capabilities enforced |
| `correlate.py` | joins structure and gameplay, prints rank correlations |
| `tunnel_ablation.py` | same map, tunnel module on vs off, plus surcharge pay/abort counts |
| `london_check.py` | stall scan of the shipped London bundle (it stalled under classic rules); gauntlet on a reference copy with the rulebook's rules |
| `japan_bullet.py` | Japan's ticket cost in own trains when Bullet Train routes are shared, as the rulebook has it (the engine plays them as private) |

## Caveats

* Measured on bundles with audited per-map rules (pieces, decks, ticket
  deals, bonuses; `dc7a32d`). Mechanics the audit lists as unmodelled
  ([map-data-audit.md](../../../docs/research/map-data-audit.md), "Schema
  Gaps") are not in the numbers. Results from the classic-rules era are
  summarized in the write-up.
* Gameplay is a QualifierBot mirror match: it isolates the map, but says
  nothing about skill expression, and the bot's preferences shape claim
  patterns.
* 19 maps and ~1,000 structure x gameplay pairs: trust |rho| >= 0.7 with a
  mechanism, not the long tail.
