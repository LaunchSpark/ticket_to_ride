"""Docs: docs/research/route-scoring-economy.md

Closed-form route collection cost and derived route score table.

Computes expected turns to collect and claim a route from a train deck's
composition (``counts`` mapping color letters plus ``"L"`` to card counts),
and converts colored route costs into an integer score table.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

RouteKind = Literal["colored", "grey"]

# Derived score-table identifier and default upper length.
# Docs: docs/research/route-scoring-economy.md#score-formula
DERIVED_SCORE_VERSION = "derived-v1"
MAX_DERIVED_LENGTH = 10

# Score formula parameters: points(L) = round(SCORE_A * L * C(L) + SCORE_B).
# Docs: docs/research/route-scoring-economy.md#score-formula
SCORE_A = 0.2737
SCORE_B = 0.251

# In-game correction for locomotive-poor decks.
# Docs: docs/research/route-scoring-economy.md#in-game-correction
GAME_K = 0.215
GAME_PL0 = 0.17

# Closed-form collection model coefficients fitted to 57 deck compositions.
# Docs: docs/research/route-scoring-economy.md#closed-form
DEPLETION_RHO = 0.30
_SURROGATE: dict[RouteKind, dict[str, tuple[float, float, float, float]]] = {
    "colored": {
        "r": (0.102, 3.314, 2.776, -2.385),
        "off": (-0.293, 0.390, 0.016, 2.139),
    },
    "grey": {
        "r": (0.132, 3.217, 2.848, -2.830),
        "off": (-2.065, 3.800, 4.655, -4.889),
    },
}
_GAMMA: dict[RouteKind, float] = {"colored": 0.020, "grey": 0.045}

# Long-route limit for locomotive-poor decks.
# Docs: docs/research/route-scoring-economy.md#long-route-limits
LOW_LOCO_SHARE = 0.04
LOW_LOCO_MAX_LENGTH = 7


def _deck_shape(counts: Mapping[str, int]) -> tuple[float, float, float, int, int]:
    for n in counts.values():
        if isinstance(n, bool) or not isinstance(n, int) or n < 0:
            raise ValueError("train deck counts must be non-negative integers")
    colors = [n for c, n in counts.items() if c != "L" and n > 0]
    if not colors:
        raise ValueError("train deck has no colored cards")
    locos = counts.get("L", 0)
    total = sum(colors) + locos
    mean_color = sum(colors) / len(colors)
    return mean_color / total, locos / total, mean_color, locos, min(colors)


def useful_rate(counts: Mapping[str, int], kind: RouteKind = "colored") -> float:
    """Expected useful cards per draw turn when chasing one route.

    Docs: docs/research/route-scoring-economy.md#closed-form
    """
    pc, pl, _, _, _ = _deck_shape(counts)
    r0, r1, r2, r3 = _SURROGATE[kind]["r"]
    return r0 + r1 * pc + r2 * pl + r3 * pl * pl


def isolated_route_cost(
    counts: Mapping[str, int],
    length: int,
    kind: RouteKind = "colored",
) -> float:
    """Expected turns to collect and claim one route in isolation (claim turn included).

    Docs: docs/research/route-scoring-economy.md#closed-form
    """
    pc, pl, mean_color, locos, _ = _deck_shape(counts)
    features = (1.0, pc, pl, pl * pl)
    rate = sum(a * b for a, b in zip(_SURROGATE[kind]["r"], features))
    offset = sum(a * b for a, b in zip(_SURROGATE[kind]["off"], features))
    depletion = max(0.0, length - DEPLETION_RHO * (mean_color + locos))
    draws = max(1.0, (length + offset) / rate) + _GAMMA[kind] * depletion * depletion
    return draws + 1.0


def game_factor(counts: Mapping[str, int], length: int) -> float:
    """In-game slowdown multiplier for locomotive-poor decks.

    Docs: docs/research/route-scoring-economy.md#in-game-correction
    """
    _, pl, _, _, _ = _deck_shape(counts)
    return 1.0 + GAME_K * length * max(0.0, GAME_PL0 - pl)


def route_cost(
    counts: Mapping[str, int],
    length: int,
    kind: RouteKind = "colored",
) -> float:
    """Expected turns to collect and claim one route, with in-game correction.

    Docs: docs/research/route-scoring-economy.md#cost-model
    """
    return game_factor(counts, length) * isolated_route_cost(counts, length, kind)


def derive_score_table(
    counts: Mapping[str, int],
    max_length: int = MAX_DERIVED_LENGTH,
) -> dict[int, int]:
    """Derive a strictly increasing integer route score table for lengths 1..max_length.

    Uses colored route costs and ``max(1, round(SCORE_A * L * C(L) + SCORE_B))``
    (Python's built-in ``round``), then enforces strict monotonicity.

    Calibrated deck range: isolated model covers 4-8 colors, 6-24 cards per
    color, and 0-40 locomotives; the in-game correction covers decks of
    74-174 cards with 45 trains per player, a 4-card starting hand, and 2-3
    players. Starting hand size and pieces per player are not inputs. Outside
    this range the table is an extrapolation.

    Docs: docs/research/route-scoring-economy.md#score-formula
    Docs: docs/research/route-scoring-economy.md#calibration-range
    """
    _deck_shape(counts)
    table: dict[int, int] = {}
    last = 0
    for length in range(1, max_length + 1):
        value = max(1, round(SCORE_A * length * route_cost(counts, length, "colored") + SCORE_B))
        value = max(value, last + 1)
        table[length] = last = value
    return table


def max_route_length(counts: Mapping[str, int]) -> int:
    """Maximum recommended colored route length for a deck.

    Returns ``LOW_LOCO_MAX_LENGTH`` when the locomotive share is below
    ``LOW_LOCO_SHARE``, otherwise ``MAX_DERIVED_LENGTH``, capped at the
    smallest nonzero color count plus locomotives.

    Docs: docs/research/route-scoring-economy.md#long-route-limits
    """
    _, pl, _, locos, min_color = _deck_shape(counts)
    cap = LOW_LOCO_MAX_LENGTH if pl < LOW_LOCO_SHARE else MAX_DERIVED_LENGTH
    return min(cap, min_color + locos)
