# Sends each client message to the handler a feature registered for it.

from typing import Callable, NamedTuple, Optional


# One message from the game, bundled so that every handler takes one argument and can answer with it.
class Request(NamedTuple):
    name: str                    # the message's name in the game's protocol ("c2gs_..." means game to server)
    session_id: Optional[int]    # the game's tag for matching an answer to this message; None: no answer expected
    proto_id: int                # the message's number in the game's protocol; passed along when answering, not used
    body: dict                   # the message's fields, named as in the game's protocol


# A feature's function that deals with one message.
Handler = Callable[[Request], None]


# Picks the function for each message. Features register their own, so adding a feature changes nothing here.
class Router:
    # Starts empty. Each connection has its own router because its handlers act for that one player.
    def __init__(self) -> None:
        self._handlers: dict[str, Handler] = {}    # message name -> the one feature function that deals with it

    # Makes `handler` deal with the message `name`. A second handler is refused: two features would be claiming one message.
    def add(self, name: str, handler: Handler) -> None:
        if name in self._handlers:
            raise ValueError(f"{name} already has a handler")
        self._handlers[name] = handler

    # Runs the handler for `request`. Returns False when there is none, so the caller can deal with the message another way.
    def dispatch(self, request: Request) -> bool:
        handler = self._handlers.get(request.name)
        if handler is None:
            return False
        handler(request)
        return True
