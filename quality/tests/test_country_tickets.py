from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest

from external.bots.qualifier_bot import QualifierBot
from notebook_harness.game_runner import initialize_game
from quality.tests.fixtures.bundles import write_bundle
from ticket_to_ride.engine.actions import ClaimRoute
from ticket_to_ride.engine.player import Player
from ticket_to_ride.engine.state.decks import load_tickets
from ticket_to_ride.engine.state.game_context import GameContext
from ticket_to_ride.engine.state.map import MapGraph
from ticket_to_ride.engine.state.views import PlayerView

_REPO = Path(__file__).resolve().parents[2]


def _load_research_module(name: str):
    path = _REPO / "operations" / "research" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


map_eval = _load_research_module("map_eval")
bot_lab = _load_research_module("bot_lab")


class _StubInterface:
    def set_player(self, player):
        self.player = player


def _country_fixture_path():
    return write_bundle(
        routes=[
            ("A", "B", 2, "2X"),
            ("B", "C", 2, "2X"),
            ("A", "X (A)", 1, "1X"),
            ("C", "X (C)", 1, "1X"),
        ],
        tickets=[("A", {"country": "X"}, 7)],
        countries={"X (A)": "X", "X (C)": "X"},
        map_id="country_fixture",
    )


def _setup_players(map_path: Path):
    context = GameContext(["p0", "p1"], map_name=str(map_path), seed=7)
    players = [
        Player("p0", _StubInterface(), "p0", "red"),
        Player("p1", _StubInterface(), "p1", "blue"),
    ]
    for player in players:
        player.attach(context, players)
    tickets = load_tickets(map_path)
    players[0]._Player__tickets.extend(tickets)
    return context, players, tickets[0]


