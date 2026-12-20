"""Isolated model (smart loco policy) on random deck compositions -> results/surrogate.json."""
import importlib.util
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
for _p in (str(HERE), str(REPO / "services" / "native-runtime" / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from collection_model import turns_to_collect


def _load_all_colors() -> tuple[str, ...]:
    """Load canonical card colors from operations/tools/generate_map.py.

    Docs: docs/research/route-scoring-economy.md#long-route-limits
    """
    spec = importlib.util.spec_from_file_location(
        "ttr_generate_map", REPO / "operations" / "tools" / "generate_map.py"
    )
    if spec is None or spec.loader is None:
        raise ImportError("Could not load operations/tools/generate_map.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ALL_COLORS


ALL_COLORS = _load_all_colors()


def main():
    """Generate surrogate simulation samples into results/surrogate.json.

    Docs: docs/research/route-scoring-economy.md#closed-form
    """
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


if __name__ == "__main__":
    main()
