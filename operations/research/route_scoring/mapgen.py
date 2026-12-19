"""Random map generator for route-scoring experiments.

Builds a roughly fair, planar map:

* cities sit in clusters ("regions"), so short routes live inside a region
  and long routes bridge regions;
* edges are added shortest-first and kept only if they cross no existing
  edge (a planar near-triangulation), then thinned to a target degree while
  keeping the graph connected;
* route lengths are assigned by rank of Euclidean distance against a target
  length distribution, so every map has the same length mix (including
  7-10) while longer drawings still mean longer routes;
* colored train-length is balanced across the deck's colors, about a third
  of routes are grey, and some short pairs get a parallel route;
* tickets join random city pairs at a moderate shortest-path distance and
  are worth that distance, like the classic ticket values.
"""
from __future__ import annotations

import csv
import heapq
import json
import math
import random
from dataclasses import dataclass, field
from pathlib import Path

ALL_COLORS = ("R", "B", "U", "G", "O", "P", "W", "Y")

# Share of distinct city pairs per length. Long routes are rare but present
# on every map, so the regression can see them.
DEFAULT_LENGTH_MIX = {1: 0.10, 2: 0.22, 3: 0.19, 4: 0.13, 5: 0.09, 6: 0.07,
                      7: 0.06, 8: 0.05, 9: 0.045, 10: 0.045}


@dataclass
class GeneratedMap:
    name: str
    cities: list[tuple[str, float, float]]
    routes: list[dict]            # city1, city2, length, color ("X" = grey)
    tickets: list[tuple[str, str, int]]
    colors: tuple[str, ...]
    meta: dict = field(default_factory=dict)

    def write_csv(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["city1", "city2", "Distance", "Color"])
            for route in self.routes:
                writer.writerow([route["city1"], route["city2"], route["length"], route["color"]])
        return path

    def to_bundle(self, deck_counts: dict[str, int], score_table: dict[int, int]) -> dict:
        """A MapBundle-shaped dict (schema_version 1) for later reuse."""
        counts: dict[tuple, int] = {}
        routes = []
        for route in self.routes:
            key = (tuple(sorted((route["city1"], route["city2"]))), route["length"])
            counts[key] = counts.get(key, 0) + 1
            rid = f"{route['city1'].replace(' ', '_')}-{route['city2'].replace(' ', '_')}-{counts[key]}"
            routes.append({"id": rid, "city1": route["city1"], "city2": route["city2"],
                           "length": route["length"], "cost": f"{route['length']}{route['color']}",
                           "tunnel": False})
        return {
            "schema_version": 1,
            "id": self.name,
            "meta": {"name": self.name, "players": {"min": 2, "max": 5},
                     "source": "generated", "verified": False},
            "rules": {
                "score_table": {str(k): v for k, v in sorted(score_table.items())},
                "pieces": {"train": 45},
                "decks": {"train": {"counts": deck_counts, "market_size": 5,
                                    "mulligan_at_locomotives": 3}},
            },
            "nodes": [{"id": name, "kind": "city", "xy": [round(x, 1), round(y, 1)]}
                      for name, x, y in self.cities],
            "routes": routes,
            "tickets": [{"id": f"t{i:02d}", "city1": a, "city2": b, "value": v}
                        for i, (a, b, v) in enumerate(self.tickets, 1)],
        }

    def write_bundle(self, path: Path, deck_counts, score_table) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_bundle(deck_counts, score_table), indent=1))
        return path


