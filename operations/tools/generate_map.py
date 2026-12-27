"""Generate Ticket to Ride MapBundle dicts with derived score tables.

Docs: docs/research/route-scoring-economy.md#long-route-limits

Ported from ``operations/research/route_scoring/mapgen.py``. Builds a planar,
region-clustered map with distance-ranked route lengths capped by the deck's
``max_route_length``, balanced colored train-length across the deck's nonzero
colors, roughly one-third grey routes (``"X"``), parallel routes on some short
pairs, and tickets priced at shortest-path distance.
"""
from __future__ import annotations

import argparse
from collections.abc import Mapping
import heapq
import json
import math
from pathlib import Path
import random
from typing import Any

from ticket_to_ride.engine.state.route_economy import (
    DERIVED_SCORE_VERSION,
    max_route_length,
)

# Canonical route colors, default target length distribution, and classic deck.
# Docs: docs/research/route-scoring-economy.md#long-route-limits
ALL_COLORS: tuple[str, ...] = ("R", "B", "U", "G", "O", "P", "W", "Y")
DEFAULT_LENGTH_MIX: dict[int, float] = {
    1: 0.10,
    2: 0.22,
    3: 0.19,
    4: 0.13,
    5: 0.09,
    6: 0.07,
    7: 0.06,
    8: 0.05,
    9: 0.045,
    10: 0.045,
}
_CLASSIC_DECK_COUNTS: dict[str, int] = {
    "W": 12,
    "B": 12,
    "U": 12,
    "G": 12,
    "Y": 12,
    "O": 12,
    "R": 12,
    "P": 12,
    "L": 14,
}


