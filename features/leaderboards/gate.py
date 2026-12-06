# Leaderboards on the game server: answers board requests, and gives Core Area the board for its own screen.

from typing import Callable, NamedTuple

from core.connection import Connection
from core.router import Request, Router
from features.leaderboards import rules


# What leaderboards use of other features.
class LeaderboardServices(NamedTuple):
    my_uuid: Callable       # this player's id, set at login (0 before it)
    boss_points: dict       # boss stage id -> its boss, from the Echoes of the Past tables
    live_squad: Callable    # the characters in this player's last fight team


# One player's leaderboards.
class Leaderboards:
    # `player` is the connection; `services` is what the boards use of others.
    def __init__(self, player: Connection, services: LeaderboardServices) -> None:
        self._player = player        # the connection these belong to
        self._services = services    # ids, boss stages and the live squad

    # Tells `router` which messages are these, so that the list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_get_rank_list", self._on_rank_list)

    # The answer for the board `name`, as this player sees it.
    def answer(self, name: str) -> dict:
        return rules.board_answer(name, self._player.account_id or "", self._services.my_uuid() or 0,
                                  self._services.boss_points, self._services.live_squad)

    # Sends one board.
    def _on_rank_list(self, request: Request) -> None:
        name = (request.body.get("rank_name") if request.body else "") or ""
        answer = self.answer(name)
        ranking = answer["rank_list"]
        self._player.log(f"[gate] {request.name} rank_name={name!r} -> my_rank={ranking['my_rank']['rank']} "
                         f"value={ranking['my_rank']['value']} total_rank={ranking['total_rank']}")
        self._player.reply(request, answer)
