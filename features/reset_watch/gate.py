# Watches for the daily and Infinite Multiverse resets while a player stays connected.

import threading
from typing import Callable, NamedTuple

import clock
from core import daily_reset
from core.connection import Connection
from features.multiverse import rules as multiverse_rules

CHECK_SECONDS = 5    # how often the clock is checked, so a screen refreshes soon after a reset


# What watching needs from the rest of the server.
class WatchServices(NamedTuple):
    connected: Callable[[], bool]    # () -> whether the player is still logged in
    new_day: Callable[[], None]      # refreshes what a new day changes
    new_period: Callable[[], None]   # refreshes what a new Infinite Multiverse period changes


# The numbers of the current day and Multiverse period.
def _marks() -> tuple:
    now = int(clock.time())
    return daily_reset.day_index(now), multiverse_rules.current_period(now)


# One player's reset watch.
class ResetWatch:
    # `player` is the connection; `services` refresh the screens.
    def __init__(self, player: Connection, services: WatchServices) -> None:
        self._player = player        # the connection watched
        self._services = services    # the refreshes
        self._started = False        # only one watch runs per connection
        self._seen = (0, 0)          # the day and Multiverse period last seen

    # Starts watching in the background, once, for a logged-in player.
    def start(self) -> None:
        if self._started or not self._player.account_id:
            return
        self._started = True
        threading.Thread(target=self._watch, daemon=True).start()

    # Checks the clock until the player leaves, refreshing after each reset. A failed refresh is only logged.
    def _watch(self) -> None:
        self._seen = _marks()
        while self._services.connected():
            clock.sleep(CHECK_SECONDS)
            try:
                self._check()
            except Exception as error:
                self._player.log(f"[gate] reset watch failed: {error}")

    # Refreshes what changed since the last check. A reset counts as seen even if its refresh then fails.
    def _check(self) -> None:
        current = _marks()
        if current == self._seen:
            return
        new_day, new_period = current[0] != self._seen[0], current[1] != self._seen[1]
        self._seen = current
        self._player.log(f"[gate] reset boundary passed for {self._player.account_id} (day {new_day}, Multiverse "
                         f"period {new_period}): pushing the refreshed state")
        if new_day:
            self._services.new_day()
        if new_period:
            self._services.new_period()