def _segments_cross(
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    p4: tuple[float, float],
) -> bool:
    """Proper intersection of segments p1p2 and p3p4 (shared endpoints don't count)."""
    if p1 in (p3, p4) or p2 in (p3, p4):
        return False

    def orient(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    d1, d2 = orient(p3, p4, p1), orient(p3, p4, p2)
    d3, d4 = orient(p1, p2, p3), orient(p1, p2, p4)
    return (d1 * d2 < 0) and (d3 * d4 < 0)


def _place_cities(
    rng: random.Random,
    n_regions: int,
    per_region: tuple[int, int],
    width: float = 100.0,
    height: float = 70.0,
) -> list[tuple[float, float]]:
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
    adj: dict[int, list[int]] = {i: [] for i in range(n)}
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


def _shortest_lengths(n: int, routes: list[tuple[int, int, int]]) -> list[dict[int, int]]:
    adj: dict[int, list[tuple[int, int]]] = {i: [] for i in range(n)}
    for a, b, length in routes:
        adj[a].append((b, length))
        adj[b].append((a, length))
    out: list[dict[int, int]] = []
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


def _assign_lengths(
    pairs: list[tuple[int, int]],
    mix: Mapping[int, float],
) -> dict[tuple[int, int], int]:
    """Map distance-sorted edge pairs onto normalized target length weights."""
    lengths: dict[tuple[int, int], int] = {}
    cumulative = 0.0
    bounds: list[tuple[float, int]] = []
    positive_lengths = [length for length in sorted(mix) if mix[length] > 0]
    for length in positive_lengths:
        cumulative += mix[length]
        bounds.append((cumulative, length))
    for rank, pair in enumerate(pairs):
        q = (rank + 0.5) / len(pairs)
        lengths[pair] = next(length for bound, length in bounds if q <= bound + 1e-9)

    if len(pairs) >= len(positive_lengths):
        # Guarantee each allowed length appears at least once when edges allow.
        missing = [length for length in positive_lengths if length not in lengths.values()]
        for target in missing:
            counts: dict[int, int] = {}
            for length in lengths.values():
                counts[length] = counts.get(length, 0) + 1
            donor_pair = min(
                (pair for pair in pairs if counts[lengths[pair]] > 1),
                key=lambda pair: (abs(lengths[pair] - target), -counts[lengths[pair]]),
            )
            lengths[donor_pair] = target
    return lengths


def generate_bundle(
    seed: int,
    deck_counts: Mapping[str, int] | None = None,
    *,
    length_mix: Mapping[int, float] | None = None,
    n_regions: int = 7,
    per_region: tuple[int, int] = (5, 7),
    target_degree: float = 4.2,
    grey_share: float = 0.33,
    double_share: float = 0.25,
    n_tickets: int = 45,
    ticket_range: tuple[int, int] = (6, 22),
) -> dict[str, Any]:
    """Generate a validated-ready MapBundle dict using ``derived-v1`` scoring.

    Route lengths are truncated to ``max_route_length(deck_counts)`` and
    renormalized. Route colors come only from the deck's nonzero colors (plus
    ``"X"`` for grey routes).

    Docs: docs/research/route-scoring-economy.md#long-route-limits
    """
    counts = dict(_CLASSIC_DECK_COUNTS if deck_counts is None else deck_counts)
    max_length = max_route_length(counts)
    colors = tuple(c for c in ALL_COLORS if counts.get(c, 0) > 0)
    if not colors:
        raise ValueError("train deck has no valid color letters")

    source_mix = DEFAULT_LENGTH_MIX if length_mix is None else length_mix
    raw_mix = {k: v for k, v in source_mix.items() if 1 <= k <= max_length and v > 0}
    total = sum(raw_mix.values())
    if total <= 0:
        raise ValueError(
            f"length_mix has no positive weights within max_route_length={max_length}"
        )
    mix = {k: v / total for k, v in raw_mix.items()}

    rng = random.Random(seed)
    points = _place_cities(rng, n_regions, per_region)
    n = len(points)
    names = [f"C{i:02d}" for i in range(n)]

    # Planar greedy: shortest candidate edges first, reject crossings.
    candidates = sorted(
        (math.dist(points[a], points[b]), a, b)
        for a in range(n)
        for b in range(a + 1, n)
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

    # Thin to target average degree while keeping graph connected and degree >= 2.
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

    # Length by distance rank against the truncated, renormalized mix.
    pairs = sorted(edge_set, key=lambda e: math.dist(points[e[0]], points[e[1]]))
    lengths = _assign_lengths(pairs, mix)

    # Routes: one per pair, plus parallels on some short pairs.
    raw: list[tuple[int, int]] = []
    for pair in pairs:
        raw.append(pair)
        if lengths[pair] <= 6 and rng.random() < double_share:
            raw.append(pair)
    rng.shuffle(raw)

    # Colors: ~grey_share grey per length; colored length balanced per color.
    color_load = {c: 0 for c in colors}
    raw_routes: list[dict[str, Any]] = []
    pair_colors: dict[tuple[int, int], set[str]] = {}
    by_length: dict[int, list[tuple[int, int]]] = {}
    for pair in raw:
        by_length.setdefault(lengths[pair], []).append(pair)
    for length in sorted(by_length, reverse=True):
        group = by_length[length]
        n_grey = round(grey_share * len(group))
        for i, pair in enumerate(group):
            used = pair_colors.setdefault(pair, set())
            if i < n_grey and "X" not in used:
                color = "X"
            else:
                options = [c for c in colors if c not in used]
                if not options:
                    color = "X"
                else:
                    low = min(color_load[c] for c in options)
                    color = rng.choice([c for c in options if color_load[c] == low])
                    color_load[color] += length
            used.add(color)
            raw_routes.append(
                {
                    "city1": names[pair[0]],
                    "city2": names[pair[1]],
                    "length": length,
                    "color": color,
                }
            )

    pair_counts: dict[tuple[str, str], int] = {}
    routes: list[dict[str, Any]] = []
    for route in raw_routes:
        city1, city2 = route["city1"], route["city2"]
        key = tuple(sorted((city1, city2)))
        pair_counts[key] = pair_counts.get(key, 0) + 1
        rid = f"{city1.replace(' ', '_')}-{city2.replace(' ', '_')}-{pair_counts[key]}"
        routes.append(
            {
                "id": rid,
                "city1": city1,
                "city2": city2,
                "length": route["length"],
                "cost": f"{route['length']}{route['color']}",
                "tunnel": False,
            }
        )

    # Tickets: moderate-distance pairs, worth their shortest-path length.
    dist = _shortest_lengths(n, [(a, b, lengths[(a, b)]) for a, b in pairs])
    lo, hi = ticket_range
    pool = [
        (a, b, dist[a][b])
        for a in range(n)
        for b in range(a + 1, n)
        if lo <= dist[a][b] <= hi
    ]
    rng.shuffle(pool)
    appearances = [0] * n
    tickets: list[dict[str, Any]] = []
    for a, b, d in pool:
        if appearances[a] >= 3 or appearances[b] >= 3:
            continue
        tickets.append(
            {
                "id": f"t{len(tickets) + 1:03d}",
                "city1": names[a],
                "city2": names[b],
                "value": d,
            }
        )
        appearances[a] += 1
        appearances[b] += 1
        if len(tickets) >= n_tickets:
            break

    map_id = f"gen_{seed}"
    return {
        "schema_version": 1,
        "id": map_id,
        "meta": {
            "name": map_id,
            "players": {"min": 2, "max": 5},
            "source": "generated",
            "verified": False,
        },
        "rules": {
            "score_table": DERIVED_SCORE_VERSION,
            "pieces": {"train": 45},
            "decks": {
                "train": {
                    "counts": counts,
                    "market_size": 5,
                    "mulligan_at_locomotives": 3,
                }
            },
        },
        "nodes": [
            {"id": names[i], "kind": "city", "xy": [round(points[i][0], 1), round(points[i][1], 1)]}
            for i in range(n)
        ],
        "routes": routes,
        "tickets": tickets,
    }


def _parse_counts(spec: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for raw_item in spec.split(","):
        item = raw_item.strip()
        if not item:
            continue
        if "=" not in item:
            raise ValueError(f"Expected KEY=INT in --counts, got {item!r}")
        key, raw_value = item.split("=", 1)
        key = key.strip()
        value = int(raw_value.strip())
        if value < 0:
            raise ValueError(f"Negative count for {key!r}: {value}")
        counts[key] = value
    if not counts:
        raise ValueError("--counts must contain at least one KEY=INT entry")
    return counts


def main(argv: list[str] | None = None) -> None:
    """CLI entry point: write a generated MapBundle JSON file.

    Docs: docs/research/route-scoring-economy.md#long-route-limits
    """
    parser = argparse.ArgumentParser(
        description="Generate a Ticket to Ride MapBundle JSON with a derived-v1 score table."
    )
    parser.add_argument("--seed", type=int, required=True, help="PRNG seed for map generation.")
    parser.add_argument(
        "--counts",
        type=str,
        default=None,
        help="Optional train deck counts as comma-separated KEY=INT pairs (e.g. R=12,...,L=14).",
    )
    parser.add_argument("--out", type=Path, required=True, help="Output JSON bundle path.")
    args = parser.parse_args(argv)

    deck_counts = _parse_counts(args.counts) if args.counts is not None else None
    bundle = generate_bundle(args.seed, deck_counts)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
