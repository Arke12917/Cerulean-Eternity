# Keeps each leaderboard built for a few minutes, so that asking for one does not read every account each time.

import threading
from typing import Callable

# How often the boards are rebuilt, in seconds: the game's own text says "The leaderboard is updated every 5 minutes."
# (text 14501 of its English table).
REFRESH_SECONDS = 300


# The number of the rebuild period that contains `now`: boards are rebuilt when it changes.
# That happens at the same moments for every board, so a board is never older than one period.
# The next rebuild time is the same for everyone.
def period_of(now: int) -> int:
    return int(now) // REFRESH_SECONDS


# When the period after the one containing `now` starts: the next rebuild.
def next_refresh(now: int) -> int:
    return (period_of(now) + 1) * REFRESH_SECONDS


# The boards built in the current period, shared by every connection of the server.
class BoardCache:
    # Starts with no board built; `_lock` keeps a burst of requests from building one board twice.
    def __init__(self) -> None:
        self._lock = threading.Lock()    # one build at a time, so a burst of requests builds a board once
        self._boards: dict = {}          # board name -> (the period it was built in, the board)

    # The board `name` as built in the period of `now`: the saved one, or `build()` the first time in a period.
    # The caller only asks for boards that exist, so the cache stays as small as the list of real boards.
    def get(self, name: str, now: int, build: Callable[[], dict]) -> dict:
        period = period_of(now)
        with self._lock:
            saved = self._boards.get(name)
            if saved is not None and saved[0] == period:
                return saved[1]
            board = build()
            self._boards[name] = (period, board)
            return board

    # Forgets every board, so the next request builds them again (for tests).
    def clear(self) -> None:
        with self._lock:
            self._boards.clear()
