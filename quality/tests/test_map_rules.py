import unittest

from external.bots.qualifier_bot import QualifierBot
from quality.tests.fixtures.bundles import write_bundle
from ticket_to_ride.engine.game import Game
from ticket_to_ride.engine.player import Player
from ticket_to_ride.engine.state.decks import DestinationTicket
from ticket_to_ride.engine.state.game_context import GameContext
from ticket_to_ride.engine.state.map import MapGraph
from ticket_to_ride.engine.state.views import PlayerView


class _StubInterface:
    def set_player(self, player):
        self.player = player


def _build_game(routes, tickets=(), rules=None, player_ids=("p0", "p1")):
    path = write_bundle(routes, tickets=tickets, rules=rules)
    context = GameContext(list(player_ids), map_name=str(path), seed=7)
    players = [
        Player(pid, _StubInterface(), pid, "red" if i == 0 else "blue")
        for i, pid in enumerate(player_ids)
    ]
    game = Game(context, players, logger=None, round_number=0)
    return game


def _completed_ticket(city1: str, city2: str, value: int) -> DestinationTicket:
    ticket = DestinationTicket(city1, city2, value)
    ticket.is_completed = True
    return ticket


class MapRuleTests(unittest.TestCase):
    def test_two_player_game_blocks_second_half_of_double_route_for_everyone(self) -> None:
        game_map = MapGraph(player_count=2)
        first = next(route for route in game_map.routes if route.route_id == "Seattle-Portland-1")
        second = next(route for route in game_map.routes if route.route_id == "Seattle-Portland-2")

        game_map.claim_route(first, "bot_1")

        self.assertFalse(game_map.is_route_claimable(second, "bot_1"))
        self.assertFalse(game_map.is_route_claimable(second, "bot_2"))
        self.assertNotIn(second, game_map.get_available_routes("bot_2"))
        with self.assertRaises(ValueError):
            game_map.claim_route(second, "bot_2")

    def test_four_player_game_allows_other_player_to_claim_parallel_route(self) -> None:
        game_map = MapGraph(player_count=4)
        first = next(route for route in game_map.routes if route.route_id == "Seattle-Portland-1")
        second = next(route for route in game_map.routes if route.route_id == "Seattle-Portland-2")

        game_map.claim_route(first, "bot_1")

        self.assertFalse(game_map.is_route_claimable(second, "bot_1"))
        self.assertTrue(game_map.is_route_claimable(second, "bot_2"))
        game_map.claim_route(second, "bot_2")
        self.assertEqual(second.claimed_by, "bot_2")

    def test_same_player_cannot_claim_both_halves_of_double_route(self) -> None:
        game_map = MapGraph(player_count=4)
        first = next(route for route in game_map.routes if route.route_id == "Boston-Montreal-1")
        second = next(route for route in game_map.routes if route.route_id == "Boston-Montreal-2")

        game_map.claim_route(first, "bot_1")

        self.assertFalse(game_map.is_route_claimable(second, "bot_1"))
        with self.assertRaises(ValueError):
            game_map.claim_route(second, "bot_1")


