from __future__ import annotations

import heapq
from collections.abc import Hashable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Dict, Optional, Set, Tuple

from ticket_to_ride.engine.state.costs import (
    CostComponent, cost_to_str, parse_cost, synthesize_cost,
)
from ticket_to_ride.engine.state.map_bundle import (
    CLASSIC_OPEN_LANES,
    DEFAULT_MAP_NAME,
    MAPS_DIR,
    MapBundle,
    available_maps,
    load_bundle,
    resolve_map_path,
)

class Route:
    city1: str
    city2: str
    length: int
    color: 'str | None'
    cost: 'Tuple[CostComponent, ...]'
    route_id: str
    route_label: str
    group: 'str | None'
    claimed_by: 'str | None'

    def __init__(self, city1: str, city2: str, length: int, color: 'str | None', route_id: str,
                 locomotives: int = 0, is_tunnel: bool = False,
                 cost: 'Optional[Tuple[CostComponent, ...]]' = None,
                 group: 'Optional[str]' = None):
        """Represent a single route on the map.

        `locomotives` (ferry minimum) and `is_tunnel` are carried from the
        map data; `locomotives` is derived from `cost` (`L` component counts).
        """
        self.city1 = city1
        self.city2 = city2
        self.length = length
        self.cost = cost if cost is not None else synthesize_cost(length, color)
        if cost is not None:
            color = (cost[0].options[0]
                     if len(cost) == 1 and len(cost[0].options) == 1
                     and not cost[0].is_locomotive() else None)
        self.color = color
        self._payment_colors = frozenset(
            letter for component in self.cost if not component.is_locomotive()
            for letter in component.concrete_options()
        )
        self.route_id = route_id
        self.locomotives = sum(
            component.count for component in self.cost if component.is_locomotive()
        )
        self.is_tunnel = is_tunnel
        self.group = group
        self.route_label = (
            f"{self.city1.replace(' ', '_')}-{self.city2.replace(' ', '_')}-"
            f"{self.color or cost_to_str(self.cost)}"
        )
        self.claimed_by = None
        # Cities and group never change after load; cache the group key so
        # hot-loop claimability checks don't re-sort it on every call.
        self._sibling_group_key: Hashable = group or tuple(sorted((city1, city2)))

    def other_city(self, city: str) -> str:
        """Return the opposite endpoint of the route."""
        return self.city1 if self.city1 != city else self.city2

    def get_cities(self) -> 'set[str]':
        """Return a set containing both connected cities."""
        return {self.city1, self.city2}

    def sibling_group_key(self) -> Hashable:
        return self._sibling_group_key

    def payment_colors(self) -> 'frozenset[str]':
        return self._payment_colors
    
    def __repr__(self):
        return self.route_id

class _UnionFind:
    """Union-find over city names, used to track a player's merged network."""

    def __init__(self):
        self._parent: Dict[str, str] = {}

    def find(self, item: str) -> str:
        parent = self._parent.setdefault(item, item)
        if parent != item:
            self._parent[item] = self.find(parent)
        return self._parent[item]

    def union(self, a: str, b: str) -> None:
        root_a, root_b = self.find(a), self.find(b)
        if root_a != root_b:
            self._parent[root_a] = root_b

    def connected(self, a: str, b: str) -> bool:
        return self.find(a) == self.find(b)


def _route_claimable_by(
    route: Route,
    siblings: List[Route],
    claim_of: 'Callable[[Route], str | None]',
    player_id: Optional[str],
    player_count: int,
    open_lanes: Mapping[int, int] = CLASSIC_OPEN_LANES,
) -> bool:
    """The parallel-route claim rules, parameterized over where claims come from.

    `claim_of` abstracts the claim source so the same rules apply to the live
    board (route.claimed_by) and to reconstructed historical claims (a
    route_id -> player_id dict), keeping is_route_claimable and contract_map
    from ever drifting apart.
    """
    if claim_of(route) is not None:
        return False
    if not siblings:
        return True
    limit = open_lanes.get(player_count)
    if limit is not None and limit <= 0:
        return False
    claimed_siblings = 0
    for sibling in siblings:
        owner = claim_of(sibling)
        if owner is not None:
            if owner == player_id:
                return False
            claimed_siblings += 1
            if limit is not None and claimed_siblings >= limit:
                return False
    return True


