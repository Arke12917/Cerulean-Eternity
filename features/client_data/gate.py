# The game's saved settings and login pop-up windows on the game server.

import os
from typing import Callable

import gamedata
from features.roster import potential_toggle
import state_store
from core.confirm import confirming
from core.connection import Connection
from core.router import Router

# The windows opened at login, by id in the game's pop-up table: 1 is the sign-in calendar, 11 the first purchase offer.
# The game shows each only while it applies. The monthly card's daily window needs no id: the game adds it itself.
LOGIN_WINDOWS = (1, 11)


# Window id -> the story node that must be finished before it is sent (the window's condition in the game's table).
# The game never checks that itself, so a new account got the sign-in calendar and the first purchase offer in the middle
# of its tutorial. Empty, with a warning, if unreadable: then every window is sent.
def _load_window_nodes() -> dict:
    try:
        rows = gamedata.read_json(os.path.join(gamedata.DATA_DIR, "popup_nodes.json")).get("windows", {})
        return {int(window): int(node) for window, node in rows.items()}
    except Exception as error:
        print(f"[gate] WARNING: could not load popup_nodes.json: {error}; login windows are sent without their condition")
        return {}


WINDOW_NODES = _load_window_nodes()    # window id -> the node that opens it


# The windows of `windows` whose node is among the `finished` nodes; windows without a node condition always stay.
def due_windows(windows: tuple, finished: set) -> list:
    return [window for window in windows if WINDOW_NODES.get(window) is None or WINDOW_NODES[window] in finished]


# One player's client data.
class ClientData:
    # `player` is the connection; `push_character` re-sends a character.
    def __init__(self, player: Connection, push_character: Callable[[int], None]) -> None:
        self._player = player                    # the connection this belongs to
        self._push_character = push_character    # for characters whose potential switches changed

    # Tells `router` which messages belong here, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_netdisk_save_data", confirming(self._player, self._save_settings))
        router.add("c2gs_pop_widget_up", confirming(self._player, lambda body: None))    # a window was shown

    # Sends every saved settings block. An error is only logged.
    def push_settings(self) -> None:
        try:
            blocks = state_store.load_netdisk(self._player.account_id)
            self._player.push("gs2c_netdisk_data", {"netdisk_data": blocks})
            self._player.log(f"[gate] pushed gs2c_netdisk_data ({len(blocks)} blobs)")
        except Exception as error:
            self._player.log(f"[gate] push netdisk_data failed: {error}")

    # Sends the windows to open at login. An error is only logged.
    def push_login_windows(self) -> None:
        try:
            windows = due_windows(LOGIN_WINDOWS, set(state_store.get_finished_node_ids(self._player.account_id)))
            self._player.push("gs2c_pop_widget_list", {"widget_id_list": windows})
            self._player.log(f"[gate] pushed gs2c_pop_widget_list {windows}")
        except Exception as error:
            self._player.log(f"[gate] push pop_widget_list failed: {error}")

    # Saves one block, which only the game reads, except the potential switches: characters they change are re-sent.
    def _save_settings(self, body: dict) -> None:
        account_id = self._player.account_id
        block, text = body.get("type"), body.get("pack_string")
        if block is None or text is None:
            return
        switches = block == potential_toggle.SAVE_TYPE
        before = potential_toggle.limits(account_id) if switches else {}
        state_store.save_netdisk(account_id, block, text)
        if switches:
            after = potential_toggle.limits(account_id)
            for character in sorted(set(before) | set(after)):
                if before.get(character) != after.get(character):
                    self._push_character(character)
        self._player.log(f"[gate] saved netdisk type={block} ({len(text)}B) for {account_id}")