class MapRulesScoringAndEndgameTests(unittest.TestCase):
    def test_custom_score_table_is_used(self) -> None:
        game = _build_game(
            [("A", "B", 1, "1R"), ("B", "C", 2, "2X")],
            rules={"score_table": {"1": 5, "2": 9}},
        )
        route = game.context.get_map().route_by_id("B-C-1")
        game.context.get_map().claim_route(route, "p0")
        game._score_game(False)

        self.assertEqual(game.context.score_parts["p0"]["routes"], 9)
        self.assertEqual(game.context.scores["p0"], 9)
        self.assertEqual(Game.SCORE_TABLE[2], 2)

    def test_pieces_come_from_rules(self) -> None:
        game = _build_game(
            [("A", "B", 1, "1R"), ("B", "C", 2, "2X")],
            rules={"pieces": {"train": 12}},
        )
        self.assertEqual(game.players[0].trains_remaining, 12)
        self.assertEqual(game.players[0].pieces_remaining, {"train": 12})
        self.assertIsNot(game.players[0].pieces_remaining, game.players[1].pieces_remaining)

        standalone = Player("solo", _StubInterface(), "solo", "green")
        self.assertEqual(standalone.pieces_remaining, {"train": 45})
        self.assertEqual(standalone.trains_remaining, 45)
        standalone.trains_remaining = 30
        self.assertEqual(standalone.pieces_remaining["train"], 30)

    def test_endgame_trigger_from_rules(self) -> None:
        game = _build_game(
            [("A", "B", 1, "1R"), ("B", "C", 2, "2X")],
            rules={"endgame": {"trigger_pieces_remaining": 5}},
        )
        self.assertFalse(game._is_game_over())
        game.players[0].trains_remaining = 6
        self.assertFalse(game._is_game_over())
        game.players[0].trains_remaining = 5
        self.assertTrue(game._is_game_over())

    def test_globetrotter_bonus(self) -> None:
        game = _build_game(
            [("A", "B", 1, "1R"), ("B", "C", 2, "2X")],
            rules={"endgame": {"bonuses": [{"type": "globetrotter", "points": 15}]}},
        )
        game.players[0].get_tickets().extend([
            _completed_ticket("A", "B", 3),
            _completed_ticket("B", "C", 4),
        ])
        game.players[1].get_tickets().append(_completed_ticket("A", "C", 5))
        game._score_game(False)

        self.assertEqual(game.context.score_parts["p0"]["globetrotter"], 15)
        self.assertNotIn("longest_path", game.context.score_parts["p0"])
        self.assertEqual(game.context.score_parts["p1"]["globetrotter"], 0)

    def test_globetrotter_tie_and_zero_completed(self) -> None:
        game = _build_game(
            [("A", "B", 1, "1R"), ("B", "C", 2, "2X")],
            rules={"endgame": {"bonuses": [{"type": "globetrotter", "points": 15}]}},
        )
        game._score_game(False)
        self.assertEqual(game.context.score_parts["p0"]["globetrotter"], 0)
        self.assertEqual(game.context.score_parts["p1"]["globetrotter"], 0)

        game.players[0].get_tickets().append(_completed_ticket("A", "B", 3))
        game.players[1].get_tickets().append(_completed_ticket("B", "C", 4))
        game._score_game(False)
        self.assertEqual(game.context.score_parts["p0"]["globetrotter"], 15)
        self.assertEqual(game.context.score_parts["p1"]["globetrotter"], 15)

    def test_longest_path_bonus_awards_holder_only_when_non_empty(self) -> None:
        game = _build_game(
            [("A", "B", 1, "1R"), ("B", "C", 2, "2X")],
            rules={"endgame": {"bonuses": [{"type": "longest_path", "points": 10}]}},
        )
        game._score_game(False)
        self.assertEqual(game.context.score_parts["p0"]["longest_path"], 0)
        self.assertEqual(game.context.score_parts["p1"]["longest_path"], 0)

        route = game.context.get_map().route_by_id("B-C-1")
        game.context.get_map().claim_route(route, "p0")
        game.players[0].update_longest_path(route)
        game._score_game(False)
        self.assertEqual(game.context.score_parts["p0"]["longest_path"], 10)
        self.assertEqual(game.context.score_parts["p1"]["longest_path"], 0)

    def test_scores_equal_sum_of_parts(self) -> None:
        game = _build_game(
            [("A", "B", 1, "1R"), ("B", "C", 2, "2X")],
            rules={
                "score_table": {"1": 5, "2": 9},
                "endgame": {
                    "bonuses": [
                        {"type": "longest_path", "points": 10},
                        {"type": "globetrotter", "points": 15},
                    ]
                },
            },
        )
        route = game.context.get_map().route_by_id("B-C-1")
        game.context.get_map().claim_route(route, "p0")
        game.players[0].update_longest_path(route)
        game.players[0].get_tickets().extend([
            _completed_ticket("A", "B", 4),
            DestinationTicket("A", "C", 7),
        ])
        impossible = DestinationTicket("A", "C", 3)
        impossible.is_impossible = True
        game.players[1].get_tickets().append(impossible)

        for penalize in (False, True):
            game._score_game(penalize)
            for pid, parts in game.context.score_parts.items():
                self.assertEqual(game.context.scores[pid], sum(parts.values()))
        self.assertEqual(game.context.score_parts["p0"], {
            "routes": 9,
            "tickets": 4 - 7,
            "longest_path": 10,
            "globetrotter": 15,
        })

    def test_player_view_rules_and_qualifier_bot_score_table(self) -> None:
        game = _build_game(
            [("A", "B", 1, "1R"), ("B", "C", 2, "2X")],
            rules={"score_table": {"1": 5, "2": 99}},
        )
        view = PlayerView("p0", game.context, game.players)
        self.assertEqual(view.rules, game.context.rules)
        bot = QualifierBot()
        bot._prime_view(view)
        route = view.route_by_id("B-C-1")
        self.assertEqual(bot._route_points(route), 99)


