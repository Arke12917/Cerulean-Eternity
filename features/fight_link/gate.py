# The room, door and chest messages the fight server sends through the game server's connection.

from typing import Callable, NamedTuple

from core.connection import Connection


# What the messages need from the rest of the game server.
class FightLinkServices(NamedTuple):
    fight_session: Callable[[], object]    # this player's fight server connection, or None
    grant_items: Callable[..., object]     # adds items to the account


# The messages one player's fight sends through the game server.
class FightLink:
    # `player` is the connection and `services` what the messages need.
    def __init__(self, player: Connection, services: FightLinkServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # what the messages need

    # Moves the game to a room. The fight server first notes the room being left, for the room achievements.
    def push_tp_room(self, payload: dict) -> None:
        try:
            fight = self._services.fight_session()
            if fight is not None:
                fight.achievement_notes._note_room_exit_achievements()
        except Exception as error:
            self._player.log(f"[gate] room-exit achievement stats failed: {error}")
        self._player.push("gs2c_tp_room", payload)
        self._player.log(f"[gate] pushed gs2c_tp_room {payload}")

    # Sends a room's changed details, such as its doors.
    def push_room_info(self, room_info: dict) -> None:
        self._player.push("gs2c_refresh_roominfo_battle", {"room_info": room_info})
        self._player.log(f"[gate] pushed gs2c_refresh_roominfo_battle (room_num={room_info.get('room_num')}, "
                         f"room_id={room_info.get('room_id')})")

    # Locks or unlocks the doors between two rooms, in both directions.
    def push_lock(self, room_number: int, target_number: int, is_open: bool) -> None:
        self._player.push("gs2c_update_lock_info", {"room_num": room_number, "target_room_num": target_number,
                                                    "lock_status": bool(is_open)})
        self._player.log(f"[gate] pushed gs2c_update_lock_info room_num={room_number} "
                         f"target_room_num={target_number} lock_status={bool(is_open)} "
                         f"({'UNLOCK' if is_open else 'LOCK'}, both directions)")

    # Gives the contents of a chest opened in a scene, with no pop-up: the game shows the chest's own.
    def grant_chest(self, chest: int, items: dict) -> None:
        if not self._player.account_id:
            return
        self._services.grant_items(items, popup=False)
        self._player.log(f"[gate] scene chest {chest} granted {items}")
