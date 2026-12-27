"""Join results/structure.json with results/gauntlet.jsonl; Spearman rank correlations.

    uv run python operations/research/map_structure/correlate.py [gameplay_key ...]
"""
import json
import math
import sys
from pathlib import Path

import numpy as np

S = Path(__file__).resolve().parent / "results"
struct = {r["map"]: r for r in json.loads((S / "structure.json").read_text())}
games = {}
for line in (S / "gauntlet.jsonl").read_text().splitlines():
    rec = json.loads(line)
    if "gameplay" in rec:
        games[rec["map"]] = rec["gameplay"]

COLORS = "RBUGOPWY"
for m, g in games.items():
    cd = g["color_demand"]
    vals = [cd.get(c, 0) for c in COLORS if struct[m]["color_trains"][c] > 0]
    g["play_color_cv"] = float(np.std(vals) / np.mean(vals))
    g["seat_bias"] = abs(g["seat0_win_rate"] - 0.5)
    tot = sum(cd.values())
    g["play_grey_share"] = (cd.get("X", 0) + cd.get("mixed", 0)) / tot

maps = sorted(games)
print("maps with gameplay:", len(maps))


def rank(x):
    x = np.asarray(x, float)
    order = x.argsort()
    r = np.empty(len(x))
    r[order] = np.arange(len(x))
    # average ties
    for v in np.unique(x):
        idx = x == v
        r[idx] = r[idx].mean()
    return r


def spearman(a, b):
    return float(np.corrcoef(rank(a), rank(b))[0, 1])


G_KEYS = ["seat0_win_rate", "seat_bias", "margin_abs_mean", "score_mean", "score_std",
          "ticket_completion_rate", "ticket_impossible_rate", "routes_used_fraction",
          "claim_entropy", "critical_claim_fraction", "game_length_mean", "trains_left_mean",
          "play_color_cv", "play_grey_share"]
S_KEYS = [k for k, v in struct[maps[0]].items()
          if isinstance(v, (int, float)) and not isinstance(v, bool)
          and all(isinstance(struct[m].get(k), (int, float)) and math.isfinite(struct[m][k]) for m in maps)]

print("\nGAMEPLAY TABLE")
print("map".ljust(16) + "".join(k[:9].rjust(10) for k in G_KEYS))
for m in maps:
    print(m[:15].ljust(16) + "".join(f"{games[m][k]:10.3f}" for k in G_KEYS))

print("\nSTRONGEST STRUCTURE -> GAMEPLAY RANK CORRELATIONS (|rho| >= 0.5, n=%d)" % len(maps))
rows = []
for gk in G_KEYS:
    y = [games[m][gk] for m in maps]
    for sk in S_KEYS:
        x = [struct[m][sk] for m in maps]
        if np.std(x) == 0:
            continue
        rho = spearman(x, y)
        rows.append((abs(rho), gk, sk, rho))
rows.sort(reverse=True)
for a, gk, sk, rho in rows:
    if a >= 0.5:
        print(f"  {gk:24s} ~ {sk:30s} rho={rho:+.2f}")

json.dump({"games": games}, open(S / "gameplay_merged.json", "w"), indent=1)
if len(sys.argv) > 1:
    for gk in sys.argv[1:]:
        print(gk, sorted(((round(games[m][gk], 3), m) for m in maps)))
