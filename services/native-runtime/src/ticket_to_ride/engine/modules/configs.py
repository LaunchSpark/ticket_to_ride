"""Registry of known map module configuration models."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TunnelsConfig(BaseModel):
    """Configuration for the opt-in tunnels module."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    reveal: int = Field(default=3, ge=1)


class PassengersConfig(BaseModel):
    """Configuration for the opt-in passengers module."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    colors: dict[str, int] = Field(min_length=1)
    city_slots: dict[str, int] = Field(min_length=1)
    rank_points: tuple[int, ...] = Field(min_length=1)
    tie_rule: Literal["dense", "skip"] = "dense"

    @field_validator("colors", "city_slots")
    @classmethod
    def _counts_at_least_one(cls, value: dict[str, int]) -> dict[str, int]:
        for key, count in value.items():
            if count < 1:
                raise ValueError(f"count for {key!r} must be at least 1, got {count}")
        return value


MODULE_CONFIGS: dict[str, type[BaseModel]] = {
    "tunnels": TunnelsConfig,
    "passengers": PassengersConfig,
}
BOT_SUPPORT_REQUIRED: frozenset[str] = frozenset({"tunnels", "passengers"})
