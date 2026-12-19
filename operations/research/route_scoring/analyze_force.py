"""Summarize forced-route attempts (results/force/attempts.jsonl).

For each (deck, length, mode): attempt outcomes, and turns-to-claim as a
restricted mean from the empirical survival curve so blocked/unfinished
attempts count as "still not claimed at turn t" instead of vanishing.
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import numpy as np

RES = Path(__file__).resolve().parent / "results"


def km_restricted_mean(times, events, horizon):
    """Kaplan-Meier restricted mean time-to-claim up to `horizon` turns.

    times: claim turn, or the last observed own turn for censored attempts.
    events: 1 = claimed, 0 = censored (blocked / unfinished).
    """
    order = np.argsort(times)
    times, events = np.asarray(times)[order], np.asarray(events)[order]
    surv, t_prev, area, at_risk = 1.0, 0.0, 0.0, len(times)
    for t, e in zip(times, events):
        t = min(t, horizon)
        area += surv * (t - t_prev)
        t_prev = t
        if e:
            surv *= 1 - 1 / at_risk
        at_risk -= 1
    area += surv * (horizon - t_prev)
    return area, surv


def main():
    rows = [json.loads(l) for l in open(RES / "force" / "attempts.jsonl")]
    rows = [r for r in rows if "error" not in r]
    iso4 = json.loads((RES / "iso_start4.json").read_text())
    groups = defaultdict(list)
    for r in rows:
        groups[(r["deck"], r["length"], r["mode"])].append(r)
    summary = {}
    for (deck, L, mode), g in sorted(groups.items()):
        claimed = [r for r in g if r["outcome"] == "claimed"]
        times = [r["claim_turn"] if r["outcome"] == "claimed" else r["own_turns_total"] for r in g]
        events = [r["outcome"] == "claimed" for r in g]
        rmean, never = km_restricted_mean(times, events, horizon=60)
        summary[f"{deck}|{L}|{mode}"] = {
            "n": len(g),
            "claimed": len(claimed) / len(g),
            "blocked": sum(r["outcome"] == "blocked" for r in g) / len(g),
            "unfinished": sum(r["outcome"] == "unfinished" for r in g) / len(g),
            "turns_mean_claimed": float(np.mean([r["claim_turn"] for r in claimed])) if claimed else None,
            "turns_median_claimed": float(np.median([r["claim_turn"] for r in claimed])) if claimed else None,
            "turns_km_restricted": rmean,
            "locos_used": float(np.mean([r["locos_used"] for r in claimed])) if claimed else None,
            "card_turns": float(np.mean([r["card_turns"] for r in claimed])) if claimed else None,
            "other_claims_before": float(np.mean([r["other_claims_before"] for r in claimed])) if claimed else None,
            "score_gap": float(np.mean([r["score_forced"] - r["score_opponents"] for r in g])),
            "model_C_start4": iso4[deck][str(L)],
        }
    (RES / "force_summary.json").write_text(json.dumps(summary, indent=1))

    print("deck     L  mode       n  claimed blocked unfin | turns: mean  KM   model | locos  card-turns  score gap")
    for key, s in summary.items():
        deck, L, mode = key.split("|")
        tm = f"{s['turns_mean_claimed']:5.1f}" if s["turns_mean_claimed"] else "   - "
        lc = f"{s['locos_used']:4.1f}" if s["locos_used"] is not None else "  - "
        ct = f"{s['card_turns']:6.1f}" if s["card_turns"] is not None else "    - "
        print(f"{deck:8s} {L:>2s} {mode:9s} {s['n']:4d}  {s['claimed']:5.0%}  {s['blocked']:5.0%}  {s['unfinished']:5.0%} |"
              f"  {tm} {s['turns_km_restricted']:5.1f} {s['model_C_start4']:5.1f} | {lc}  {ct}   {s['score_gap']:+6.1f}")


if __name__ == "__main__":
    main()
