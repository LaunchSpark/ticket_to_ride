"""Isolated collection cost for every deck config -> results/iso.json."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from collection_model import turns_to_collect
from game_sweep import DECKS

out = {}
for name, deck in DECKS.items():
    rows = {}
    for grey in (False, True):
        for L in range(1, 11):
            r = turns_to_collect(deck.counts(), L, grey, trials=3000, seed=L * 7 + grey)
            rows[f"{L}|{'grey' if grey else 'colored'}"] = {"mean": r.mean, "sd": r.sd, "p90": r.p90}
    out[name] = {"deck": deck.counts(), "p_color": deck.p_color, "p_loco": deck.p_loco,
                 "colors": deck.colors, "rows": rows}
    c = [round(rows[f'{L}|colored']['mean'], 2) for L in range(1, 11)]
    g = [round(rows[f'{L}|grey']['mean'], 2) for L in range(1, 11)]
    print(f"{name:8s} pc={deck.p_color:.3f} pl={deck.p_loco:.3f}\n   col {c}\n   gry {g}", flush=True)
Path("results").mkdir(exist_ok=True)
Path("results/iso.json").write_text(json.dumps(out, indent=1))
