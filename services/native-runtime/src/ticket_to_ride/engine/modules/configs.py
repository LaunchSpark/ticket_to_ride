"""Registry of known map module configuration models."""
from __future__ import annotations

from pydantic import BaseModel

MODULE_CONFIGS: dict[str, type[BaseModel]] = {}
BOT_SUPPORT_REQUIRED: frozenset[str] = frozenset()
