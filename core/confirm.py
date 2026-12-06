# The common "save, then answer success" kind of message.

from typing import Callable

from core.connection import Connection
from core.router import Handler, Request

# The error number for success, from the game's error table.
OK = 0


# A handler that runs `save` on the message's fields and answers "success" to `player`, as many messages do.
# A failure is only logged, and the game is told it worked either way (on the list of bugs to fix).
def confirming(player: Connection, save: Callable[[dict], None]) -> Handler:
    # Runs `save` for one `request` and answers it.
    def handle(request: Request) -> None:
        try:
            save(request.body)
        except Exception as error:
            player.log(f"[gate] {request.name} save failed: {error}")
        player.reply(request, {"errcode": OK})

    return handle
