import logging
from typing import List, Optional, Dict
from ticket_to_ride.engine.state.map import MapGraph, Route
from ticket_to_ride.engine.state.views import GlobalPrivateView, GlobalPublicView, PlayerView
from ticket_to_ride.engine.player import Player
from ticket_to_ride.engine.state.game_context import GameContext
from ticket_to_ride.logging.game_logger import GameLogger

logger = logging.getLogger(__name__)


class Game:
    #: Points awarded per claimed route, by route length (7 and 8 appear on
    #: the Europe map; 21 for 8 is the official Europe value, 18 interpolates
    #: the gap for maps that use 7).
    SCORE_TABLE: Dict[int, int] = {1: 1, 2: 2, 3: 4, 4: 7, 5: 10, 6: 15, 7: 18, 8: 21}

    def __init__(self, context: GameContext, players: List[Player], logger: GameLogger, round_number: int):
        """Create a game instance and prime the gameplay loop.

        Parameters
        ----------
        context:
            The :class:`GameContext` holding shared state such as decks and the
            game map.
        players:
            The list of :class:`Player` objects participating in this game.
        logger:
            Collector used to persist turn by turn data for later inspection.
        round_number:
            Identifier for the current round when multiple games are played.
        """
        # logging variables
        self.round_number = round_number
        self.logger = logger

        #logic variables
        self.context = context
        self.players = players
        self.turn_index = 0
        for p in players:
            p.attach(context, players)
            p.pieces_remaining = dict(context.rules.pieces)

    def setup(self) -> None:
        """Deal starting hands and initial ticket offers to every seat."""
        for p in self.players:
            p.set_context(PlayerView(p.player_id, self.context, self.players), True)

    def play(self) -> None:
        """Run the core gameplay loop until an end condition is reached."""
        self.setup()
        while not self._is_game_over():
            self.next_turn()
            self._score_game(False)
        # Final round: once a player ends a turn at or below the endgame
        # piece threshold, every player (including them) gets one last turn.
        for _ in range(len(self.players)):
            self.next_turn()
            self._score_game(False)
        self._score_game(True)

    def next_turn(self) -> None:
        """Advance the gameplay loop by executing a single player's turn."""
        player = self.current_player()
        # build and load a fresh view into the player
        player.set_context(PlayerView(player.player_id, self.context, self.players))
        self.logger.record_turn(self.round_number, player.context)

        if not self.turn_index % 15:
            logger.info("Turn %s reached", self.turn_index)
        # have that player take their turn
        player.take_turn()

        # incriment the turn counter
        self.turn_index += 1
        self.context.turn_num = self.turn_index

    def current_player(self) -> Player:
        """Return the :class:`Player` whose turn is active."""
        return self.players[self.turn_index % len(self.players)]

    def public_view(self) -> GlobalPublicView:
        """Live view of everything publicly observable at the table."""
        return GlobalPublicView(self.context, self.players)

    def private_view(self) -> GlobalPrivateView:
        """Omniscient live view (full hands and tickets); for analysis, not bots."""
        return GlobalPrivateView(self.context, self.players)

    def _is_game_over(self) -> bool:
        """Check if any player is at or below the endgame pieces threshold."""
        threshold = self.context.rules.endgame.trigger_pieces_remaining
        return any(sum(p.pieces_remaining.values()) <= threshold for p in self.players)

    @staticmethod
    def _bonus_winners(
        bonus_type: str,
        map_graph: MapGraph,
        completed_counts: Dict[str, int],
    ) -> set[str]:
        """Determine which player IDs earn the given endgame bonus."""
        if bonus_type == "longest_path":
            return {map_graph.longest_path_holder} if map_graph.longest_path_holder else set()
        if bonus_type == "globetrotter":
            best = max(completed_counts.values(), default=0)
            if best < 1:
                return set()
            return {pid for pid, count in completed_counts.items() if count == best}
        raise ValueError(f"Unknown endgame bonus type: {bonus_type!r}")

    def _score_game(self, penalize_incomplete_tickets: bool) -> None:
        """Update scores and per-category score breakdowns after each turn."""
        map_graph = self.context.get_map()
        rules = self.context.rules
        score_table = rules.score_table

        tickets_by_player = {}
        completed_counts: Dict[str, int] = {}
        for p in self.players:
            tickets = p.get_tickets()
            if tickets is None:
                raise ValueError(f"Player {p.player_id} has no tickets (NoneType)")
            tickets_by_player[p.player_id] = tickets
            completed_counts[p.player_id] = sum(1 for t in tickets if t.is_completed)

        bonus_awards = [
            (
                bonus.type,
                bonus.points,
                self._bonus_winners(bonus.type, map_graph, completed_counts),
            )
            for bonus in rules.endgame.bonuses
        ]

        for p in self.players:
            # keep every player's flag current: a claim can take the bonus away
            p.has_longest_path = (map_graph.longest_path_holder == p.player_id)
            route_score = sum(
                score_table[r.length]
                for r in map_graph.get_claimed_routes(p.player_id)
            )
            tickets = tickets_by_player[p.player_id]

            completed_ticket_values = [t.value for t in tickets if t.is_completed]
            # Impossible tickets count against the score as soon as they are
            # detected; still-pending ones only at final scoring.
            impossible_ticket_values = [t.value for t in tickets if t.is_impossible]
            pending_ticket_values = [
                t.value for t in tickets if not t.is_completed and not t.is_impossible
            ]

            ticket_score = sum(completed_ticket_values) - sum(impossible_ticket_values)
            if penalize_incomplete_tickets:
                ticket_score -= sum(pending_ticket_values)

            parts: Dict[str, int] = {
                "routes": route_score,
                "tickets": ticket_score,
            }
            for bonus_type, points, winners in bonus_awards:
                parts[bonus_type] = points if p.player_id in winners else 0
            for module in self.context.modules:
                for term in module.score_term_names:
                    parts[term] = 0
                parts.update(
                    module.score_terms(
                        self.context, p.player_id, penalize_incomplete_tickets
                    )
                )

            self.context.score_parts[p.player_id] = parts
            self.context.set_score(p.player_id, sum(parts.values()))

    def __repr__(self) -> str:
        return f"Game(turn={self.turn_index}, players={[p.player_id for p in self.players]})"