def _segments_cross(p1, p2, p3, p4) -> bool:
    """Proper intersection of segments p1p2 and p3p4 (shared endpoints don't count)."""
    if p1 in (p3, p4) or p2 in (p3, p4):
        return False

    def orient(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    d1, d2 = orient(p3, p4, p1), orient(p3, p4, p2)
    d3, d4 = orient(p1, p2, p3), orient(p1, p2, p4)
    return (d1 * d2 < 0) and (d3 * d4 < 0)


def _place_cities(rng: random.Random, n_regions: int, per_region: tuple[int, int],
                  width=100.0, height=70.0):
    centers: list[tuple[float, float]] = []
    while len(centers) < n_regions:
        c = (rng.uniform(10, width - 10), rng.uniform(8, height - 8))
        if all(math.dist(c, o) > 24 for o in centers):
            centers.append(c)
        elif rng.random() < 0.002:  # avoid pathological loops on tiny canvases
            centers = []
    points: list[tuple[float, float]] = []
    for cx, cy in centers:
        want = rng.randint(*per_region)
        tries = 0
        placed = 0
        while placed < want and tries < 500:
            tries += 1
            r = 11 * math.sqrt(rng.random())
            a = rng.uniform(0, 2 * math.pi)
            p = (cx + r * math.cos(a), cy + r * math.sin(a))
            if all(math.dist(p, o) > 4.5 for o in points):
                points.append(p)
                placed += 1
    return points


def _connected(n: int, edges: set[tuple[int, int]]) -> bool:
    adj = {i: [] for i in range(n)}
    for a, b in edges:
        adj[a].append(b)
        adj[b].append(a)
    seen = {0}
    stack = [0]
    while stack:
        for nxt in adj[stack.pop()]:
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return len(seen) == n


def _shortest_lengths(n, routes):
    adj = {i: [] for i in range(n)}
    for a, b, length in routes:
        adj[a].append((b, length))
        adj[b].append((a, length))
    out = []
    for s in range(n):
        dist = {s: 0}
        heap = [(0, s)]
        while heap:
            d, u = heapq.heappop(heap)
            if d > dist[u]:
                continue
            for v, w in adj[u]:
                if d + w < dist.get(v, 1 << 30):
                    dist[v] = d + w
                    heapq.heappush(heap, (d + w, v))
        out.append(dist)
    return out


def generate_map(seed: int, colors: tuple[str, ...] = ALL_COLORS,
                 length_mix: dict[int, float] | None = None,
                 max_length: int = 10,
                 n_regions: int = 7, per_region: tuple[int, int] = (5, 7),
                 target_degree: float = 4.2, grey_share: float = 0.33,
                 double_share: float = 0.25, n_tickets: int = 45,
                 ticket_range: tuple[int, int] = (6, 22)) -> GeneratedMap:
    rng = random.Random(seed)
    mix = {k: v for k, v in (length_mix or DEFAULT_LENGTH_MIX).items() if k <= max_length}
    total = sum(mix.values())
    mix = {k: v / total for k, v in mix.items()}

    points = _place_cities(rng, n_regions, per_region)
    n = len(points)
    names = [f"C{i:02d}" for i in range(n)]

    # Planar greedy: shortest candidate edges first, reject crossings.
    candidates = sorted(
        ((math.dist(points[a], points[b]), a, b) for a in range(n) for b in range(a + 1, n)),
    )
    edges: list[tuple[int, int]] = []
    degree = [0] * n
    for d, a, b in candidates:
        if d > 48 or degree[a] >= 7 or degree[b] >= 7:
            continue
        if any(_segments_cross(points[a], points[b], points[c], points[e]) for c, e in edges):
            continue
        edges.append((a, b))
        degree[a] += 1
        degree[b] += 1

    # Thin to the target average degree, removing random edges that keep
    # the graph connected and leave every city with at least 2 neighbours.
    edge_set = set(edges)
    target_edges = int(target_degree * n / 2)
    order = list(edges)
    rng.shuffle(order)
    for a, b in order:
        if len(edge_set) <= target_edges:
            break
        if degree[a] <= 2 or degree[b] <= 2:
            continue
        edge_set.discard((a, b))
        if _connected(n, edge_set):
            degree[a] -= 1
            degree[b] -= 1
        else:
            edge_set.add((a, b))

    # Length by distance rank against the target mix.
    pairs = sorted(edge_set, key=lambda e: math.dist(points[e[0]], points[e[1]]))
    lengths = {}
    cumulative = 0.0
    bounds = []
    for length in sorted(mix):
        cumulative += mix[length]
        bounds.append((cumulative, length))
    for rank, pair in enumerate(pairs):
        q = (rank + 0.5) / len(pairs)
        lengths[pair] = next(length for bound, length in bounds if q <= bound + 1e-9)

    # Routes: one per pair, plus parallels on some short pairs.
    raw = []
    for pair in pairs:
        raw.append(pair)
        if lengths[pair] <= 6 and rng.random() < double_share:
            raw.append(pair)
    rng.shuffle(raw)

    # Colors: ~grey_share grey per length; colored length balanced per color.
    color_load = {c: 0 for c in colors}
    routes = []
    pair_colors: dict[tuple[int, int], set[str]] = {}
    by_length: dict[int, list] = {}
    for pair in raw:
        by_length.setdefault(lengths[pair], []).append(pair)
    for length in sorted(by_length, reverse=True):  # place long routes first: biggest balance impact
        group = by_length[length]
        n_grey = round(grey_share * len(group))
        for i, pair in enumerate(group):
            used = pair_colors.setdefault(pair, set())
            if i < n_grey and "X" not in used:
                color = "X"
            else:
                options = [c for c in colors if c not in used]
                low = min(color_load[c] for c in options)
                color = rng.choice([c for c in options if color_load[c] == low])
                color_load[color] += length
            used.add(color)
            routes.append({"city1": names[pair[0]], "city2": names[pair[1]],
                           "length": length, "color": color})

    # Tickets: moderate-distance pairs, worth their shortest-path length.
    dist = _shortest_lengths(n, [(a, b, lengths[(a, b)]) for a, b in pairs])
    lo, hi = ticket_range
    pool = [(a, b, dist[a][b]) for a in range(n) for b in range(a + 1, n)
            if lo <= dist[a][b] <= hi]
    rng.shuffle(pool)
    appearances = [0] * n
    tickets = []
    for a, b, d in pool:
        if appearances[a] >= 3 or appearances[b] >= 3:
            continue
        tickets.append((names[a], names[b], d))
        appearances[a] += 1
        appearances[b] += 1
        if len(tickets) >= n_tickets:
            break

    return GeneratedMap(
        name=f"gen_{seed}",
        cities=[(names[i], points[i][0], points[i][1]) for i in range(n)],
        routes=routes,
        tickets=tickets,
        colors=tuple(colors),
        meta={"seed": seed, "pairs": len(pairs), "color_load": color_load},
    )


if __name__ == "__main__":
    from collections import Counter

    for s in range(3):
        m = generate_map(s)
        print(m.name, "cities", len(m.cities), "routes", len(m.routes), "pairs", m.meta["pairs"],
              "tickets", len(m.tickets))
        print("  lengths", dict(sorted(Counter(r["length"] for r in m.routes).items())))
        print("  grey by length", dict(sorted(Counter(r["length"] for r in m.routes if r["color"] == "X").items())))
        print("  color load", m.meta["color_load"])
        print("  ticket values", sorted(v for *_, v in m.tickets))
