"""Passengers collectible rule module."""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from ticket_to_ride.engine.actions import TakePassenger
from ticket_to_ride.engine.modules import ClaimResolution, Module

if TYPE_CHECKING:
    from ticket_to_ride.engine.state.game_context import GameContext


def passenger_points(
    held: Mapping[str, Mapping[str, int]],
    rank_points: Sequence[int],
    tie_rule: str,
) -> dict[str, int]:
    """Compute majority points across all colors for each player in `held`."""
    if tie_rule not in ("dense", "skip"):
        raise ValueError(f"Unknown tie_rule: {tie_rule!r}")
    totals = {pid: 0 for pid in held}
    if not rank_points:
        return totals
    colors = {
        color
        for counts in held.values()
        for color, count in counts.items()
        if count > 0
    }
    num_ranks = len(rank_points)
    for color in colors:
        ranked = sorted(
            (
                (count, pid)
                for pid, counts in held.items()
                if (count := counts.get(color, 0)) > 0
            ),
            key=lambda item: -item[0],
        )
        rank = 0
        prev_count = ranked[0][0]
        for index, (count, pid) in enumerate(ranked):
            if count != prev_count:
                rank = rank + 1 if tie_rule == "dense" else index
                prev_count = count
                if rank >= num_ranks:
                    break
            totals[pid] += rank_points[rank]
    return totals


class PassengersModule(Module):
    """Opt-in passengers module (Germany-style city collectibles)."""

    name = "passengers"
    requires_bot_support = True
    score_term_names = ("passengers",)

    def setup(self, context: GameContext, player_ids: list[str]) -> None:
        """Shuffle the passenger bag and fill each city's slots deterministically."""
        self._context = context
        bag = sorted(Counter(self.config.colors).elements())
        context.rng.shuffle(bag)

        cities: dict[str, Counter[str]] = {}
        index = 0
        for city in sorted(self.config.city_slots):
            slots = self.config.city_slots[city]
            cities[city] = Counter(bag[index : index + slots])
            index += slots

        held: dict[str, Counter[str]] = {pid: Counter() for pid in player_ids}
        context.module_state["passengers"] = {"cities": cities, "held": held}

    def after_claim(self, claim: ClaimResolution) -> None:
        """Pick up one passenger from each end city that still has any."""
        state = self._context.module_state["passengers"]
        cities = state["cities"]
        held = state["held"]
        for city in (claim.route.city1, claim.route.city2):
            counts = cities.get(city)
            if not counts:
                continue
            available = {c: counts[c] for c in sorted(counts) if counts[c] > 0}
            if not available:
                continue
            if len(available) == 1:
                color = next(iter(available))
            else:
                choice = claim.choose(
                    [TakePassenger(city, c) for c in available],
                    "passenger_pickup",
                    city=city,
                    available=available,
                )
                if not isinstance(choice, TakePassenger):
                    raise TypeError(f"Unexpected passenger pickup action: {choice!r}")
                color = choice.color
            counts[color] -= 1
            if counts[color] <= 0:
                del counts[color]
            held[claim.player_id][color] += 1

    def score_terms(
        self, context: GameContext, player_id: str, final: bool
    ) -> dict[str, int]:
        """Return the player's current passenger majority score."""
        held = context.module_state["passengers"]["held"]
        points = passenger_points(held, self.config.rank_points, self.config.tie_rule)
        return {"passengers": points.get(player_id, 0)}

    def public_state(self, context: GameContext) -> dict[str, Any]:
        """Return plain-dict copies of city and player passenger counts."""
        state = context.module_state["passengers"]
        return {
            "cities": {city: dict(counts) for city, counts in state["cities"].items()},
            "held": {pid: dict(counts) for pid, counts in state["held"].items()},
        }