@dataclass
class CulledMap:
    """A player's view of the board with their network contracted.

    Cities joined by the player's own claims collapse into one merged node
    (id = member cities sorted and joined with "+"), and only routes the
    player could still actually claim survive. Connectivity/cost queries on
    this view answer "what would it take to connect X and Y from here?" -
    traveling through your own network is free.
    """

    player_id: str
    city_to_node: Dict[str, str]
    nodes: List[str]
    routes: List[Route]
    groups: Dict[str, frozenset[str]] = field(default_factory=dict)
    # Built lazily by adjacency(); never passed to the constructor.
    _adjacency: 'Optional[Dict[str, List[Tuple[str, Route]]]]' = field(
        default=None, init=False, repr=False, compare=False)

    def endpoints(self, route: Route) -> Tuple[str, str]:
        """Return the merged-node endpoints of a surviving route."""
        return (self.city_to_node[route.city1], self.city_to_node[route.city2])

    def adjacency(self) -> 'Dict[str, List[Tuple[str, Route]]]':
        """merged-node -> [(neighbor node, route)] over the surviving routes.

        Built once per CulledMap and shared: a CulledMap's routes never
        change (a claim produces a new CulledMap via the claim-version
        cache), so every consumer — cheapest_connection here, bot searches
        with their own edge weights — can walk the same structure instead
        of rebuilding it. Treat it as read-only; do not mutate.
        """
        if self._adjacency is None:
            adjacency: 'Dict[str, List[Tuple[str, Route]]]' = {}
            for route in self.routes:
                node_a, node_b = self.endpoints(route)
                adjacency.setdefault(node_a, []).append((node_b, route))
                adjacency.setdefault(node_b, []).append((node_a, route))
            self._adjacency = adjacency
        return self._adjacency

    def connected(self, city1: str, city2: str) -> bool:
        """True if the two endpoints (or any members of their groups) share a merged node."""
        if not self.groups:
            return self.city_to_node[city1] == self.city_to_node[city2]
        group_a = self.groups.get(city1)
        group_b = self.groups.get(city2)
        if group_a is None and group_b is None:
            return self.city_to_node[city1] == self.city_to_node[city2]
        nodes_a = (
            {self.city_to_node[m] for m in group_a if m in self.city_to_node}
            if group_a is not None
            else {self.city_to_node[city1]}
        )
        if group_b is None:
            return self.city_to_node[city2] in nodes_a
        return any(self.city_to_node[m] in nodes_a for m in group_b if m in self.city_to_node)

    def cheapest_connection(self, city1: str, city2: str) -> 'int | None':
        """Fewest trains needed to connect two endpoints through claimable routes.

        0 means already connected; None means impossible (cut off by other
        players' claims).
        """
        if not self.groups or (city1 not in self.groups and city2 not in self.groups):
            start, goal = self.city_to_node[city1], self.city_to_node[city2]
            if start == goal:
                return 0

            adjacency = self.adjacency()
            best: Dict[str, int] = {start: 0}
            frontier: List[Tuple[int, str]] = [(0, start)]
            while frontier:
                cost, node = heapq.heappop(frontier)
                if node == goal:
                    return cost
                if cost > best.get(node, cost):
                    continue
                for neighbor, route in adjacency.get(node, []):
                    next_cost = cost + route.length
                    if next_cost < best.get(neighbor, next_cost + 1):
                        best[neighbor] = next_cost
                        heapq.heappush(frontier, (next_cost, neighbor))
            return None

        group_a = self.groups.get(city1)
        group_b = self.groups.get(city2)
        starts = (
            {self.city_to_node[m] for m in group_a if m in self.city_to_node}
            if group_a is not None
            else {self.city_to_node[city1]}
        )
        goals = (
            {self.city_to_node[m] for m in group_b if m in self.city_to_node}
            if group_b is not None
            else {self.city_to_node[city2]}
        )
        if not starts or not goals:
            return None
        if starts & goals:
            return 0

        adjacency = self.adjacency()
        best = {node: 0 for node in starts}
        frontier = [(0, node) for node in sorted(starts)]
        heapq.heapify(frontier)
        while frontier:
            cost, node = heapq.heappop(frontier)
            if node in goals:
                return cost
            if cost > best.get(node, cost):
                continue
            for neighbor, route in adjacency.get(node, []):
                next_cost = cost + route.length
                if next_cost < best.get(neighbor, next_cost + 1):
                    best[neighbor] = next_cost
                    heapq.heappush(frontier, (next_cost, neighbor))
        return None

    def _distances_to(self, start: str, targets: Set[str]) -> Dict[str, int]:
        """Shortest-path distances from `start` until all `targets` settle."""
        adjacency = self.adjacency()
        remaining = set(targets)
        best: Dict[str, int] = {start: 0}
        frontier: List[Tuple[int, str]] = [(0, start)]
        while frontier:
            cost, node = heapq.heappop(frontier)
            if cost > best.get(node, cost):
                continue
            if node in remaining:
                remaining.discard(node)
                if not remaining:
                    break
            for neighbor, route in adjacency.get(node, []):
                next_cost = cost + route.length
                if next_cost < best.get(neighbor, next_cost + 1):
                    best[neighbor] = next_cost
                    heapq.heappush(frontier, (next_cost, neighbor))
        return best

    def closest_pair(self, a: str, b: str) -> 'Optional[Tuple[str, str]]':
        """Return the concrete member pair with lowest cheapest_connection, ties broken by sorted name."""
        if not self.groups or (a not in self.groups and b not in self.groups):
            return (a, b) if self.cheapest_connection(a, b) is not None else None

        members_a = (
            sorted(m for m in self.groups[a] if m in self.city_to_node)
            if a in self.groups
            else [a]
        )
        members_b = (
            sorted(m for m in self.groups[b] if m in self.city_to_node)
            if b in self.groups
            else [b]
        )
        if not members_a or not members_b:
            return None

        nodes_b_set = {self.city_to_node[mb] for mb in members_b}
        for ma in members_a:
            na = self.city_to_node[ma]
            if na in nodes_b_set:
                for mb in members_b:
                    if self.city_to_node[mb] == na:
                        return (ma, mb)

        unique_a = sorted({self.city_to_node[ma] for ma in members_a})
        unique_b = sorted({self.city_to_node[mb] for mb in members_b})
        if len(unique_a) <= len(unique_b):
            target_set = set(unique_b)
            dists_by_a = {na: self._distances_to(na, target_set) for na in unique_a}
            cost_fn = lambda na, nb: dists_by_a[na].get(nb)
        else:
            target_set = set(unique_a)
            dists_by_b = {nb: self._distances_to(nb, target_set) for nb in unique_b}
            cost_fn = lambda na, nb: dists_by_b[nb].get(na)

        best_cost: Optional[int] = None
        best_pair: Optional[Tuple[str, str]] = None
        for ma in members_a:
            na = self.city_to_node[ma]
            for mb in members_b:
                nb = self.city_to_node[mb]
                cost = cost_fn(na, nb)
                if cost is not None and (best_cost is None or cost < best_cost):
                    best_cost = cost
                    best_pair = (ma, mb)
        return best_pair


