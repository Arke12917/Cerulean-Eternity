# Sends each scene call from the game (c2gs_call_scene) to the features that handle its method.
# Unlike messages, a scene method can have several handlers, which run in the order they were added.

from typing import Callable, Optional, Union

from core.router import Request

# Scene calls that are not logged as received: a script may send one every frame, and the handler logs each change itself.
QUIET_METHODS = frozenset({"set_sync_save_var"})
STOP = True    # a handler returns this to stop the later handlers: the scene call is dealt with


# One scene call. A handler may set `method` to None to cancel the handlers that come after it, which then see no method.
class SceneCall:
    # A call of `method` (such as "fight_end"), carried by the c2gs_call_scene message `request`.
    def __init__(self, method: Optional[str], request: Request) -> None:
        self.method = method      # the scene method's name, which handlers may clear
        self.request = request    # the message, with its body and answer tag

    # The message's body.
    @property
    def body(self):
        return self.request.body


Handler = Callable[[SceneCall], Optional[bool]]    # a function that takes a scene call and may return STOP


# The scene call handlers of one connection.
class SceneRouter:
    # Starts empty. Each connection has its own, as its handlers act for that one player.
    def __init__(self) -> None:
        self._handlers: list = []    # (the method names it takes, or None for every method, its function), in order

    # Makes `handler` take the scene calls of `methods`: one name, several, or None for every call.
    # Handlers run in the order added, so one that must come first is added first.
    def add(self, methods: Union[str, tuple, None], handler: Handler) -> None:
        names = None if methods is None else frozenset((methods,) if isinstance(methods, str) else methods)
        self._handlers.append((names, handler))

    # Runs the handlers that take `call`, in order, until one returns STOP. Returns whether one did.
    def run(self, call: SceneCall) -> bool:
        for names, handler in self._handlers:
            if (names is None or call.method in names) and handler(call):
                return True
        return False
