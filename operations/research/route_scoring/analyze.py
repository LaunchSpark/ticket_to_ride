"""Turn sweep output into cost curves and score tables.

Inputs (from game_sweep.py / iso_sweep.py):
  results/iso.json                 isolated collection model per deck
  results/gen_sweep/*.jsonl        ExampleBot games, generated maps, all decks
  results/real_classic/*.jsonl     ExampleBot games, the 19 real maps, classic deck

Output: results/summary.json (everything the report needs).
"""
from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
RES = HERE / "results"
CLASSIC = {1: 1, 2: 2, 3: 4, 4: 7, 5: 10, 6: 15}
PUBLISHED_LONG = {7: 18, 8: 21, 9: 27, 10: 40}
LENGTHS = range(1, 11)


def load_jsonl(path: Path):
    with open(path) as handle:
        return [json.loads(line) for line in handle]


def fit_power(costs: dict[int, float], scores=CLASSIC, fixed_b: float | None = None):
    """Least squares in log space: ln S = ln a + b ln C."""
    xs = np.array([math.log(costs[L]) for L in scores])
    ys = np.array([math.log(scores[L]) for L in scores])
    if fixed_b is None:
        A = np.vstack([np.ones_like(xs), xs]).T
        (ln_a, b), *_ = np.linalg.lstsq(A, ys, rcond=None)
    else:
        b = fixed_b
        ln_a = float(np.mean(ys - b * xs))
    a = math.exp(ln_a)
    pred = {L: a * costs[L] ** b for L in scores}
    rmse = math.sqrt(sum((pred[L] - scores[L]) ** 2 for L in scores) / len(scores))
    return {"a": a, "b": float(b), "rmse": rmse}


def iso_analysis():
    iso = json.loads((RES / "iso.json").read_text())
    # Total route cost in turns = collection draw turns + the claim turn.
    cost = {d: {k: {L: v["rows"][f"{L}|{k}"]["mean"] + 1 for L in LENGTHS}
                for k in ("colored", "grey")} for d, v in iso.items()}
    free = fit_power(cost["classic"]["colored"])
    fixed = fit_power(cost["classic"]["colored"], fixed_b=2.0)
    grey_free = fit_power(cost["classic"]["grey"])
    tables = {}
    for deck, kinds in cost.items():
        tables[deck] = {
            kind: {L: fixed["a"] * kinds[kind][L] ** fixed["b"] for L in LENGTHS}
            for kind in kinds
        }
    return {"cost": cost, "fit_free": free, "fit_b2": fixed, "fit_grey_free": grey_free,
            "tables": tables,
            "decks": {d: {"p_color": v["p_color"], "p_loco": v["p_loco"], "colors": v["colors"],
                          "counts": v["deck"]} for d, v in iso.items()}}


def regression(players, kinds=("colored", "grey")):
    """draw_turns ~ 1 + sum n[L,kind].

    NOT a cost estimate: games end on a shared train clock, so each claim
    turn displaces a draw turn and the coefficients come out negative. Kept
    only to document why card_turns is used instead.
    """
    cols = [(L, k) for L in LENGTHS for k in kinds]
    X, y = [], []
    for row in players:
        counts = row["claims"]
        if any(key.split("|")[1] not in kinds for key in counts):
            continue
        X.append([1.0] + [counts.get(f"{L}|{k}", 0) for L, k in cols])
        y.append(row["draw_turns"])
    X, y = np.array(X), np.array(y, dtype=float)
    keep = [0] + [i + 1 for i, _ in enumerate(cols) if X[:, i + 1].sum() >= 25]
    Xk = X[:, keep]
    beta, *_ = np.linalg.lstsq(Xk, y, rcond=None)
    resid = y - Xk @ beta
    sigma2 = resid @ resid / max(1, len(y) - len(keep))
    cov = sigma2 * np.linalg.pinv(Xk.T @ Xk)
    se = np.sqrt(np.diag(cov))
    out = {"intercept": float(beta[0]), "n": int(len(y)), "coef": {}}
    for j, idx in enumerate(keep[1:], 1):
        L, k = cols[idx - 1]
        out["coef"][f"{L}|{k}"] = {"beta": float(beta[j]), "se": float(se[j]),
                                    "claims": int(X[:, idx].sum())}
    return out


def claim_stats(claims):
    agg = defaultdict(lambda: {"n": 0, "card_turns": 0.0, "span": 0.0, "locos": 0.0, "turn": 0.0})
    for c in claims:
        a = agg[f"{c['length']}|{c['kind']}"]
        a["n"] += 1
        a["card_turns"] += c["card_turns"]
        a["span"] += c["span"]
        a["locos"] += c["locos_used"]
        a["turn"] += c["own_turn"]
    return {k: {"n": v["n"], "card_turns": v["card_turns"] / v["n"], "span": v["span"] / v["n"],
                "locos": v["locos"] / v["n"], "own_turn": v["turn"] / v["n"]}
            for k, v in agg.items()}


def player_stats(players):
    n = len(players)
    keys = ("score", "route_points", "trains_used", "ticket_points", "ticket_penalty",
            "draw_turns", "claim_turns", "ticket_turns", "turns", "cards_drawn", "leftover")
    return {k: sum(p[k] for p in players) / n for k in keys} | {"n": n}


