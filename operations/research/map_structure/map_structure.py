"""Structural, spectral, color and scoring-economy metrics for every map bundle.

numpy only. Reads operations/data/maps/*.json, writes results/structure.json.

    uv run python operations/research/map_structure/map_structure.py
"""
from __future__ import annotations

import heapq
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "operations/research/route_scoring"))
from score_model import A as SCORE_A, B as SCORE_B, CLASSIC_COUNTS, route_cost, score_table  # noqa: E402
sys.path.insert(0, str(Path(__file__).parent))
from mech_cost import equivalent_trains, mech_cost  # noqa: E402

COLORS = ("R", "B", "U", "G", "O", "P", "W", "Y")
OUT = Path(__file__).resolve().parent / "results" / "structure.json"
DERIVED = score_table(CLASSIC_COUNTS, 10)
C_COLORED = {L: route_cost(CLASSIC_COUNTS, L, "colored") for L in range(1, 11)}
C_GREY = {L: route_cost(CLASSIC_COUNTS, L, "grey") for L in range(1, 11)}


def gini(values):
    v = np.sort(np.asarray(values, float))
    n, s = len(v), v.sum()
    if n == 0 or s == 0:
        return 0.0
    return float((2 * np.sum((np.arange(n) + 1) * v)) / (n * s) - (n + 1) / n)


def cv(values):
    v = np.asarray(values, float)
    return float(v.std() / v.mean()) if v.mean() else 0.0


def norm_entropy(counts):
    c = np.asarray([x for x in counts if x > 0], float)
    if len(c) <= 1:
        return 0.0
    p = c / c.sum()
    return float(-(p * np.log(p)).sum() / math.log(len(counts)))


def parse_cost(spec):
    out = []
    for term in spec.split("+"):
        m = re.fullmatch(r"(\d+)([A-Z])", term)
        out.append((int(m.group(1)), m.group(2)))
    return out


def route_kind(spec):
    """(main color or 'X', locomotives required)."""
    parts = parse_cost(spec)
    locos = sum(n for n, c in parts if c == "L")
    colors = [c for n, c in parts if c not in ("L",)]
    main = colors[0] if colors else "L"
    return main, locos


