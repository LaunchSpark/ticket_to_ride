"""Opt-in map rule modules and claim-resolution hook types."""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ticket_to_ride.engine.actions import Action, ClaimRoute
    from ticket_to_ride.engine.state.decks import TrainCardDeck
    from ticket_to_ride.engine.state.game_context import GameContext
    from ticket_to_ride.engine.state.map import Route
    from ticket_to_ride.engine.state.map_bundle import Rules


MODULE_CLASSES: dict[str, str] = {
    "tunnels": "ticket_to_ride.engine.modules.tunnels:TunnelsModule",
    "passengers": "ticket_to_ride.engine.modules.passengers:PassengersModule",
}


@dataclass
class ClaimResolution:
    """State and decision callback passed to module claim hooks."""

    player_id: str
    route: Route
    action: ClaimRoute
    spend: Counter[str]
    hand: Counter[str]
    deck: TrainCardDeck
    choose: Callable[..., Action]
    context: GameContext


class Module:
    """Base class for opt-in map rule modules."""

    name: str = ""
    requires_bot_support: bool = False
    score_term_names: tuple[str, ...] = ()

    def __init__(self, config: Any) -> None:
        self.config = config

    def setup(self, context: GameContext, player_ids: list[str]) -> None:
        """Initialize per-game module state after decks are created."""

    def resolve_claim(self, claim: ClaimResolution) -> bool:
        """Run module-specific claim checks; return True to commit the claim."""
        return True

    def after_claim(self, claim: ClaimResolution) -> None:
        """React after a claim has been committed and longest path updated."""

    def score_terms(
        self, context: GameContext, player_id: str, final: bool
    ) -> dict[str, int]:
        """Return module-specific score term contributions for `player_id`."""
        return {}

    def public_state(self, context: GameContext) -> dict[str, Any]:
        """Return a fresh copy of publicly observable module state."""
        return {}

    def private_state(self, context: GameContext, player_id: str) -> dict[str, Any]:
        """Return a fresh copy of module state private to `player_id`."""
        return {}


def build_modules(rules: Rules) -> list[Module]:
    """Instantiate enabled rule modules lazily in `rules.modules` key order."""
    if not rules.modules:
        return []
    modules: list[Module] = []
    for name, config in rules.modules.items():
        spec = MODULE_CLASSES.get(name)
        if spec is None:
            raise ValueError(f"Unknown module {name!r}")
        module_path, class_name = spec.split(":", 1)
        module_cls = getattr(importlib.import_module(module_path), class_name)
        modules.append(module_cls(config))
    return modules


__all__ = ["ClaimResolution", "MODULE_CLASSES", "Module", "build_modules"]
