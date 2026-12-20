"""Bot capability declarations and map-bundle enforcement helpers."""
from __future__ import annotations

from collections.abc import Iterable

from ticket_to_ride.engine.state.map_bundle import MapBundle


class UnsupportedCapabilityError(ValueError):
    """Raised when one or more bots lack capabilities required by a map bundle."""


def missing_capabilities(bot: object, bundle: MapBundle) -> frozenset[str]:
    """Return required capabilities of ``bundle`` missing from ``bot``."""
    raw_supported = getattr(bot, "SUPPORTED_MODULES", frozenset())
    if isinstance(raw_supported, str):
        raise TypeError(
            "SUPPORTED_MODULES must be an iterable of module names, not a bare str"
        )
    supported = frozenset(raw_supported or ())
    return bundle.required_capabilities() - supported


def validate_capabilities(bots: Iterable[object], bundle: MapBundle) -> None:
    """Raise ``UnsupportedCapabilityError`` if any bot lacks a required capability."""
    problems: list[str] = []
    for index, bot in enumerate(bots):
        missing = missing_capabilities(bot, bundle)
        if missing:
            bot_name = bot.__name__ if isinstance(bot, type) else type(bot).__name__
            missing_str = ", ".join(sorted(missing))
            problems.append(f"seat {index} ({bot_name}): missing {missing_str}")
    if problems:
        raise UnsupportedCapabilityError(
            f"Map {bundle.id!r} requires unsupported bot capabilities: "
            + "; ".join(problems)
        )
