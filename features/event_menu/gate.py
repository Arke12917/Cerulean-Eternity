# The event menu on the game server: the list of open activities sent at login.

from typing import Callable

import clock
from core import daily_reset
from core.connection import Connection
from features.event_menu import data
from features.multiverse import rules as multiverse_rules


# Sends every activity to `player` as open. An error is only logged.
def push_activities(player: Connection) -> None:
    try:
        now = int(clock.time())
        entries = []
        for activity in data.ACTIVITIES:
            length = data.LENGTHS.get(activity)
            opens = now if length is None else now + (data.OPEN_DAYS - length) * daily_reset.DAY_SECONDS
            entries.append({"id": activity, "open_time": opens, "is_forbid": 0, "is_end": 0})
        player.push("gs2c_routine_activity_list", {"activitys": entries, "ban_activity_list": []})
        player.log(f"[gate] pushed gs2c_routine_activity_list ({len(entries)} activities)")
    except Exception as error:
        player.log(f"[gate] push routine_activity_list failed: {error}")


# Sends the open modes, with the co-op mode if the account has it, and then joins its lobby.
# An error is only logged.
def push_open_modes(player: Connection, coop_enabled: Callable[[], bool], coop_mode: dict,
                    join_coop: Callable[[], None]) -> None:
    try:
        modes = [data.CHARACTER_TUTORIAL_MODE, data.TOME_OF_FATE_MODE,
                 {"acty_type": multiverse_rules.ACTY_TYPE, "acty_id": 0}]
        if coop_enabled():
            modes.append(coop_mode)
        player.push("gs2c_acty_open_list", {"acty_infos": modes})
        player.log(f"[gate] pushed gs2c_acty_open_list ({len(modes)} modes)")
        if coop_enabled():
            join_coop()
    except Exception as error:
        player.log(f"[gate] push acty_open_list failed: {error}")