class Map:
    def __init__(self, path):
        d = json.loads(Path(path).read_text())
        self.id = d["id"]
        self.rules = d["rules"]
        self.nodes = [n["id"] for n in d["nodes"]]
        self.country = defaultdict(list)
        for n in d["nodes"]:
            if n["kind"] == "country":
                self.country[n["country"]].append(n["id"])
        self.idx = {n: i for i, n in enumerate(self.nodes)}
        self.routes = []
        for r in d["routes"]:
            color, locos = route_kind(r["cost"])
            self.routes.append(dict(a=r["city1"], b=r["city2"], L=r["length"], color=color,
                                    locos=locos, tunnel=r["tunnel"], cost=r["cost"]))
        # simple graph: unordered pair -> lanes
        self.pairs = defaultdict(list)
        for r in self.routes:
            self.pairs[frozenset((r["a"], r["b"]))].append(r)
        self.edges = list(self.pairs)
        self.adj = defaultdict(dict)  # node -> nbr -> length (min lane)
        for e, lanes in self.pairs.items():
            a, b = tuple(e)
            w = min(r["L"] for r in lanes)
            self.adj[a][b] = w
            self.adj[b][a] = w
        self.deck = self.rules["decks"]["train"]["counts"]
        self.pieces = self.rules["pieces"]["train"]
        tunnels = (self.rules.get("modules") or {}).get("tunnels")
        self.tunnels_on = tunnels is not None
        self.reveal = (tunnels or {}).get("reveal", 3)
        for r in self.routes:
            grey = r["color"] in ("X", "L")
            r["tunnel"] = r["tunnel"] and self.tunnels_on  # the flag only bites when the module is on
            r["C"] = mech_cost(self.deck, r["L"], grey, ferry=r["locos"], tunnel=r["tunnel"], reveal=self.reveal)
            r["C_plain"] = mech_cost(self.deck, r["L"], grey)
            r["eqL"] = equivalent_trains(self.deck, r["C"])
            r["fair"] = SCORE_A * r["L"] * r["C"] + SCORE_B
        self.tickets = [dict(t, city1=self._ep(t["city1"]), city2=self._ep(t["city2"])) for t in d["tickets"]]
        st = {int(k): v for k, v in self.rules["score_table"].items()}
        self.points = {L: st.get(L, DERIVED[L]) for L in range(1, 11)}

    @staticmethod
    def _ep(x):
        return x["country"] if isinstance(x, dict) else x

    def endpoints(self, name):
        return self.country.get(name) or [name]

    # ---------------- shortest paths
    def dijkstra(self, sources, removed=frozenset()):
        dist = {s: 0 for s in sources}
        sigma = {s: 1 for s in sources}
        pq = [(0, s) for s in sources]
        order = []
        seen = set()
        while pq:
            d, u = heapq.heappop(pq)
            if u in seen:
                continue
            seen.add(u)
            order.append(u)
            for v, w in self.adj[u].items():
                if frozenset((u, v)) in removed:
                    continue
                nd = d + w
                if v not in dist or nd < dist[v]:
                    dist[v] = nd
                    sigma[v] = sigma[u]
                    heapq.heappush(pq, (nd, v))
                elif nd == dist[v]:
                    sigma[v] += sigma[u]
        return dist, sigma, order

    def ticket_geometry(self, t, removed=frozenset()):
        A, B = self.endpoints(t["city1"]), self.endpoints(t["city2"])
        ds, ss, _ = self.dijkstra(A, removed)
        dt, st, _ = self.dijkstra(B, removed)
        D = min((ds.get(b, math.inf) for b in B), default=math.inf)
        return D, ds, ss, dt, st

    def ticket_edge_share(self, t):
        """Fraction of shortest paths (by trains) of a ticket through each edge."""
        D, ds, ss, dt, st = self.ticket_geometry(t)
        total = sum(ss[b] for b in self.endpoints(t["city2"]) if ds.get(b) == D)
        shares = {}
        for e in self.edges:
            u, v = tuple(e)
            w = self.adj[u][v]
            for x, y in ((u, v), (v, u)):
                if x in ds and y in dt and ds[x] + w + dt[y] == D:
                    shares[e] = shares.get(e, 0) + ss[x] * st[y] / total
        return D, shares

    def one_shortest_path(self, t):
        D, ds, ss, dt, st = self.ticket_geometry(t)
        # walk from the nearest endpoint in A greedily along tight edges
        A = self.endpoints(t["city1"])
        cur = min(A, key=lambda a: dt.get(a, math.inf))
        path = []
        while dt[cur] > 0:
            for v, w in sorted(self.adj[cur].items()):
                if v in dt and dt[v] + w == dt[cur]:
                    path.append(frozenset((cur, v)))
                    cur = v
                    break
        return D, path


def connected(nodes, adj, removed_node=None, removed_edge=None):
    nodes = [n for n in nodes if n != removed_node]
    if not nodes:
        return True
    seen = {nodes[0]}
    stack = [nodes[0]]
    while stack:
        u = stack.pop()
        for v in adj[u]:
            if v == removed_node or v in seen:
                continue
            if removed_edge and frozenset((u, v)) == removed_edge:
                continue
            seen.add(v)
            stack.append(v)
    return len(seen) == len(nodes)


def brandes_weighted(m):
    nodes = m.nodes
    cb = {v: 0.0 for v in nodes}
    eb = {e: 0.0 for e in m.edges}
    for s in nodes:
        dist, sigma, order = m.dijkstra([s])
        pred = defaultdict(list)
        for v in order:
            for u, w in m.adj[v].items():
                if u in dist and dist[u] + w == dist[v]:
                    pred[v].append(u)
        delta = defaultdict(float)
        for w_ in reversed(order):
            for v in pred[w_]:
                c = sigma[v] / sigma[w_] * (1 + delta[w_])
                eb[frozenset((v, w_))] += c
                delta[v] += c
            if w_ != s:
                cb[w_] += delta[w_]
    n = len(nodes)
    norm = (n - 1) * (n - 2)
    return {k: v / norm for k, v in cb.items()}, {k: v / 2 for k, v in eb.items()}


