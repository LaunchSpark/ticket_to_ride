"""QualifierBot mirror-match gauntlet over many maps, one JSON line per map.

    uv run python operations/research/map_structure/run_gauntlet.py --games 300
    uv run python operations/research/map_structure/run_gauntlet.py --maps classic,europe

Capabilities are enforced: a map whose rules the bot does not support is
recorded with an error instead of being played wrongly. London is skipped by
default: under the bundle's classic rules (45 pieces) its games can stall
forever (see london_check.py).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import map_eval  # noqa: E402
from ticket_to_ride.engine.state.map_bundle import available_maps  # noqa: E402

RESULTS = HERE / "results"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--maps", default=None, help="comma list (default: all but london)")
    parser.add_argument("--games", type=int, default=300)
    parser.add_argument("--out", default=str(RESULTS / "gauntlet.jsonl"))
    args = parser.parse_args()
    maps = args.maps.split(",") if args.maps else [m for m in available_maps() if m != "london"]
    out = Path(args.out)
    out.parent.mkdir(exist_ok=True)
    for name in maps:
        started = time.perf_counter()
        try:
            rec = {"map": name, "gameplay": map_eval.gauntlet_profile(name, games=args.games)}
        except Exception as exc:  # record and move on
            rec = {"map": name, "error": repr(exc), "tb": traceback.format_exc()[-1500:]}
        rec["secs"] = round(time.perf_counter() - started, 1)
        with out.open("a") as handle:
            handle.write(json.dumps(rec) + "\n")
        print(name, rec["secs"], rec.get("error"), flush=True)


if __name__ == "__main__":
    main()