def generated_route_counts(deck_counts: dict[str, dict[str, int]], n_maps=40):
    """How many routes of each (length, kind) a generated map offers per deck.

    Uses each deck's real counts (including locomotives) so the generator's
    ``max_route_length`` cap matches ``game_sweep.py``.

    Docs: docs/research/route-scoring-economy.md#long-route-limits
    """
    import importlib.util

    repo = HERE.parents[2]
    runtime_src = str(repo / "services" / "native-runtime" / "src")
    if runtime_src not in sys.path:
        sys.path.insert(0, runtime_src)
    spec = importlib.util.spec_from_file_location(
        "ttr_generate_map", repo / "operations" / "tools" / "generate_map.py"
    )
    if spec is None or spec.loader is None:
        raise ImportError("Could not load operations/tools/generate_map.py")
    gen_map = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen_map)
    from ticket_to_ride.engine.state.route_economy import max_route_length

    cache: dict[tuple[tuple[str, ...], int], dict[str, float]] = {}
    out: dict[str, dict[str, float]] = {}
    for deck, counts in deck_counts.items():
        colors = tuple(c for c in gen_map.ALL_COLORS if counts.get(c, 0) > 0)
        cap = max_route_length(counts)
        cache_key = (colors, cap)
        if cache_key not in cache:
            totals: dict[str, int] = defaultdict(int)
            for g in range(n_maps):
                bundle = gen_map.generate_bundle(1000 + g, deck_counts=counts)
                for r in bundle["routes"]:
                    totals[f"{r['length']}|{'grey' if r['cost'].endswith('X') else 'colored'}"] += 1
            cache[cache_key] = {key: v / n_maps for key, v in totals.items()}
        out[deck] = dict(cache[cache_key])
    return out


def ingame_analysis():
    summary = {"by_deck": {}, "real": {}}
    gen = RES / "gen_sweep"
    if gen.exists():
        claims = load_jsonl(gen / "claims.jsonl")
        players = load_jsonl(gen / "players.jsonl")
        games = [g for g in load_jsonl(gen / "games.jsonl") if "error" not in g]
        by_deck_claims, by_deck_players, by_deck_games = defaultdict(list), defaultdict(list), defaultdict(int)
        for c in claims:
            by_deck_claims[c["deck"]].append(c)
        for p in players:
            by_deck_players[p["deck"]].append(p)
        for g in games:
            by_deck_games[g["task"]["deck"]] += 1
        iso = json.loads((RES / "iso.json").read_text())
        offered = generated_route_counts({d: v["deck"] for d, v in iso.items()})
        for deck in by_deck_players:
            stats = claim_stats(by_deck_claims[deck])
            per_map = offered[deck]
            for key, s in stats.items():
                s["claims_per_game"] = s["n"] / by_deck_games[deck]
                s["offered"] = per_map.get(key, 0)
                s["claim_rate"] = s["claims_per_game"] / per_map[key] if per_map.get(key) else None
            summary["by_deck"][deck] = {
                "games": by_deck_games[deck],
                "claims": stats,
                "players": player_stats(by_deck_players[deck]),
                "regression": regression(by_deck_players[deck]),
            }
    real = RES / "real_classic"
    if real.exists():
        claims = load_jsonl(real / "claims.jsonl")
        players = load_jsonl(real / "players.jsonl")
        summary["real"] = {
            "claims": claim_stats(claims),
            "players": player_stats(players),
            "regression": regression(players, kinds=("colored", "grey", "ferry", "tunnel")),
        }
    return summary


def main():
    iso = iso_analysis()
    ingame = ingame_analysis()
    (RES / "summary.json").write_text(json.dumps({"iso": iso, "ingame": ingame}, indent=1))

    f, b2 = iso["fit_free"], iso["fit_b2"]
    print(f"classic colored fit, free:  S = {f['a']:.3f} * C^{f['b']:.2f}  rmse {f['rmse']:.2f}")
    print(f"classic colored fit, b=2:   S = {b2['a']:.3f} * C^2      rmse {b2['rmse']:.2f}")
    print(f"(grey-only free fit: b={iso['fit_grey_free']['b']:.2f}, rmse {iso['fit_grey_free']['rmse']:.2f})")
    print("\nscore tables (colored, model S = a*C^2):")
    for deck, t in iso["tables"].items():
        print(f"  {deck:8s}", " ".join(f"{t['colored'][L]:5.1f}" for L in LENGTHS))
    for deck, d in ingame["by_deck"].items():
        reg = d["regression"]
        print(f"\n[{deck}] games {d['games']}  intercept {reg['intercept']:.1f}  n {reg['n']}")
        print("   L  kind     beta(confounded)  card_turns  claims/game  claim_rate")
        for L in LENGTHS:
            for k in ("colored", "grey"):
                key = f"{L}|{k}"
                c = reg["coef"].get(key)
                s = d["claims"].get(key)
                if not s:
                    continue
                beta = f"{c['beta']:5.2f}±{c['se']:.2f}" if c else "   -     "
                rate = f"{s['claim_rate']:.2f}" if s.get("claim_rate") is not None else "-"
                print(f"  {L:2d}  {k:8s} {beta:>12s}   {s['card_turns']:8.1f}   {s['claims_per_game']:8.2f}   {rate}")
    if ingame["real"]:
        reg = ingame["real"]["regression"]
        print("\n[real maps, classic deck] intercept", round(reg["intercept"], 1))
        for key, c in sorted(reg["coef"].items(), key=lambda kv: (int(kv[0].split('|')[0]), kv[0])):
            s = ingame["real"]["claims"].get(key, {})
            print(f"  {key:12s} beta {c['beta']:5.2f}±{c['se']:.2f}  n={c['claims']}  card_turns {s.get('card_turns', 0):.1f}")


if __name__ == "__main__":
    main()