def analyze(path):
    m = Map(path)
    n = len(m.nodes)
    I = m.idx
    A = np.zeros((n, n))
    for e, lanes in m.pairs.items():
        a, b = tuple(e)
        A[I[a], I[b]] = A[I[b], I[a]] = 1
    deg = A.sum(1)
    res = {"map": m.id, "nodes": n, "routes": len(m.routes), "city_pairs": len(m.edges),
           "tickets": len(m.tickets)}

    # ---------- topology
    res["double_fraction"] = sum(len(l) > 1 for l in m.pairs.values()) / len(m.edges)
    res["degree_mean"] = float(deg.mean())
    res["degree_cv"] = cv(deg)
    res["leaf_fraction"] = float((deg == 1).mean())
    res["cycle_rank_per_node"] = (len(m.edges) - n + 1) / n
    tri = np.trace(A @ A @ A) / 6
    triples = (deg * (deg - 1) / 2).sum()
    res["clustering"] = float(3 * tri / triples)

    # eigenvector centrality (leading eigvec of A)
    w, V = np.linalg.eigh(A)
    v = np.abs(V[:, -1])
    v /= np.linalg.norm(v)
    res["eig_ipr"] = float((v ** 4).sum() * n)  # 1 = perfectly spread, n = one node
    evc = v / v.max()
    res["eig_gini"] = gini(evc)
    res["eig_top5_share"] = float(np.sort(v ** 2)[-5:].sum())
    res["eig_top"] = [m.nodes[i] for i in np.argsort(-v)[:3]]
    res["spectral_radius_over_deg"] = float(w[-1] / deg.mean())

    # PageRank
    P = A / deg[:, None]
    pr = np.ones(n) / n
    for _ in range(200):
        pr = 0.15 / n + 0.85 * P.T @ pr
    res["pagerank_gini"] = gini(pr)
    res["pagerank_max_x_n"] = float(pr.max() * n)
    res["pagerank_top"] = [m.nodes[i] for i in np.argsort(-pr)[:3]]

    # Laplacian spectra
    L = np.diag(deg) - A
    Dm = np.diag(1 / np.sqrt(deg))
    Ln = Dm @ L @ Dm
    lw, lv = np.linalg.eigh(Ln)
    res["fiedler_norm"] = float(lw[1])
    f = Dm @ lv[:, 1]
    side = f > np.median(f)
    cut = sum(1 for e in m.edges if side[I[tuple(e)[0]]] != side[I[tuple(e)[1]]])
    vol = min(deg[side].sum(), deg[~side].sum())
    res["fiedler_cut_edges"] = cut
    res["fiedler_conductance"] = float(cut / vol)

    # bridges & articulation points
    res["bridges"] = sum(1 for e in m.edges if not connected(m.nodes, m.adj, removed_edge=e))
    res["articulation_points"] = sum(1 for v_ in m.nodes if not connected(m.nodes, m.adj, removed_node=v_))
    # degree assortativity
    xs, ys = [], []
    for e in m.edges:
        a, b = tuple(e)
        xs += [deg[I[a]], deg[I[b]]]
        ys += [deg[I[b]], deg[I[a]]]
    res["assortativity"] = float(np.corrcoef(xs, ys)[0, 1])

    # weighted distances / betweenness
    allD = []
    for s in m.nodes:
        dist, _, _ = m.dijkstra([s])
        allD += [d for t_, d in dist.items() if t_ != s]
    res["mean_train_distance"] = float(np.mean(allD))
    res["diameter_trains"] = float(np.max(allD))
    nb, eb = brandes_weighted(m)
    res["node_betw_gini"] = gini(list(nb.values()))
    res["node_betw_max"] = float(max(nb.values()))
    res["edge_betw_gini"] = gini(list(eb.values()))

    # ---------- tickets on the empty board
    load = defaultdict(float)
    tdist, tval = [], []
    endpoints = Counter()
    detours, vuln, multi = [], [], 0
    t_turns, t_rpts, t_trains_path = [], [], []
    for t in m.tickets:
        D, shares = m.ticket_edge_share(t)
        for e, s in shares.items():
            load[e] += s
        tdist.append(D)
        tval.append(t["value"])
        endpoints[t["city1"]] += 1
        endpoints[t["city2"]] += 1
        D1, path = m.one_shortest_path(t)
        # blocking: remove each path edge (whole city pair) and re-route
        worst = 1.0
        for e in path:
            D2 = m.ticket_geometry(t, removed=frozenset([e]))[0]
            worst = max(worst, D2 / D1)
        vuln.append(worst)
        multi += worst == 1.0
        # scoring economy of the shortest path, classic deck
        turns = pts = 0.0
        for e in path:
            lanes = m.pairs[e]
            r = min(lanes, key=lambda r: r["C"])
            turns += r["C"]
            pts += m.points[r["L"]]
        t_turns.append(turns)
        t_rpts.append(pts)
        t_trains_path.append(D1)
    tdist = np.array(tdist, float)
    tval = np.array(tval, float)
    vpt = tval / tdist
    res["ticket_value_mean"] = float(tval.mean())
    res["ticket_dist_mean"] = float(tdist.mean())
    res["ticket_dist_over_pieces"] = float(tdist.mean() / m.pieces)
    res["ticket_value_per_train"] = float(vpt.mean())
    res["ticket_vpt_cv"] = cv(vpt)  # pricing consistency
    res["ticket_value_dist_r"] = float(np.corrcoef(tval, tdist)[0, 1])
    res["ticket_long_fraction"] = float((tdist >= 15).mean())
    res["ticket_endpoint_gini"] = gini([endpoints.get(c, 0) for c in m.nodes])
    res["ticket_city_coverage"] = float(np.mean([endpoints.get(c, 0) > 0 for c in m.nodes]))
    res["ticket_top_city_share"] = endpoints.most_common(1)[0][1] / len(m.tickets)
    loads = np.array([load.get(e, 0) for e in m.edges])
    res["ticket_load_gini"] = gini(loads)
    res["ticket_load_max_share"] = float(loads.max() / len(m.tickets))
    res["ticket_load_unused_edges"] = float((loads == 0).mean())
    res["ticket_load_top"] = ["-".join(sorted(m.edges[i])) for i in np.argsort(-loads)[:3]]
    fin = [x for x in vuln if math.isfinite(x)]
    res["ticket_cuttable_fraction"] = 1 - len(fin) / len(vuln)
    res["ticket_block_detour_mean"] = float(np.mean(fin))
    res["ticket_block_detour_p90"] = float(np.percentile(fin, 90))
    res["ticket_unblockable_fraction"] = multi / len(m.tickets)
    tt = np.array(t_turns)
    res["ticket_turns_mean"] = float(tt.mean())
    res["ticket_bonus_per_turn"] = float(np.mean(tval / tt))
    res["ticket_total_per_turn"] = float(np.mean((tval + np.array(t_rpts)) / tt))

    # ---------- route economy (classic deck, research cost model)
    lengths = np.array([r["L"] for r in m.routes])
    total_trains = lengths.sum()
    res["trains_on_board"] = int(total_trains)
    res["board_over_2p_supply"] = float(total_trains / (2 * m.pieces))
    res["pieces"] = m.pieces
    res["length_mean"] = float(lengths.mean())
    res["length_cv"] = cv(lengths)
    res["long_route_train_share"] = float(lengths[lengths >= 5].sum() / total_trains)
    res["max_length"] = int(lengths.max())
    # best pure-route player: claim best points/train routes with 45 trains (knapsack-ish greedy)
    by_ppt = sorted(m.routes, key=lambda r: -m.points[r["L"]] / r["L"])
    left, pts, turns = m.pieces, 0, 0.0
    for r in by_ppt:
        if r["L"] <= left:
            left -= r["L"]
            pts += m.points[r["L"]]
            turns += r["C"]
    res["route_only_points_pieces"] = pts
    res["route_only_points_per_turn"] = pts / turns
    pp_turn = [m.points[r["L"]] / r["C"] for r in m.routes]
    mech = [r for r in m.routes if r["tunnel"] or r["locos"]]
    res["mech_routes"] = len(mech)
    res["mech_extra_turns_total"] = float(sum(r["C"] - r["C_plain"] for r in mech))
    res["mech_extra_trains_equiv"] = float(sum(r["eqL"] - equivalent_trains(m.deck, r["C_plain"]) for r in mech))
    if mech:
        res["mech_ppt_vs_plain"] = float(np.mean([r["C_plain"] / r["C"] for r in mech]))
        res["mech_underpay_points"] = float(np.mean([r["fair"] - m.points[r["L"]] for r in mech]))
    else:
        res["mech_ppt_vs_plain"] = 1.0
        res["mech_underpay_points"] = 0.0
    res["printed_vs_fair_points_mean"] = float(np.mean([m.points[r["L"]] - r["fair"] for r in m.routes]))
    res["route_points_per_turn_mean"] = float(np.mean(pp_turn))
    res["ticket_vs_route_per_turn"] = res["ticket_total_per_turn"] / res["route_points_per_turn_mean"]

    # ---------- colors
    col_trains = Counter()
    col_len = defaultdict(Counter)
    col_turns = Counter()
    grey_by_len = defaultdict(lambda: [0, 0])
    loco_need = 0
    col_load = Counter()
    for r in m.routes:
        loco_need += r["locos"]
        res.setdefault("loco_required_over_supply", 0)
        res["loco_required_over_supply"] += r["locos"] / m.deck.get("L", 1)
        grey_by_len[r["L"]][1] += 1
        if r["color"] == "X" or r["color"] == "L":
            grey_by_len[r["L"]][0] += 1
            continue
        col_trains[r["color"]] += r["L"] - r["locos"]
        col_len[r["color"]][r["L"]] += 1
        col_turns[r["color"]] += r["C"]
    for e, lanes in m.pairs.items():
        cs = [r["color"] for r in lanes if r["color"] in COLORS]
        for c in cs:
            col_load[c] += load.get(e, 0) / len(lanes)
    ct = np.array([col_trains[c] for c in COLORS], float)
    res["grey_train_share"] = float(sum(r["L"] for r in m.routes if r["color"] in ("X", "L")) / total_trains)
    res["color_trains_cv"] = cv(ct)
    res["color_trains_minmax"] = float(ct.min() / ct.max())
    res["color_trains_per_card"] = float(ct.mean() / 12)
    res["color_turns_cv"] = cv([col_turns[c] for c in COLORS])
    res["color_ticketload_cv"] = cv([col_load[c] for c in COLORS])
    res["color_ticketload_top"] = max(COLORS, key=lambda c: col_load[c])
    res["loco_required"] = loco_need
    res["ferry_routes"] = sum(r["locos"] > 0 for r in m.routes)
    res["tunnel_routes"] = sum(r["tunnel"] for r in m.routes)
    # color x length independence (Cramér's V on colored routes)
    Ls = sorted({L for c in COLORS for L in col_len[c]})
    M = np.array([[col_len[c][L] for L in Ls] for c in COLORS], float)
    M = M[:, M.sum(0) > 0]
    E = M.sum(1, keepdims=True) * M.sum(0, keepdims=True) / M.sum()
    chi2 = ((M - E) ** 2 / np.where(E > 0, E, 1)).sum()
    res["color_length_cramers_v"] = float(math.sqrt(chi2 / (M.sum() * (min(M.shape) - 1))))
    # long routes per color: does every color own some long routes?
    long_per_color = [sum(v for L, v in col_len[c].items() if L >= 4) for c in COLORS]
    res["colors_with_long_route"] = int(sum(x > 0 for x in long_per_color))
    res["long_route_color_cv"] = cv(long_per_color) if sum(long_per_color) else 0.0
    # per-length color entropy (are all colors present at each length?)
    ent = []
    for L in Ls:
        counts = [col_len[c][L] for c in COLORS]
        if sum(counts) >= 8:
            ent.append(norm_entropy(counts))
    res["per_length_color_entropy"] = float(np.mean(ent)) if ent else None
    # parallel lane color pairing
    dbl = [lanes for lanes in m.pairs.values() if len(lanes) > 1]
    same = sum(len({r["color"] for r in l}) < len(l) and "X" not in {r["color"] for r in l} for l in dbl)
    res["double_same_color"] = same
    res["double_with_grey"] = float(np.mean([any(r["color"] == "X" for r in l) for l in dbl])) if dbl else 0.0
    # local color variety at each city: distinct colors / incident colored lanes
    var = []
    for c in m.nodes:
        inc = [r["color"] for r in m.routes if c in (r["a"], r["b"]) and r["color"] in COLORS]
        if len(inc) >= 2:
            var.append(len(set(inc)) / len(inc))
    res["city_color_variety"] = float(np.mean(var))
    res["grey_by_length"] = {L: round(g / t, 3) for L, (g, t) in sorted(grey_by_len.items())}
    res["color_length_matrix"] = {c: dict(col_len[c]) for c in COLORS}
    res["color_trains"] = {c: col_trains[c] for c in COLORS}
    res["length_hist"] = dict(sorted(Counter(lengths.tolist()).items()))
    return res


if __name__ == "__main__":
    out = [analyze(p) for p in sorted((REPO / "operations/data/maps").glob("*.json"))]
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1, default=str))
    keys = [k for k, v in out[0].items() if isinstance(v, (int, float)) and not isinstance(v, bool)]
    print("map".ljust(28) + " ".join(k[:10].rjust(10) for k in keys[:0]))
    for k in keys:
        vals = [r[k] for r in out]
        print(f"{k:28s} " + " ".join(f"{v:7.3g}" for v in vals))
    print("maps:", [r["map"][:6] for r in out])