def contract_map(
    routes: List[Route],
    player_count: int,
    claimed_by: 'Dict[str, str | None]',
    player_id: str,
    siblings_by_key: 'Optional[Dict[Hashable, List[Route]]]' = None,
    open_lanes: Mapping[int, int] = CLASSIC_OPEN_LANES,
    endpoint_groups: Mapping[str, frozenset[str]] = {},
) -> CulledMap:
    """Build a player's culled map from an explicit claim assignment.

    Pure function of its inputs: `claimed_by` maps route_id -> claiming
    player (missing/None = unclaimed), so callers can pass live claims
    (MapGraph.culled_map_for) or claims reconstructed from a stored snapshot
    (harness playback, display API) and get the identical view.

    `siblings_by_key` lets callers with an already-built sibling index (the
    topology never changes, so MapGraph builds it once) skip regrouping the
    routes here; it must cover exactly the Route objects in `routes`.
    """
    components = _UnionFind()
    cities: Set[str] = set()
    for route in routes:
        cities.update((route.city1, route.city2))
        if claimed_by.get(route.route_id) == player_id:
            components.union(route.city1, route.city2)

    members_by_root: Dict[str, List[str]] = {}
    for city in sorted(cities):
        members_by_root.setdefault(components.find(city), []).append(city)
    node_by_root = {root: "+".join(members) for root, members in members_by_root.items()}
    city_to_node = {city: node_by_root[components.find(city)] for city in cities}

    if siblings_by_key is None:
        siblings_by_key = {}
        for route in routes:
            siblings_by_key.setdefault(route.sibling_group_key(), []).append(route)

    def claim_of(route: Route) -> 'str | None':
        return claimed_by.get(route.route_id)

    surviving: List[Route] = []
    for route in routes:
        siblings = [s for s in siblings_by_key[route.sibling_group_key()] if s is not route]
        if not _route_claimable_by(
            route, siblings, claim_of, player_id, player_count, open_lanes=open_lanes
        ):
            continue
        if city_to_node[route.city1] == city_to_node[route.city2]:
            continue  # self-loop inside the player's own network: no connectivity gained
        surviving.append(route)

    return CulledMap(
        player_id=player_id,
        city_to_node=city_to_node,
        nodes=sorted(node_by_root.values()),
        routes=surviving,
        groups=dict(endpoint_groups),
    )


