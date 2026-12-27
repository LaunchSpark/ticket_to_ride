"""Japan: what a ticket costs in a player's own trains once Bullet Train routes are shared.

The engine treats Japan's Bullet Train (Shinkansen) routes as private grey
routes. In the real game (rulebook, Map Collection Vol. 7, 2019) a claim pays
cards but places one piece from a shared supply of 16, uses no own trains,
scores no route points, and the route is open to every player for tickets.
When the 16 pieces are gone, the remaining bullet routes are private grey
routes again.

This prices tickets in own trains under three assumptions: every route
private (what the engine plays), the 16 most useful bullet routes built
(greedy, ties broken by route id), and all 23 built (an upper bound the
rules do not allow).
"""
from __future__ import annotations

import heapq
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
BUNDLE = REPO / "operations/data/maps/japan.json"
SUPPLY = 16
# Grey routes that are NOT bullet routes: Ginza-Tokyo (rulebook Tokyo inset,
# plain grey) and Kokura-Matsuyama (fan wiki; not visible in the rulebook).
NOT_BULLET = {"Ginza-Tokyo-1", "Kokura-Matsuyama-1"}


def load():
    d = json.loads(BUNDLE.read_text())
    bullet = {r["id"] for r in d["routes"] if "X" in r["cost"] and r["id"] not in NOT_BULLET}
    assert len(bullet) == 23, len(bullet)
    return d, bullet


def own_trains(d, shared, a, b):
    """(own trains, shared bullet spaces) on the path minimising own trains."""
    adj = {}
    for r in d["routes"]:
        for u, v in ((r["city1"], r["city2"]), (r["city2"], r["city1"])):
            adj.setdefault(u, []).append((v, r["length"], r["id"] in shared))
    pq, seen = [(0, 0, a)], set()
    while pq:
        own, sh, u = heapq.heappop(pq)
        if u in seen:
            continue
        seen.add(u)
        if u == b:
            return own, sh
        for v, length, is_shared in adj.get(u, []):
            if v not in seen:
                heapq.heappush(pq, (own + (0 if is_shared else length),
                                    sh + (length if is_shared else 0), v))
    raise ValueError(f"no path {a}-{b}")


def summary(d, shared):
    tickets = [(t["city1"], t["city2"]) for t in d["tickets"]]
    paths = [own_trains(d, shared, a, b) for a, b in tickets]
    n = len(paths)
    return {
        "own_over_pieces": sum(p[0] for p in paths) / n / d["rules"]["pieces"]["train"],
        "uses_shared": sum(1 for p in paths if p[1]) / n,
        "shared_spaces": sum(p[1] for p in paths) / n,
    }


def greedy_build(d, bullet, k=SUPPLY):
    built: set[str] = set()
    while len(built) < k:
        built.add(min(sorted(bullet - built),
                      key=lambda rid: summary(d, built | {rid})["own_over_pieces"]))
    return built


def main():
    d, bullet = load()
    length = {r["id"]: r["length"] for r in d["routes"]}
    built = greedy_build(d, bullet)
    pieces = d["rules"]["pieces"]["train"]
    board = sum(length.values())
    print(f"Japan: {len(d['tickets'])} tickets, {pieces} own trains, "
          f"{len(bullet)} bullet routes ({sum(length[r] for r in bullet)} spaces)")
    print(f"{'assumption':34s} {'ticket own/pieces':>17s} {'tickets via bullets':>20s} "
          f"{'bullet spaces/ticket':>21s}")
    for name, shared in (("all private (engine today)", set()),
                         (f"{SUPPLY} most useful built", built),
                         ("all 23 built (not allowed)", bullet)):
        s = summary(d, shared)
        print(f"{name:34s} {s['own_over_pieces']:17.3f} {s['uses_shared']:20.2f} "
              f"{s['shared_spaces']:21.2f}")
    built_spaces = sum(length[r] for r in built)
    print(f"\n{SUPPLY} built: {built_spaces} spaces of cards, no own trains:")
    print("  " + ", ".join(sorted(built)))
    print(f"own-train board / (pieces x 5 players): all private {board / (pieces * 5):.2f}, "
          f"{SUPPLY} shared {(board - built_spaces) / (pieces * 5):.2f}")


if __name__ == "__main__":
    main()
