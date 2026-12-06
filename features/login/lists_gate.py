# The login screens on the game server: the game asks once after logging in, and every screen is filled.

from typing import Callable

from core.connection import Connection
from core.router import Request, Router
from core.results import OK


# One player's login screens.
class LoginLists:
    # `player` is the connection; `steps()` gives every screen's push, in the order the game must receive them.
    def __init__(self, player: Connection, steps: Callable[[], list]) -> None:
        self._player = player    # the connection these fill
        self._steps = steps      # the pushes, in order

    # Tells `router` which message asks for the screens.
    def register(self, router: Router) -> None:
        router.add("c2gs_roleinfo", self._on_role_info)

    # Runs every step, then answers. Each step handles its own errors.
    def _on_role_info(self, request: Request) -> None:
        for step in self._steps():
            step()
        self._player.reply(request, {"errcode": OK})
