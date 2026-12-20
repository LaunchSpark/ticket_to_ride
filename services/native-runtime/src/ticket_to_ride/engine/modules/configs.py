"""Registry of known map module configuration models."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class TunnelsConfig(BaseModel):
    """Configuration for the opt-in tunnels module."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    reveal: int = Field(default=3, ge=1)


MODULE_CONFIGS: dict[str, type[BaseModel]] = {
    "tunnels": TunnelsConfig,
}
BOT_SUPPORT_REQUIRED: frozenset[str] = frozenset({"tunnels"})
