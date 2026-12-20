"""Passengers collectible rule module."""
from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any

from ticket_to_ride.engine.modules import Module

if TYPE_CHECKING:
    from ticket_to_ride.engine.state.game_context import GameContext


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

    def public_state(self, context: GameContext) -> dict[str, Any]:
        """Return plain-dict copies of city and player passenger counts."""
        state = context.module_state["passengers"]
        return {
            "cities": {city: dict(counts) for city, counts in state["cities"].items()},
            "held": {pid: dict(counts) for pid, counts in state["held"].items()},
        }
