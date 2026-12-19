"""Test fixtures for MapBundle schemas and loaders."""
from __future__ import annotations

from typing import Any


def raw_bundle(**overrides: Any) -> dict[str, Any]:
    """Return a valid 3-city triangle MapBundle dict with optional top-level overrides."""
    bundle: dict[str, Any] = {
        "schema_version": 1,
        "id": "triangle",
        "meta": {
            "name": "Triangle",
            "players": {"min": 2, "max": 5},
            "source": "generated",
            "verified": False,
            "notes": "",
        },
        "nodes": [
            {"id": "A", "kind": "city"},
            {"id": "B", "kind": "city"},
            {"id": "C", "kind": "city"},
        ],
        "routes": [
            {"id": "A-B-1", "city1": "A", "city2": "B", "length": 2, "cost": "2R"},
            {"id": "B-C-1", "city1": "B", "city2": "C", "length": 1, "cost": "1X"},
            {"id": "A-C-1", "city1": "A", "city2": "C", "length": 3, "cost": "3X"},
        ],
        "tickets": [
            {"id": "t001", "city1": "A", "city2": "C", "value": 4},
        ],
    }
    bundle.update(overrides)
    return bundle
