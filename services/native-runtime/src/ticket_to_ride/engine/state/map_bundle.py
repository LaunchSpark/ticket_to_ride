"""Pydantic schema, semantic validator, and cached loader for JSON map bundles."""
from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from functools import lru_cache
import hashlib
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SerializeAsAny, field_validator, model_validator

from ticket_to_ride.engine.modules.configs import BOT_SUPPORT_REQUIRED, MODULE_CONFIGS
from ticket_to_ride.engine.state.costs import CostError, parse_cost
from ticket_to_ride.engine.state.route_economy import (
    DERIVED_SCORE_VERSION,
    derive_score_table,
)

MAPS_DIR = Path(__file__).resolve().parents[6] / "operations" / "data" / "maps"
DEFAULT_MAP_NAME = "classic"

CLASSIC_SCORE_TABLE: dict[int, int] = {
    1: 1,
    2: 2,
    3: 4,
    4: 7,
    5: 10,
    6: 15,
    7: 18,
    8: 21,
}
CLASSIC_DECK_COUNTS: dict[str, int] = {
    "W": 12,
    "B": 12,
    "U": 12,
    "G": 12,
    "Y": 12,
    "O": 12,
    "R": 12,
    "P": 12,
    "L": 14,
}
CLASSIC_OPEN_LANES: dict[int, int] = {2: 1, 3: 1}

_STRICT_CONFIG = ConfigDict(frozen=True, extra="forbid")


class MapBundleError(ValueError):
    """Raised when a parsed MapBundle fails semantic validation."""


class DeckSpec(BaseModel):
    """Card counts and market behavior for a single card deck."""

    model_config = _STRICT_CONFIG

    counts: dict[str, int] = Field(default_factory=lambda: dict(CLASSIC_DECK_COUNTS))
    market_size: int = Field(default=5, ge=1)
    mulligan_at_locomotives: int = Field(default=3, ge=1)


class EndgameBonus(BaseModel):
    """An endgame bonus award configured on a map."""

    model_config = _STRICT_CONFIG

    type: Literal["longest_path", "globetrotter"]
    points: int


class EndgameRules(BaseModel):
    """Endgame trigger threshold and bonus evaluators."""

    model_config = _STRICT_CONFIG

    trigger_pieces_remaining: int = 2
    bonuses: tuple[EndgameBonus, ...] = (
        EndgameBonus(type="longest_path", points=10),
    )


class TicketRules(BaseModel):
    """Destination ticket deal and keep counts.

    `deal` is the mid-game draw size; `initial_deal` is the setup offer size
    and falls back to `deal` when unset.
    """

    model_config = _STRICT_CONFIG

    deal: int = 3
    initial_deal: int | None = None
    initial_keep: int = 2
    draw_keep: int = 1

    @property
    def setup_deal(self) -> int:
        """Number of tickets offered to each player at setup."""
        return self.deal if self.initial_deal is None else self.initial_deal


