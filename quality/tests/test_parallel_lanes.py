"""Tests for explicit parallel route groups and per-player-count open_lanes."""
from __future__ import annotations

from collections import Counter
import unittest

from external.bots.fable_best_bot import FableBestBot
from external.bots.qualifier_bot import QualifierBot
from external.ml import xgb_features
from quality.tests.fixtures.bundles import write_bundle
from ticket_to_ride.engine.actions import (
    affordable_route_options,
    claimable_routes,
    enumerate_claim_actions,
    legal_claim_actions,
)
from ticket_to_ride.engine.player import Player
from ticket_to_ride.engine.state.game_context import GameContext
from ticket_to_ride.engine.state.map import MapGraph, Route, contract_map
from ticket_to_ride.engine.state.views import PlayerView

TRIPLE = [
    ("A", "B", 2, "2R"),
    ("A", "B", 2, "2U"),
    ("A", "B", 2, "2G"),
    ("B", "C", 1, "1X"),
]


class _StubInterface:
    def set_player(self, player):
        self.player = player


class ParallelLanesTests(unittest.TestCase):
    def test_four_players_all_three_lanes_open(self) -> None:
        graph = MapGraph(player_count=4, map_name=str(write_bundle(TRIPLE)))
        a, b, c = graph.routes[:3]
        self.assertIsNone(graph.lane_limit)

        graph.claim_route(a, "p0")
        graph.claim_route(b, "p1")

        self.assertTrue(graph.is_route_claimable(c, "p2"))
        self.assertFalse(graph.is_route_claimable(c, "p0"))

    def test_open_lanes_limit_applies(self) -> None:
        path = write_bundle(TRIPLE, rules={"open_lanes": {"4": 2}})
        graph = MapGraph(player_count=4, map_name=str(path))
        a, b, c = graph.routes[:3]
        self.assertEqual(graph.lane_limit, 2)

        graph.claim_route(a, "p0")
        self.assertTrue(graph.is_route_claimable(b, "p1"))
        graph.claim_route(b, "p1")

        self.assertFalse(graph.is_route_claimable(c, "p2"))

    def test_three_players_single_lane(self) -> None:
        graph = MapGraph(player_count=3, map_name=str(write_bundle(TRIPLE)))
        a, b, c = graph.routes[:3]
        self.assertEqual(graph.lane_limit, 1)

        graph.claim_route(a, "p0")

        self.assertFalse(graph.is_route_claimable(b, "p1"))
        self.assertFalse(graph.is_route_claimable(c, "p1"))

    def test_mixed_length_parallel_routes_are_siblings(self) -> None:
        routes = [
            ("A", "B", 2, "2R"),
            ("A", "B", 3, "3U"),
            ("B", "C", 1, "1X"),
        ]
        graph = MapGraph(player_count=2, map_name=str(write_bundle(routes)))
        short_route, long_route = graph.routes[:2]
        self.assertEqual(short_route.sibling_group_key(), long_route.sibling_group_key())

        graph.claim_route(short_route, "p0")

        self.assertFalse(graph.is_route_claimable(long_route, "p1"))

    def test_group_override_separates_same_pair(self) -> None:
        routes = [
            ("A", "B", 2, "2R", {"group": "north"}),
            ("A", "B", 2, "2U", {"group": "south"}),
            ("B", "C", 1, "1X"),
        ]
        graph = MapGraph(player_count=2, map_name=str(write_bundle(routes)))
        north, south = graph.routes[:2]
        self.assertEqual(north.sibling_group_key(), "north")
        self.assertEqual(south.sibling_group_key(), "south")

        graph.claim_route(north, "p0")

        self.assertTrue(graph.is_route_claimable(south, "p1"))
        self.assertTrue(graph.is_route_claimable(south, "p0"))

    def test_xgb_topology_agrees_with_engine(self) -> None:
        path = write_bundle(TRIPLE)
        graph = MapGraph(player_count=4, map_name=str(path))
        a, b = graph.routes[:2]
        graph.claim_route(a, "p0")
        graph.claim_route(b, "p1")

        topology = xgb_features._load_topology(str(path))
        claimed_by = graph.claim_snapshot()
        for route in graph.routes:
            topo_route = topology.routes_by_id[route.route_id]
            for player_id in ("p0", "p1", "p2", None):
                self.assertEqual(
                    topology.route_claimable_by(topo_route, claimed_by, player_id, 4),
                    graph.is_route_claimable(route, player_id),
                    f"mismatch for {route.route_id} / {player_id}",
                )

        limited_path = write_bundle(TRIPLE, rules={"open_lanes": {"4": 2}})
        limited_graph = MapGraph(player_count=4, map_name=str(limited_path))
        la, lb = limited_graph.routes[:2]
        limited_graph.claim_route(la, "p0")
        limited_graph.claim_route(lb, "p1")
        limited_topology = xgb_features._load_topology(str(limited_path))
        limited_claimed = limited_graph.claim_snapshot()
        self.assertFalse(
            limited_topology.route_claimable_by(
                limited_topology.routes_by_id[limited_graph.routes[2].route_id],
                limited_claimed,
                "p2",
                4,
            )
        )
        for route in limited_graph.routes:
            topo_route = limited_topology.routes_by_id[route.route_id]
            for player_id in ("p0", "p1", "p2", None):
                self.assertEqual(
                    limited_topology.route_claimable_by(topo_route, limited_claimed, player_id, 4),
                    limited_graph.is_route_claimable(route, player_id),
                    f"limited mismatch for {route.route_id} / {player_id}",
                )

        # Mixed-length and group-override agreement with engine.
        custom_path = write_bundle([
            ("A", "B", 2, "2R"),
            ("A", "B", 3, "3U"),
            ("C", "D", 2, "2G", {"group": "north"}),
            ("C", "D", 2, "2Y", {"group": "south"}),
            ("B", "C", 1, "1X"),
        ])
        custom_graph = MapGraph(player_count=2, map_name=str(custom_path))
        custom_graph.claim_route(custom_graph.routes[0], "p0")
        custom_graph.claim_route(custom_graph.routes[2], "p0")
        custom_topo = xgb_features._load_topology(str(custom_path))
        custom_claimed = custom_graph.claim_snapshot()
        for route in custom_graph.routes:
            topo_route = custom_topo.routes_by_id[route.route_id]
            for player_id in ("p0", "p1", None):
                self.assertEqual(
                    custom_topo.route_claimable_by(topo_route, custom_claimed, player_id, 2),
                    custom_graph.is_route_claimable(route, player_id),
                    f"custom mismatch for {route.route_id} / {player_id}",
                )
        self.assertTrue(custom_topo.routes_by_id[custom_graph.routes[0].route_id].is_double)
        self.assertFalse(custom_topo.routes_by_id[custom_graph.routes[2].route_id].is_double)

    def test_actions_contraction_and_view_respect_open_lanes(self) -> None:
        path = write_bundle(TRIPLE, rules={"open_lanes": {"4": 2}})
        context = GameContext(["p0", "p1", "p2", "p3"], map_name=str(path), seed=7)
        players = [Player(pid, _StubInterface(), pid, "red") for pid in ("p0", "p1", "p2", "p3")]
        for player in players:
            player.attach(context, players)

        graph = context.get_map()
        a, b, c, bc = graph.routes
        graph.claim_route(a, "p0")
        graph.claim_route(b, "p1")

        p2 = players[2]
        p2.get_hand().update({"G": 2, "R": 2})
        view = PlayerView("p2", context, players)
        self.assertEqual(view.lane_limit, 2)

        culled_ids = {r.route_id for r in view.culled_map().routes}
        self.assertNotIn(c.route_id, culled_ids)
        self.assertIn(bc.route_id, culled_ids)

        # Force fallback path in PlayerView.culled_map when claim_version moves.
        view._claim_version = -1
        view._culled_map = None
        fallback_ids = {r.route_id for r in view.culled_map().routes}
        self.assertNotIn(c.route_id, fallback_ids)

        self.assertEqual([r.route_id for r, _ in p2.get_affordable_routes()], [bc.route_id])
        self.assertEqual([r.route_id for r, _ in view.affordable_routes()], [bc.route_id])
        self.assertEqual({act.route_id for act in legal_claim_actions(p2)}, {bc.route_id})

        # Direct helper calls with explicit open_lanes.
        snapshot = graph.claim_snapshot()
        claim_of = lambda r: snapshot.get(r.route_id)
        self.assertEqual(
            [r.route_id for r in claimable_routes(
                graph.routes, graph.sibling_index, claim_of, "p2", 4, 45,
                open_lanes=graph.rules.open_lanes,
            )],
            [bc.route_id],
        )
        self.assertEqual(
            {act.route_id for act in enumerate_claim_actions(
                graph.routes, graph.sibling_index, claim_of, "p2", 4, Counter({"G": 2, "R": 2}), 45,
                open_lanes=graph.rules.open_lanes,
            )},
            {bc.route_id},
        )
        self.assertEqual(
            [r.route_id for r, _ in affordable_route_options(
                graph.routes, graph.sibling_index, claim_of, "p2", 4, Counter({"G": 2, "R": 2}), 45,
                open_lanes=graph.rules.open_lanes,
            )],
            [bc.route_id],
        )
        self.assertNotIn(
            c.route_id,
            {r.route_id for r in contract_map(
                graph.routes, 4, snapshot, "p2", open_lanes=graph.rules.open_lanes
            ).routes},
        )

    def test_bots_use_lane_limit_for_double_route_risk(self) -> None:
        path = write_bundle(TRIPLE, rules={"open_lanes": {"4": 2}})
        context = GameContext(["p0", "p1", "p2", "p3"], map_name=str(path), seed=11)
        q_bot = QualifierBot()
        f_bot = FableBestBot()
        players = [
            Player("p0", q_bot, "p0", "red"),
            Player("p1", f_bot, "p1", "blue"),
            Player("p2", _StubInterface(), "p2", "green"),
            Player("p3", _StubInterface(), "p3", "yellow"),
        ]
        for player in players:
            player.attach(context, players)

        q_view = PlayerView("p0", context, players)
        q_bot._prime_view(q_view)
        triple_route = q_view.routes[0]
        single_route = q_view.routes[3]

        risky_q = q_bot._route_cost(triple_route)
        q_bot._siblings_by_key[triple_route.sibling_group_key()] = [triple_route]
        base_q = q_bot._route_cost(triple_route)
        self.assertAlmostEqual(risky_q, base_q * QualifierBot._DOUBLE_ROUTE_RISK)

        f_view = PlayerView("p1", context, players)
        f_bot._prime_view(f_view)
        self.assertEqual(f_bot._contention_risk(triple_route), FableBestBot._DOUBLE_ROUTE_RISK)
        self.assertEqual(f_bot._contention_risk(single_route), 1.0)


if __name__ == "__main__":
    unittest.main()
