from __future__ import annotations

import unittest
from types import SimpleNamespace

from external.bots.random_bot import RandomBot
from external.bots.example_bot import ExampleBot

from notebook_harness.game_runner import initialize_game
from ticket_to_ride.engine.actions import DrawBlind, DrawFaceUp


class ExampleBotTests(unittest.TestCase):
    def test_example_bot_plays_a_full_game_without_faulting(self) -> None:
        harness_game = initialize_game([ExampleBot(), RandomBot()])

        harness_game.play()

        self.assertGreater(harness_game.snapshot_count(), 0)

        example_player = harness_game.players[0]
        # The initial offer logic keeps at least the best pair.
        self.assertGreaterEqual(len(example_player.get_tickets()), 2)
        # A planning bot that survives a whole game should have claimed
        # something toward its tickets.
        claimed = harness_game.game.context.get_map().get_claimed_routes("bot_0")
        self.assertGreater(len(claimed), 0)

    def test_example_bot_initial_offer_keeps_a_ticket_pair(self) -> None:
        from ticket_to_ride.engine.actions import legal_keep_actions
        from ticket_to_ride.engine.state.views import PlayerView

        example_bot = ExampleBot()
        harness_game = initialize_game([example_bot, RandomBot()])
        game = harness_game.game
        player = game.players[0]
        # Tickets are normally dealt when play() starts; wire the context up
        # manually so the offer can be driven directly.
        player.attach(game.context, game.players)

        offer = game.context.get_ticket_deck().deal_unique(3)
        view = PlayerView(
            player.player_id, game.context, game.players,
            decision="keep_tickets", ticket_offer=offer,
        )
        choice = example_bot.act(view, legal_keep_actions(len(offer), 2))
        kept = [offer[i] for i in choice.indices]

        # Fresh board: everything is viable, so the pair logic keeps the best
        # two (plus optionally a cheap third).
        self.assertGreaterEqual(len(kept), 2)
        self.assertLessEqual(len(kept), 3)
        for ticket in kept:
            self.assertIn(ticket, offer)

    def _draw_choice(
        self,
        *,
        planned,
        needs,
        odds,
        actions,
        decision: str = "turn",
        bot_cls: type[ExampleBot] = ExampleBot,
    ):
        bot = bot_cls()
        view = SimpleNamespace(decision=decision, draw_odds=lambda: odds)
        bot._view = view
        bot._replan = lambda: setattr(bot, "_planned_routes", planned) or planned
        bot._card_needs = lambda: needs
        return bot._draw_action(view, actions)

    def test_takes_face_up_locomotive_when_chasing_one_color(self) -> None:
        choice = self._draw_choice(
            planned=[SimpleNamespace(length=6, payment_colors=lambda: {"R"})],
            needs={"R": 4},
            odds={"R": 0.10, "L": 0.12},
            actions=[DrawBlind(), DrawFaceUp(0, "L"), DrawFaceUp(1, "G")],
        )
        self.assertEqual(choice, DrawFaceUp(0, "L"))

    def test_draws_blind_when_many_colors_needed(self) -> None:
        choice = self._draw_choice(
            planned=[SimpleNamespace(length=6, payment_colors=lambda: {"R"})],
            needs={"R": 1, "B": 1, "U": 1, "G": 1, "O": 1},
            odds={"R": 0.1, "B": 0.1, "U": 0.1, "G": 0.1, "O": 0.1, "L": 0.12},
            actions=[DrawBlind(), DrawFaceUp(0, "L"), DrawFaceUp(1, "Y")],
        )
        self.assertEqual(choice, DrawBlind())

    def test_skips_locomotive_when_longest_route_covered(self) -> None:
        choice = self._draw_choice(
            planned=[
                SimpleNamespace(length=6, payment_colors=lambda: {"R"}),
                SimpleNamespace(length=3, payment_colors=lambda: {"B"}),
            ],
            needs={"R": 0, "B": 2},
            odds={"R": 0.10, "B": 0.10, "L": 0.12},
            actions=[DrawBlind(), DrawFaceUp(0, "L"), DrawFaceUp(1, "G")],
        )
        self.assertEqual(choice, DrawBlind())

    def test_never_on_second_pick(self) -> None:
        choice = self._draw_choice(
            planned=[SimpleNamespace(length=6, payment_colors=lambda: {"R"})],
            needs={"R": 4},
            odds={"R": 0.10, "L": 0.12},
            actions=[DrawBlind(), DrawFaceUp(0, "L"), DrawFaceUp(1, "G")],
            decision="draw_second",
        )
        self.assertEqual(choice, DrawBlind())

    def test_flag_off_restores_old_behavior(self) -> None:
        class BaselineExampleBot(ExampleBot):
            TAKE_FACE_UP_LOCOMOTIVES = False

        choice = self._draw_choice(
            planned=[SimpleNamespace(length=6, payment_colors=lambda: {"R"})],
            needs={"R": 4},
            odds={"R": 0.10, "L": 0.12},
            actions=[DrawBlind(), DrawFaceUp(0, "L"), DrawFaceUp(1, "G")],
            bot_cls=BaselineExampleBot,
        )
        self.assertEqual(choice, DrawBlind())

    def test_route_points_follow_map_table(self) -> None:
        bot = ExampleBot()
        bot._view = SimpleNamespace(rules=SimpleNamespace(score_table={10: 41}))
        route = SimpleNamespace(length=10)
        self.assertEqual(bot._route_points(route), 41)


if __name__ == "__main__":
    unittest.main()