class Rules(BaseModel):
    """Per-map ruleset with classic defaults."""

    model_config = _STRICT_CONFIG

    score_table: dict[int, int] = Field(default_factory=lambda: dict(CLASSIC_SCORE_TABLE))
    score_table_source: Literal["explicit", "derived-v1"] = "explicit"
    pieces: dict[str, int] = Field(default_factory=lambda: {"train": 45})
    endgame: EndgameRules = Field(default_factory=EndgameRules)
    decks: dict[str, DeckSpec] = Field(default_factory=lambda: {"train": DeckSpec()})
    tickets: TicketRules = Field(default_factory=TicketRules)
    open_lanes: dict[int, int] = Field(default_factory=lambda: dict(CLASSIC_OPEN_LANES))
    modules: dict[str, SerializeAsAny[BaseModel]] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _resolve_score_table(cls, data: Any) -> Any:
        """Resolve derived score tables and verify they match the train deck.

        Docs: docs/research/route-scoring-economy.md#score-formula
        """
        if not isinstance(data, Mapping):
            return data
        score_table = data.get("score_table")
        source = data.get("score_table_source")
        if score_table != DERIVED_SCORE_VERSION and isinstance(score_table, str):
            raise ValueError(f"Unknown score_table version {score_table!r}")
        if score_table != DERIVED_SCORE_VERSION and source != DERIVED_SCORE_VERSION:
            return data

        decks = data.get("decks")
        train = decks.get("train") if isinstance(decks, Mapping) else None
        if isinstance(train, DeckSpec):
            counts = train.counts
        elif isinstance(train, Mapping):
            counts = DeckSpec.model_validate(train, strict=True).counts
        else:
            counts = CLASSIC_DECK_COUNTS

        expected = derive_score_table(counts)
        if score_table == DERIVED_SCORE_VERSION:
            updated = dict(data)
            updated["score_table"] = expected
            updated["score_table_source"] = DERIVED_SCORE_VERSION
            return updated

        if isinstance(score_table, Mapping):
            try:
                parsed = {
                    int(key): value
                    for key, value in score_table.items()
                    if not isinstance(key, bool) and not isinstance(value, bool)
                }
            except (TypeError, ValueError):
                parsed = {}
            if (
                len(parsed) == len(score_table)
                and all(isinstance(value, int) for value in parsed.values())
                and parsed == expected
            ):
                return data
        raise ValueError(
            f"score_table does not match {DERIVED_SCORE_VERSION} for this deck"
        )

    @field_validator("modules", mode="before")
    @classmethod
    def _validate_modules(cls, value: Any) -> dict[str, BaseModel]:
        if value is None:
            return {}
        if not isinstance(value, Mapping):
            raise ValueError("rules.modules must be a mapping")
        validated: dict[str, BaseModel] = {}
        for key, raw_config in value.items():
            config_cls = MODULE_CONFIGS.get(key)
            if config_cls is None:
                raise ValueError(f"Unknown module {key!r}")
            validated[key] = config_cls.model_validate(raw_config)
        return validated

    def lane_limit(self, player_count: int) -> int | None:
        """Return max claimable lanes per sibling group, or None when unrestricted."""
        return self.open_lanes.get(player_count)

    def fingerprint(self) -> str:
        """Return a 12-char hex digest of the canonicalized rules JSON.

        Unset optional fields (None) are excluded, and ``score_table_source``
        is omitted when ``"explicit"``, so adding an optional rule field never
        changes the fingerprint of bundles that don't use it and pre-existing
        maps keep their fingerprints for replay compatibility.

        Docs: docs/research/route-scoring-economy.md#score-formula
        """
        payload = json.loads(self.model_dump_json(exclude_none=True))
        if payload.get("score_table_source") == "explicit":
            payload.pop("score_table_source", None)
        canonical = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]


class PlayerRange(BaseModel):
    """Supported player count bounds for a map."""

    model_config = _STRICT_CONFIG

    min: int = 2
    max: int = 5


class MapMeta(BaseModel):
    """Human-facing metadata for a map bundle."""

    model_config = _STRICT_CONFIG

    name: str
    players: PlayerRange = PlayerRange(min=2, max=5)
    source: Literal["official", "generated"] = "official"
    verified: bool = False
    notes: str = ""


class NodeSpec(BaseModel):
    """A city or country-border leaf node on the map."""

    model_config = _STRICT_CONFIG

    id: str
    kind: Literal["city", "country"] = "city"
    country: str | None = None
    xy: tuple[float, float] | None = None


class CountryRef(BaseModel):
    """Ticket endpoint referencing any leaf node belonging to a country."""

    model_config = _STRICT_CONFIG

    country: str


class RouteSpec(BaseModel):
    """A claimable route segment between two map nodes."""

    model_config = _STRICT_CONFIG

    id: str
    city1: str
    city2: str
    length: int
    cost: str
    tunnel: bool = False
    group: str | None = None
    mode: Literal["train"] = "train"


class TicketSpec(BaseModel):
    """A destination ticket connecting two cities or country groups."""

    model_config = _STRICT_CONFIG

    id: str
    city1: str | CountryRef
    city2: str | CountryRef
    value: int


