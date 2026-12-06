# The heartbeat that keeps a connection open, and the result screen's growth question, which has nothing to show.

from core import results
from core.connection import Connection
from core.router import Request, Router


# Answers one connection's basic messages.
class ConnectionBasics:
    # `player` is the connection.
    def __init__(self, player: Connection) -> None:
        self._player = player    # the connection this belongs to

    # Tells `router` which messages are answered here.
    def register(self, router: Router) -> None:
        router.add("c2gs_heartbeat", self._on_heartbeat)
        router.add("c2gs_settlement_growth_info", self._on_growth_info)

    # The game checks the connection is alive.
    def _on_heartbeat(self, request: Request) -> None:
        self._player.reply(request, {"errcode": results.OK})

    # After a stage the game asks what grew in battle; the lists of talents and battle skills are always empty.
    def _on_growth_info(self, request: Request) -> None:
        self._player.reply(request, {"talent_trees": [], "battle_skill_list": []})