class CountryEndpointTests(unittest.TestCase):
    def test_resolve_endpoint_returns_group_or_singleton(self) -> None:
        map_graph = MapGraph(player_count=2, map_name=str(_country_fixture_path()))
        self.assertEqual(map_graph.resolve_endpoint("A"), frozenset({"A"}))
        self.assertEqual(map_graph.resolve_endpoint("X"), frozenset({"X (A)", "X (C)"}))

    def test_country_ticket_completes_via_any_leaf(self) -> None:
        map_path = _country_fixture_path()
        context, players, ticket = _setup_players(map_path)
        map_graph = context.get_map()
        leaf_route = map_graph.route_by_id("A-X_(A)-1")
        map_graph.claim_route(leaf_route, "p0")

        players[0].check_ticket_completion()

        self.assertTrue(ticket.is_completed)
        self.assertTrue(map_graph.are_connected("p0", "A", "X"))
        view = PlayerView("p0", context, players)
        self.assertTrue(view.is_connected("A", "X"))

    def test_cheapest_connection_to_country_uses_nearest_leaf(self) -> None:
        map_graph = MapGraph(player_count=2, map_name=str(_country_fixture_path()))
        culled = map_graph.culled_map_for("p0")
        self.assertEqual(culled.cheapest_connection("B", "X"), 3)
        self.assertEqual(culled.cheapest_connection("A", "X"), 1)
        self.assertEqual(culled.cheapest_connection("X", "A"), 1)

    def test_cannot_transit_through_country(self) -> None:
        map_path = write_bundle(
            routes=[
                ("A", "X (A)", 1, "1X"),
                ("X (C)", "C", 1, "1X"),
                ("A", "C", 5, "5X"),
            ],
            tickets=[("A", "C", 5)],
            countries={"X (A)": "X", "X (C)": "X"},
            map_id="no_transit",
        )
        map_graph = MapGraph(player_count=2, map_name=str(map_path))
        culled = map_graph.culled_map_for("p0")
        self.assertEqual(culled.cheapest_connection("A", "C"), 5)

        map_graph.claim_route(map_graph.route_by_id("A-X_(A)-1"), "p0")
        map_graph.claim_route(map_graph.route_by_id("X_(C)-C-1"), "p0")
        culled_after = map_graph.culled_map_for("p0")
        self.assertFalse(culled_after.connected("A", "C"))
        self.assertEqual(culled_after.cheapest_connection("A", "C"), 5)

    def test_country_ticket_impossible_when_all_leaves_blocked(self) -> None:
        map_path = _country_fixture_path()
        context, players, ticket = _setup_players(map_path)
        map_graph = context.get_map()
        map_graph.claim_route(map_graph.route_by_id("A-X_(A)-1"), "p1")
        map_graph.claim_route(map_graph.route_by_id("C-X_(C)-1"), "p1")

        players[0].check_ticket_completion()

        self.assertTrue(ticket.is_impossible)
        view = PlayerView("p0", context, players)
        self.assertIsNone(view.culled_map().closest_pair("A", "X"))

    def test_closest_pair_returns_concrete_names(self) -> None:
        map_graph = MapGraph(player_count=2, map_name=str(_country_fixture_path()))
        culled = map_graph.culled_map_for("p0")
        self.assertEqual(culled.closest_pair("B", "X"), ("B", "X (A)"))

    def test_country_to_country_queries(self) -> None:
        map_path = write_bundle(
            routes=[
                ("A", "B", 2, "2X"),
                ("A", "X (A)", 1, "1X"),
                ("B", "Y (B)", 3, "3X"),
                ("A", "Y (A)", 4, "4X"),
            ],
            tickets=[({"country": "X"}, {"country": "Y"}, 6)],
            countries={"X (A)": "X", "Y (A)": "Y", "Y (B)": "Y"},
            map_id="two_countries",
        )
        map_graph = MapGraph(player_count=2, map_name=str(map_path))
        culled = map_graph.culled_map_for("p0")
        self.assertEqual(culled.cheapest_connection("X", "Y"), 5)
        self.assertEqual(culled.closest_pair("X", "Y"), ("X (A)", "Y (A)"))
        self.assertFalse(culled.connected("X", "Y"))

        map_graph.claim_route(map_graph.route_by_id("A-X_(A)-1"), "p0")
        map_graph.claim_route(map_graph.route_by_id("A-Y_(A)-1"), "p0")
        self.assertTrue(map_graph.are_connected("p0", "X", "Y"))
        self.assertEqual(map_graph.culled_map_for("p0").cheapest_connection("X", "Y"), 0)

    def test_research_ticket_helpers_handle_country_tickets(self) -> None:
        map_path = _country_fixture_path()
        context, players, ticket = _setup_players(map_path)
        map_graph = context.get_map()
        r_leaf = map_graph.route_by_id("A-X_(A)-1")
        r_extra = map_graph.route_by_id("A-B-1")
        map_graph.claim_route(r_leaf, "p0")
        map_graph.claim_route(r_extra, "p0")
        players[0].check_ticket_completion()
        self.assertTrue(ticket.is_completed)

        claimed = map_graph.get_claimed_routes("p0")
        self.assertEqual(map_eval._ticket_bridges(players[0], claimed, map_graph), 1)

        context.action_log.append(("p0", ClaimRoute(r_leaf.route_id, "X", 0)))
        context.action_log.append(("p0", ClaimRoute(r_extra.route_id, "X", 0)))

        class _FakeHarness:
            def __init__(self, ctx, plrs):
                self.game = type("_Game", (), {"context": ctx})()
                self.players = plrs

        events = bot_lab.claim_events(_FakeHarness(context, players), "t", "opp", 1)
        by_route = {e["route_id"]: e["critical_for"] for e in events if e["player"] == "p0"}
        self.assertEqual(by_route[r_leaf.route_id], ["A→X"])
        self.assertEqual(by_route[r_extra.route_id], [])

    def test_qualifier_bot_finishes_switzerland(self) -> None:
        harness = initialize_game([QualifierBot(), QualifierBot()], map_name="switzerland", seed=7)
        harness.play()
        self.assertEqual(len(harness.game.context.scores), 2)


if __name__ == "__main__":
    unittest.main()
