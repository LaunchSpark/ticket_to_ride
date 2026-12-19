"""Fit the opponents' card-hold time to the forced dedicated attempts."""
import json, sys, multiprocessing as mp
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from collection_model import turns_to_collect
from game_sweep import DECKS

S = json.loads(Path("results/force_summary.json").read_text())
CELLS = [(d, L) for d in DECKS for L in (4, 6, 8, 10)]

def run(args):
    d, L, H = args
    return d, L, H, turns_to_collect(DECKS[d].counts(), L, False, trials=1500, seed=L, start_hand=4, opp_hold=H).mean + 1

if __name__ == "__main__":
    holds = [0, 4, 8, 12, 16, 24]
    with mp.Pool(10) as pool:
        res = pool.map(run, [(d, L, H) for d, L in CELLS for H in holds])
    model = {(d, L, H): c for d, L, H, c in res}
    meas = {(d, L): S[f"{d}|{L}|dedicated"]["turns_km_restricted"] for d, L in CELLS}
    for H in holds:
        cells = [c for c in CELLS if c[0] != "loco0"]  # loco0 L>=8 hits the 60-turn horizon
        rel = [(model[(d, L, H)] - meas[(d, L)]) / meas[(d, L)] for d, L in cells]
        rmse = (sum(r * r for r in rel) / len(rel)) ** .5
        bias = sum(rel) / len(rel)
        l0 = [round(model[("loco0", L, H)], 1) for L in (4, 6, 8, 10)]
        print(f"hold {H:2d}: rel rmse {rmse:.3f} bias {bias:+.3f}   loco0 model {l0} vs measured {[round(meas[('loco0', L)], 1) for L in (4, 6, 8, 10)]}")
    Path("results/hold_fit.json").write_text(json.dumps({f"{d}|{L}|{H}": c for (d, L, H), c in model.items()}))
