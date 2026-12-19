"""Isolated model (smart loco policy) on random deck compositions -> results/surrogate.json."""
import json, random, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from collection_model import turns_to_collect
from mapgen import ALL_COLORS

rng = random.Random(42)
rows = []
for i in range(44):
    k = rng.randint(4, 8); n = rng.randint(6, 24); l = rng.choice([0, 2, 4, 6, 8, 10, 14, 18, 24, 30, 40])
    if n + l < 10:
        continue
    counts = {c: n for c in ALL_COLORS[:k]} | {"L": l}
    for grey in (False, True):
        for L in range(1, 11):
            r = turns_to_collect(counts, L, grey, trials=1200, seed=i * 100 + L)
            rows.append({"k": k, "n": n, "l": l, "L": L, "grey": grey, "draw": r.mean})
    print(i, k, n, l, [round(x["draw"], 1) for x in rows[-20:-10]], flush=True)
Path("results/surrogate.json").write_text(json.dumps(rows))
