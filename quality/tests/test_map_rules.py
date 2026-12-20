import random
import unittest

from external.bots.qualifier_bot import QualifierBot
from quality.tests.fixtures.bundles import write_bundle
from ticket_to_ride.engine.actions import DrawTickets, legal_turn_actions
from ticket_to_ride.engine.game import Game
from ticket_to_ride.engine.player import Player
from ticket_to_ride.engine.state.decks import DestinationTicket, TrainCardDeck
from ticket_to_ride.engine.state.game_context import GameContext
from ticket_to_ride.engine.state.map import MapGraph
from ticket_to_ride.engine.state.map_bundle import DeckSpec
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


class _RecordingTicketBot:
    def __init__(self, draw_on_turn: bool = False):
        self.draw_on_turn = draw_on_turn
        self.keep_records = []

    def set_player(self, player):
        self.player = player

    def act(self, view, legal_actions):
        if view.decision == "keep_tickets":
            self.keep_records.append((view.ticket_offer, list(legal_actions)))
            return legal_actions[0]
        if view.decision == "turn" and self.draw_on_turn and DrawTickets() in legal_actions:
            return DrawTickets()
        return legal_actions[0]


class _NullLogger:
    def record_turn(self, *args, **kwargs):
        return None


class MapRulesDeckAndTicketTests(unittest.TestCase):
    def test_deck_counts_and_market_from_spec(self):
        deck = TrainCardDeck(
            rng=random.Random(1),
            spec=DeckSpec(counts={"R": 6, "L": 2}, market_size=3, mulligan_at_locomotives=2),
        )
        self.assertEqual(deck.counts, {"R": 6, "L": 2})
        self.assertEqual(deck.market_size, 3)
        self.assertEqual(deck.mulligan_at_locomotives, 2)
        self.assertEqual(len(deck.get_face_up()), 3)
        self.assertEqual(len(deck) + len(deck.get_discard_pile()) + 3, 8)
        self.assertLess(deck.get_face_up().count("L"), 2)

        # Unsolvable market (1 R, 3 L with mulligan at 2 in size 3) terminates cleanly
        unsolvable = TrainCardDeck(
            rng=random.Random(1),
            spec=DeckSpec(counts={"R": 1, "L": 3}, market_size=3, mulligan_at_locomotives=2),
        )
        self.assertEqual(len(unsolvable.get_face_up()), 3)
        self.assertEqual(TrainCardDeck.COLOR_COUNTS["L"], 14)

    def test_game_context_builds_decks_in_rules_order(self):
        game = _build_game(
            [("A", "B", 1, "1R"), ("B", "C", 2, "2B")],
            rules={
                "decks": {
                    "train": {"counts": {"R": 10, "L": 2}, "market_size": 3, "mulligan_at_locomotives": 2},
                    "secondary": {"counts": {"B": 4, "L": 1}, "market_size": 2, "mulligan_at_locomotives": 2},
                }
            },
        )
        self.assertEqual(list(game.context.decks), ["train", "secondary"])
        self.assertIs(game.context.get_train_deck(), game.context.decks["train"])
        self.assertEqual(game.context.decks["secondary"].market_size, 2)
        self.assertEqual(len(game.context.decks["secondary"].get_face_up()), 2)

    def test_unknown_pool_uses_map_deck(self):
        game = _build_game(
            [("A", "B", 1, "1R"), ("B", "C", 2, "2B")],
            rules={
                "decks": {
                    "train": {
                        "counts": {"R": 20, "B": 20, "L": 4},
                        "market_size": 5,
                        "mulligan_at_locomotives": 3,
                    }
                }
            },
        )
        self.assertIs(game.context.get_train_deck(), game.context.decks["train"])
        self.assertEqual(list(game.context.decks), ["train"])

        deck = game.context.get_train_deck()
        p0_cards = [deck.draw_face_down() for _ in range(3)]
        p1_cards = [deck.draw_face_down() for _ in range(2)]
        game.players[0].get_hand().update(p0_cards)
        game.players[1].get_hand().update(p1_cards)
        game.players[1].exposed.update(p1_cards[:1])

        view = PlayerView("p0", game.context, game.players)
        pool = view.unknown_pool()
        visible = len(view.face_up_cards) + view.discard_pile.total() + 3 + 1
        self.assertEqual(sum(pool.values()), 44 - visible)
        self.assertLessEqual(set(pool.keys()), {"R", "B", "L"})

    def test_ticket_deal_and_keep_from_rules(self):
        tickets = [("A", "C", i) for i in range(1, 13)]
        path = write_bundle(
            [("A", "B", 1, "1R"), ("B", "C", 2, "2X")],
            tickets=tickets,
            rules={"tickets": {"deal": 4, "initial_keep": 3, "draw_keep": 2}},
        )
        context = GameContext(["p0", "p1"], map_name=str(path), seed=7)
        bot0 = _RecordingTicketBot(draw_on_turn=True)
        bot1 = _RecordingTicketBot(draw_on_turn=False)
        players = [
            Player("p0", bot0, "p0", "red"),
            Player("p1", bot1, "p1", "blue"),
        ]
        game = Game(context, players, logger=_NullLogger(), round_number=0)
        game.setup()

        recorded_offer, recorded_setup_legal = bot0.keep_records[0]
        self.assertEqual(len(recorded_offer), 4)
        self.assertEqual(min(len(a.indices) for a in recorded_setup_legal), 3)

        # Turn draw uses deal=4 and draw_keep=2
        game.next_turn()
        draw_offer, recorded_draw_legal = bot0.keep_records[1]
        self.assertEqual(len(draw_offer), 4)
        self.assertEqual(min(len(a.indices) for a in recorded_draw_legal), 2)

        # DrawTickets requires at least rules.tickets.deal (4) tickets in deck
        ticket_deck = context.get_ticket_deck()
        while len(ticket_deck) > 4:
            ticket_deck.deal_unique(1)
        self.assertIn(DrawTickets(), legal_turn_actions(players[0]))
        ticket_deck.deal_unique(1)
        self.assertEqual(len(ticket_deck), 3)
        self.assertNotIn(DrawTickets(), legal_turn_actions(players[0]))

    def test_initial_deal_overrides_setup_offer_only(self):
        tickets = [("A", "C", i) for i in range(1, 13)]
        path = write_bundle(
            [("A", "B", 1, "1R"), ("B", "C", 2, "2X")],
            tickets=tickets,
            rules={"tickets": {"deal": 3, "initial_deal": 5, "initial_keep": 2, "draw_keep": 1}},
        )
        context = GameContext(["p0", "p1"], map_name=str(path), seed=7)
        bot0 = _RecordingTicketBot(draw_on_turn=True)
        bot1 = _RecordingTicketBot(draw_on_turn=False)
        players = [
            Player("p0", bot0, "p0", "red"),
            Player("p1", bot1, "p1", "blue"),
        ]
        game = Game(context, players, logger=_NullLogger(), round_number=0)
        game.setup()
        setup_offer, setup_legal = bot0.keep_records[0]
        self.assertEqual(len(setup_offer), 5)
        self.assertEqual(min(len(a.indices) for a in setup_legal), 2)

        game.next_turn()
        draw_offer, draw_legal = bot0.keep_records[1]
        self.assertEqual(len(draw_offer), 3)
        self.assertEqual(min(len(a.indices) for a in draw_legal), 1)