class MapBundle(BaseModel):
    """Complete, self-contained map definition including rules and topology."""

    model_config = _STRICT_CONFIG

    schema_version: Literal[1]
    id: str
    meta: MapMeta
    rules: Rules = Field(default_factory=Rules)
    nodes: tuple[NodeSpec, ...]
    routes: tuple[RouteSpec, ...]
    tickets: tuple[TicketSpec, ...]

    def endpoint_groups(self) -> dict[str, frozenset[str]]:
        """Map each country name to the node IDs of its leaf nodes."""
        grouped: dict[str, list[str]] = {}
        for node in self.nodes:
            if node.kind == "country" and node.country is not None:
                grouped.setdefault(node.country, []).append(node.id)
        return {country: frozenset(node_ids) for country, node_ids in grouped.items()}

    def required_capabilities(self) -> frozenset[str]:
        """Return module capabilities bots must support for this map."""
        required = set(self.rules.modules) & BOT_SUPPORT_REQUIRED
        if any(
            isinstance(endpoint, CountryRef)
            for ticket in self.tickets
            for endpoint in (ticket.city1, ticket.city2)
        ):
            required.add("country_tickets")
        return frozenset(required)


def _check_unique_ids(bundle: MapBundle, problems: list[str]) -> dict[str, NodeSpec]:
    node_by_id: dict[str, NodeSpec] = {}
    for node in bundle.nodes:
        if node.id in node_by_id:
            problems.append(f"duplicate node ID {node.id!r}")
        else:
            node_by_id[node.id] = node

    seen_routes: set[str] = set()
    for route in bundle.routes:
        if route.id in seen_routes:
            problems.append(f"duplicate route ID {route.id!r}")
        seen_routes.add(route.id)

    seen_tickets: set[str] = set()
    for ticket in bundle.tickets:
        if ticket.id in seen_tickets:
            problems.append(f"duplicate ticket ID {ticket.id!r}")
        seen_tickets.add(ticket.id)

    return node_by_id


def _check_routes(
    bundle: MapBundle,
    node_by_id: dict[str, NodeSpec],
    problems: list[str],
) -> None:
    score_table = bundle.rules.score_table
    for route in bundle.routes:
        try:
            parse_cost(route.cost, route.length)
        except CostError as exc:
            problems.append(f"route {route.id!r}: invalid cost {route.cost!r} ({exc})")

        if route.length not in score_table:
            problems.append(
                f"route {route.id!r}: length {route.length} is not in rules.score_table"
            )
        if route.city1 not in node_by_id:
            problems.append(
                f"route {route.id!r}: city1 {route.city1!r} is not a known node ID"
            )
        if route.city2 not in node_by_id:
            problems.append(
                f"route {route.id!r}: city2 {route.city2!r} is not a known node ID"
            )


def _check_connectivity(
    bundle: MapBundle,
    node_by_id: dict[str, NodeSpec],
    problems: list[str],
) -> None:
    if not node_by_id:
        problems.append("map graph is not connected (no nodes defined)")
        return

    adjacency: dict[str, list[str]] = {node_id: [] for node_id in node_by_id}
    for route in bundle.routes:
        if route.city1 in node_by_id and route.city2 in node_by_id:
            adjacency[route.city1].append(route.city2)
            adjacency[route.city2].append(route.city1)

    start = next(iter(node_by_id))
    visited: set[str] = {start}
    queue: deque[str] = deque([start])
    while queue:
        current = queue.popleft()
        for neighbor in adjacency[current]:
            if neighbor not in visited:
                visited.add(neighbor)
                queue.append(neighbor)

    if len(visited) != len(node_by_id):
        unreachable = sorted(set(node_by_id) - visited)
        problems.append(
            f"map graph is not connected (unreachable from {start!r}: {unreachable})"
        )


