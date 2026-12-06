# The developer commands the game server answers.

from typing import Callable

from core import seri
from core.connection import Connection
from core.router import Request, Router


# One player's developer commands.
class DeveloperCommands:
    # `player` is the connection; `buy_pass_by_key` unlocks the battle pass a store product key names.
    # `skip_intro` marks the new player intro as passed and tells whether it had anything left.
    def __init__(self, player: Connection, buy_pass_by_key: Callable, skip_intro: Callable) -> None:
        self._player = player    # the connection these belong to
        # Command name -> what runs it, given its arguments. The battle pass purchase unlocks the paid pass for any logged-in player
        # (on the list of bugs to fix). "skip_newbie_guide" is what the debug panel's Skip Prologue button sends.
        self._commands = {"recharge_sdkkey": lambda args: buy_pass_by_key(args.get("sdk_key")),
                          "skip_newbie_guide": lambda args: self._skip_intro(skip_intro)}

    # Tells `router` which messages are developer commands.
    def register(self, router: Router) -> None:
        router.add("c2gs_execute_instruct", self._on_command)

    # Skips the new player intro; the game only learns that at its next login, so the answer says to log in again.
    def _skip_intro(self, skip_intro: Callable) -> str:
        if skip_intro():
            return "intro skipped: log in again"
        return "nothing to skip"

    # The command's arguments, a table packed in the game's own format. Unreadable ones count as none.
    def _arguments(self, command: str, packed) -> dict:
        try:
            decoded = seri.unpack(packed or "")
            if decoded and isinstance(decoded[0], dict):
                return decoded[0]
        except Exception as error:
            self._player.log(f"[gate] GM args_map decode failed for {command!r}: {error}")
        return {}

    # Runs a command and answers with its result as text. A failing command answers with the error.
    def _on_command(self, request: Request) -> None:
        body = request.body or {}
        command = body.get("instruct", "") or ""
        args = self._arguments(command, body.get("args_map", ""))
        run = self._commands.get(command)
        try:
            result = run(args) if run else f"not implemented: {command}"
        except Exception as error:
            result = f"error: {command}: {error}"
        self._player.log(f"[gate] GM instruct={command!r} args={args!r} -> {result!r}")
        self._player.reply(request, {"result": str(result)})
