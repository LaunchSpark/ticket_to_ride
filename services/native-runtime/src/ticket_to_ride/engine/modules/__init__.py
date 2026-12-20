"""Opt-in map rule modules and claim-resolution hook types."""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ticket_to_ride.engine.actions import Action, ClaimRoute
    from ticket_to_ride.engine.state.decks import TrainCardDeck
    from ticket_to_ride.engine.state.map import Route
    from ticket_to_ride.engine.state.map_bundle import Rules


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


class Module:
    """Base class for opt-in map rule modules."""

    name: str = ""
    requires_bot_support: bool = False

    def __init__(self, config: Any) -> None:
        self.config = config

    def resolve_claim(self, claim: ClaimResolution) -> bool:
        """Run module-specific claim checks; return True to commit the claim."""
        return True


def build_modules(rules: Rules) -> list[Module]:
    """Instantiate enabled rule modules lazily in `rules.modules` key order."""
    if not rules.modules:
        return []
    from ticket_to_ride.engine.modules.tunnels import TunnelsModule

    registry: dict[str, type[Module]] = {
        "tunnels": TunnelsModule,
    }
    modules: list[Module] = []
    for name, config in rules.modules.items():
        module_cls = registry.get(name)
        if module_cls is None:
            raise ValueError(f"Unknown module {name!r}")
        modules.append(module_cls(config))
    return modules


__all__ = ["ClaimResolution", "Module", "build_modules"]