def _check_countries_and_tickets(
    bundle: MapBundle,
    node_by_id: dict[str, NodeSpec],
    problems: list[str],
) -> None:
    neighbors_by_node: dict[str, set[str]] = {node_id: set() for node_id in node_by_id}
    for route in bundle.routes:
        if route.city1 in neighbors_by_node:
            neighbors_by_node[route.city1].add(route.city2)
        if route.city2 in neighbors_by_node:
            neighbors_by_node[route.city2].add(route.city1)

    for node in bundle.nodes:
        if node.kind != "country":
            continue
        if not node.country:
            problems.append(f"country node {node.id!r} must have a non-null 'country'")
        neighbors = neighbors_by_node.get(node.id, set())
        non_city = [
            neighbor
            for neighbor in neighbors
            if node_by_id.get(neighbor) is None or node_by_id[neighbor].kind != "city"
        ]
        if non_city:
            problems.append(
                f"country node {node.id!r} has non-city neighbor(s) {sorted(non_city)}"
            )
        elif len(neighbors) != 1:
            problems.append(
                f"country node {node.id!r} must have exactly 1 distinct neighbor city, "
                f"found {len(neighbors)}: {sorted(neighbors)}"
            )

    endpoint_groups = bundle.endpoint_groups()
    for collision in sorted(set(endpoint_groups) & set(node_by_id)):
        problems.append(f"country name {collision!r} collides with a node ID")

    for ticket in bundle.tickets:
        for side, endpoint in (("city1", ticket.city1), ("city2", ticket.city2)):
            if isinstance(endpoint, CountryRef):
                if not endpoint_groups.get(endpoint.country):
                    problems.append(
                        f"ticket {ticket.id!r}: {side} country {endpoint.country!r} has no leaf nodes"
                    )
            elif endpoint not in node_by_id:
                problems.append(
                    f"ticket {ticket.id!r}: {side} {endpoint!r} is not a known node ID"
                )


def _check_open_lanes(bundle: MapBundle, problems: list[str]) -> None:
    for player_count, limit in sorted(bundle.rules.open_lanes.items()):
        if limit < 1:
            problems.append(
                f"rules.open_lanes[{player_count}] must be at least 1, got {limit}"
            )


def _check_passengers(
    bundle: MapBundle,
    node_by_id: dict[str, NodeSpec],
    problems: list[str],
) -> None:
    config = bundle.rules.modules.get("passengers")
    if config is None:
        return
    for city in sorted(config.city_slots):
        if city not in node_by_id:
            problems.append(f"passengers: unknown city {city!r}")
    need = sum(config.city_slots.values())
    have = sum(config.colors.values())
    if need > have:
        problems.append(
            f"passengers: city_slots need {need} passengers but colors hold {have}"
        )


def validate_bundle(bundle: MapBundle) -> None:
    """Validate cross-field semantic invariants on a parsed MapBundle."""
    problems: list[str] = []
    node_by_id = _check_unique_ids(bundle, problems)
    _check_routes(bundle, node_by_id, problems)
    _check_connectivity(bundle, node_by_id, problems)
    _check_countries_and_tickets(bundle, node_by_id, problems)
    _check_open_lanes(bundle, problems)
    _check_passengers(bundle, node_by_id, problems)
    if problems:
        raise MapBundleError("\n".join(problems))


def available_maps() -> list[str]:
    """Return sorted stems of every map JSON bundle under MAPS_DIR."""
    return sorted(path.stem for path in MAPS_DIR.glob("*.json"))


def resolve_map_path(map_name: str | Path | None) -> Path:
    """Resolve a map name or path to its JSON bundle path, defaulting to classic."""
    resolved_name: str | Path = map_name or DEFAULT_MAP_NAME
    direct = Path(resolved_name)
    if direct.suffix == ".json" and direct.exists():
        return direct
    map_path = MAPS_DIR / f"{resolved_name}.json"
    if not map_path.exists():
        raise ValueError(
            f"Unknown map '{resolved_name}'. Available maps: {available_maps()}"
        )
    return map_path


@lru_cache(maxsize=64)
def _load_bundle_cached(resolved_path: Path, mtime_ns: int) -> MapBundle:
    bundle = MapBundle.model_validate_json(resolved_path.read_text(encoding="utf-8"))
    validate_bundle(bundle)
    return bundle


def load_bundle(map_name: str | Path | None = None) -> MapBundle:
    """Load, parse, and validate a map bundle, cached by (resolved path, mtime_ns)."""
    path = resolve_map_path(map_name).resolve()
    mtime_ns = path.stat().st_mtime_ns
    return _load_bundle_cached(path, mtime_ns)