class MapGraph:
    def __init__(
        self,
        player_count: int = 4,
        map_name: Optional[str] = None,
        bundle: Optional[MapBundle] = None,
    ):
        """Load the map bundle and prepare tracking of routes and paths."""
        self.player_count = player_count
        self.map_name = map_name or DEFAULT_MAP_NAME
        self.bundle = bundle if bundle is not None else load_bundle(self.map_name)
        self.rules = self.bundle.rules
        self.endpoint_groups: Dict[str, frozenset[str]] = self.bundle.endpoint_groups()
        self.lane_limit: Optional[int] = self.rules.lane_limit(player_count)
        self.longest_path_holder: str = ""
        self.longest_paths: Dict[str, int] = {}
        self.routes: List[Route] = [
            Route(
                spec.city1,
                spec.city2,
                spec.length,
                None,
                spec.id,
                is_tunnel=spec.tunnel,
                cost=parse_cost(spec.cost, spec.length),
                group=spec.group,
            )
            for spec in self.bundle.routes
        ]

        #paths hold dicts that associate player_ids with a list comprised of tuples containing (sets of connected cities, longest path length)
        self.paths: 'Dict[str,List[tuple[set[str],int]]]' = {}

        self._adj: Dict[str, List[Route]] = {}
        self._build_adjacency()

        # Topology is immutable after load: index siblings once so
        # claimability checks are O(group) instead of scanning every route.
        self._route_set: Set[Route] = set(self.routes)
        self._routes_by_id: Dict[str, Route] = {route.route_id: route for route in self.routes}
        self._siblings_by_key: Dict[Hashable, List[Route]] = {}
        for route in self.routes:
            self._siblings_by_key.setdefault(route.sibling_group_key(), []).append(route)

        # One union-find per player, updated on every claim: which cities has
        # this player already joined into one network? Feeds are_connected()
        # and (via culled_map_for) ticket completion and bot reachability.
        self._claim_components: Dict[str, _UnionFind] = {}

        # Claims are the only board mutation, so this counter (bumped in
        # claim_route, the single writer) versions everything derived from
        # claim state. _claimed_by mirrors route.claimed_by incrementally;
        # _culled_cache holds each player's CulledMap tagged with the version
        # it was built at, valid until the next claim.
        self._claim_version: int = 0
        self._claimed_by: Dict[str, str] = {}
        self._culled_cache: Dict[str, Tuple[int, CulledMap]] = {}

    def _build_adjacency(self, player_id=None) -> Dict[str, List[Route]]:
        """Generate adjacency lists used for path finding."""
        if player_id is not None:
            player_adj: Dict[str, List[Route]] = {}
            for route in self.routes:
                if route.claimed_by == player_id:
                    player_adj.setdefault(route.city1, []).append(route)
                    player_adj.setdefault(route.city2, []).append(route)
            return player_adj
        for route in self.routes:
            self._adj.setdefault(route.city1, []).append(route)
            self._adj.setdefault(route.city2, []).append(route)
        return self._adj

    def route_by_id(self, route_id: str) -> Route:
        return self._routes_by_id[route_id]

    @property
    def sibling_index(self) -> Dict[Hashable, List[Route]]:
        """The prebuilt sibling-group index. Topology is immutable after
        load, so consumers may hold this reference for the whole game."""
        return self._siblings_by_key

    def get_sibling_routes(self, route: Route) -> List[Route]:
        group = self._siblings_by_key.get(route.sibling_group_key(), [])
        return [candidate for candidate in group if candidate is not route]

    def is_route_claimable(self, route: Route, player_id: Optional[str] = None) -> bool:
        if route not in self._route_set:
            return False
        return _route_claimable_by(
            route,
            self.get_sibling_routes(route),
            lambda candidate: candidate.claimed_by,
            player_id,
            self.player_count,
            open_lanes=self.rules.open_lanes,
        )

    @property
    def claim_version(self) -> int:
        """Monotonic counter of claims made; anything derived purely from
        claim state is valid for exactly as long as this doesn't move."""
        return self._claim_version

    def claim_snapshot(self) -> Dict[str, str]:
        """Copy of the current route_id -> claiming player assignment."""
        return dict(self._claimed_by)

    def claim_route(self, route: Route, player_id: str):
        """Mark a route as claimed by the given player."""
        if not self.is_route_claimable(route, player_id):
            raise ValueError(f"Route {route.route_id} is not claimable by {player_id}.")
        route.claimed_by = player_id
        self._claimed_by[route.route_id] = player_id
        self._claim_version += 1
        self._claim_components.setdefault(player_id, _UnionFind()).union(route.city1, route.city2)

    def resolve_endpoint(self, name: str) -> frozenset[str]:
        """Return the concrete node IDs for a city or country group name."""
        group = self.endpoint_groups.get(name)
        return group if group is not None else frozenset((name,))

    def are_connected(self, player_id: str, city1: str, city2: str) -> bool:
        """True if the player's claimed routes already join the two endpoints."""
        components = self._claim_components.get(player_id)
        if components is None:
            return False
        if not self.endpoint_groups or (
            city1 not in self.endpoint_groups and city2 not in self.endpoint_groups
        ):
            return components.connected(city1, city2)
        roots1 = {components.find(c) for c in self.resolve_endpoint(city1)}
        return any(components.find(c) in roots1 for c in self.resolve_endpoint(city2))

    def culled_map_for(self, player_id: str) -> CulledMap:
        """The player's contracted view of the current board (see contract_map).

        Cached per player and invalidated by claim_version, so repeated
        queries between claims (ticket checks each turn, bot connectivity
        probes) rebuild nothing.
        """
        cached = self._culled_cache.get(player_id)
        if cached is not None and cached[0] == self._claim_version:
            return cached[1]
        culled = contract_map(
            self.routes, self.player_count, self._claimed_by, player_id,
            siblings_by_key=self._siblings_by_key,
            open_lanes=self.rules.open_lanes,
            endpoint_groups=self.endpoint_groups,
        )
        self._culled_cache[player_id] = (self._claim_version, culled)
        return culled

    def cities(self) -> Set[str]:
        """Return a set of every city on the map."""
        return set(self._adj.keys())




    def get_available_routes(self, player_id: Optional[str] = None) -> List[Route]:
        """Return all routes that have not been claimed."""
        return [route for route in self.routes if self.is_route_claimable(route, player_id)]

    def get_claimed_routes(self, player_id: str) -> List[Route]:
        """Return all routes claimed by the specified player."""
        return [route for route in self.routes if route.claimed_by == player_id]

    def update_longest_path(self, player_id: str, new_route: Route):
        """Update tracking for longest continuous path after a claim."""
        # 1. Gather the endpoints of the newly claimed route
        starting_points: Set[str] = {new_route.city1, new_route.city2}

        # 2. Merge existing components that touch these cities
        components = self.paths.setdefault(player_id, [])
        touching = [
            (cities, length)
            for (cities, length) in components
            if new_route.city1 in cities or new_route.city2 in cities
        ]
        for entry in touching:
            starting_points.update(entry[0])
            components.remove(entry)

        # 3. Recompute this component's longest path length
        new_length = self.get_longest_path(player_id, starting_points)

        # 4. Update player's overall longest
        other_best = max((l for (_, l) in components), default=0)
        self.longest_paths[player_id] = max(new_length, other_best)

        # 5. Store the merged component
        components.append((starting_points, new_length))

        # 6. Possibly update the global longest-path holder
        holder_len = self.longest_paths.get(self.longest_path_holder, 0)
        if self.longest_paths[player_id] > holder_len:
            self.longest_path_holder = player_id

    def get_longest_path(self, player_id: str, cities: Set[str]) -> int:
        """Return the longest path length for a connected set of cities."""
        adj = self._build_adjacency(player_id)
        max_length = 0
        for city in cities:
            length = self._longest_trail_from(city, set(), adj)
            max_length = max(max_length, length)
        return max_length

    def _longest_trail_from(self, current_city: str, visited: Set[Route], adj: Dict[str, List[Route]]) -> int:
        """Length of the longest trail (no route reused) starting at a city."""
        best = 0
        for route in adj.get(current_city, []):
            if route in visited:
                continue
            visited.add(route)
            length = route.length + self._longest_trail_from(route.other_city(current_city), visited, adj)
            visited.discard(route)
            best = max(best, length)
        return best
