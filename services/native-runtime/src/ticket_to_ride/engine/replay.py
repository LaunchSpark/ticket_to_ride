"""Deterministic replay: a (seed, action sequence) pair rebuilds a game.

record_of(game) captures the record after (or during) a game whose players
chose through the act() interface; replay_game(record) reconstructs the
identical final state by scripting those actions back through the engine
with the same RNG seed.
"""
from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
from typing import List, Tuple

from ticket_to_ride.engine.actions import (
    AbortTunnel, Action, ClaimRoute, DrawBlind, DrawFaceUp, DrawTickets,
    KeepTickets, Pass, PayTunnel, TakePassenger,
)
from ticket_to_ride.engine.game import Game
from ticket_to_ride.engine.player import Player
from ticket_to_ride.engine.state.game_context import GameContext
from ticket_to_ride.engine.state.map_bundle import MapBundle, load_bundle

_ACTION_TYPES = {
    cls.__name__: cls
    for cls in (
        Pass, DrawBlind, DrawFaceUp, ClaimRoute, DrawTickets, KeepTickets,
        PayTunnel, AbortTunnel, TakePassenger,
    )
}


def action_to_dict(action: Action) -> dict:
    return {"type": type(action).__name__, **asdict(action)}


def action_from_dict(data: dict) -> Action:
    data = dict(data)
    cls = _ACTION_TYPES[data.pop("type")]
    if "indices" in data:
        data["indices"] = tuple(data["indices"])
    if "extra" in data:
        data["extra"] = tuple((str(color), int(count)) for color, count in data["extra"])
    return cls(**data)


@dataclass
class GameRecord:
    seed: int
    map_name: str
    player_ids: List[str]
    actions: List[Tuple[str, Action]]
    rules_fingerprint: str | None = None

    def to_dict(self) -> dict:
        payload = {
            "seed": self.seed,
            "mapName": self.map_name,
            "playerIds": list(self.player_ids),
            "actions": [
                {"playerId": player_id, **action_to_dict(action)}
                for player_id, action in self.actions
            ],
        }
        if self.rules_fingerprint is not None:
            payload["rulesFingerprint"] = self.rules_fingerprint
        return payload

    @classmethod
    def from_dict(cls, data: dict) -> "GameRecord":
        actions = []
        for row in data["actions"]:
            row = dict(row)
            player_id = row.pop("playerId")
            actions.append((player_id, action_from_dict(row)))
        return cls(
            seed=data["seed"],
            map_name=data["mapName"],
            player_ids=list(data["playerIds"]),
            actions=actions,
            rules_fingerprint=data.get("rulesFingerprint"),
        )


class ScriptedBot:
    """Feeds back a recorded action stream; never consults the view."""

    def __init__(self, script: List[Action]):
        self._script = deque(script)

    def set_player(self, player):
        self.player = player

    def act(self, view, legal_actions):
        return self._script.popleft()


class _SilentLogger:
    def record_turn(self, *args, **kwargs):
        return None


def record_of(game: Game) -> GameRecord:
    context = game.context
    return GameRecord(
        seed=context.seed,
        map_name=context.get_map().map_name,
        player_ids=[p.player_id for p in game.players],
        actions=list(context.action_log),
        rules_fingerprint=context.rules.fingerprint(),
    )


def verify_record_fingerprint(
    record: GameRecord, bundle: MapBundle | None = None
) -> MapBundle:
    """Resolve ``bundle`` for ``record`` and reject mismatched rules fingerprints."""
    resolved_bundle = bundle if bundle is not None else load_bundle(record.map_name)
    if record.rules_fingerprint is not None:
        actual = resolved_bundle.rules.fingerprint()
        if record.rules_fingerprint != actual:
            raise ValueError(
                f"rules fingerprint mismatch for map {record.map_name!r}: "
                f"record has {record.rules_fingerprint!r}, loaded bundle has {actual!r}"
            )
    return resolved_bundle


def _build_replay_game(
    record: GameRecord, bundle: MapBundle | None = None
) -> Game:
    resolved_bundle = verify_record_fingerprint(record, bundle=bundle)
    scripts = {
        player_id: [a for owner, a in record.actions if owner == player_id]
        for player_id in record.player_ids
    }
    players = [
        Player(player_id, ScriptedBot(scripts[player_id]), player_id, "gray")
        for player_id in record.player_ids
    ]
    context = GameContext(
        record.player_ids,
        map_name=record.map_name,
        seed=record.seed,
        bundle=resolved_bundle,
    )
    return Game(context, players, _SilentLogger(), 0)


def replay_game(record: GameRecord, bundle: MapBundle | None = None) -> Game:
    game = _build_replay_game(record, bundle=bundle)
    game.play()
    return game


def replay_to_turn(
    record: GameRecord, turn_count: int, bundle: MapBundle | None = None
) -> Game:
    """Rebuild the game state as of the start of turn `turn_count`.

    That is: setup plus the first `turn_count` full turns — the state the
    logger snapshotted at slider step `turn_count`. Deterministic given the
    record (same seed, same scripted actions).
    """
    game = _build_replay_game(record, bundle=bundle)
    game.setup()
    for _ in range(turn_count):
        game.next_turn()
        game._score_game(False)
    return game
