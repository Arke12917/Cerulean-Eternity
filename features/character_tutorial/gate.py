# Character tutorials on the game server: the tutorial list, the tower of lessons and floor progress.

from typing import Callable, Optional

import state_store
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from features.character_tutorial import data


# One tutorial as the game receives it, with the highest floor passed.
def entry(tutorial: int, passed_floor: int) -> dict:
    return {"id": int(tutorial), "pass_floor_idx": int(passed_floor), "activate_type": data.ACTIVITY_TYPE_SHOWN}


# One player's character tutorials.
class CharacterTutorial:
    # `player` is the connection; `push_progress` sends a fight's result screen; `tower_uuid` numbers its tower.
    def __init__(self, player: Connection, push_progress: Callable, tower_uuid: Callable) -> None:
        self._player = player                  # the connection this belongs to
        self._push_progress = push_progress    # sends the result screen after each floor
        self._tower_uuid = tower_uuid          # () -> the number identifying this connection's tower
        self.floor = 1                         # the floor being played, from 1

    # Tells `router` which messages are the tutorials', so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_buddy_teach_floor_settlement", self._on_floor_settlement)

    # Starts a tutorial on the floor the player picked, or floor 1 if the pick is not one of its floors.
    def start(self, tutorial: int, wanted: Optional[int]) -> None:
        floors = len(data.STAGES[tutorial]["floors"])
        self.floor = int(wanted) if isinstance(wanted, int) and 1 <= int(wanted) <= floors else 1

    # The tutorial's tower: each floor one room, which cannot be teleported into.
    def tower_info(self, tutorial: int, tower_id: int) -> dict:
        info = data.STAGES[tutorial]
        rooms = info.get("room_ids") or info["floors"]
        floors = [{"map_id": map_id, "status": 0, "floor_idx": number, "preview_status": False, "room_tbl": [
            {"room_num": 1, "room_id": rooms[number - 1], "status": 0, "pack_custom_info": "",
             "pack_special_status": "", "random_room": False, "random_room_connect": [], "lock_list": [],
             "maze_room": False, "maze_room_connect": [], "room_tp_open": False}]}
            for number, map_id in enumerate(info["floors"], 1)]
        floor = max(1, min(int(self.floor or 1), len(info["floors"])))
        return {"tower_id": tower_id, "floor_list": floors, "start_floor_idx": floor, "cur_floor_idx": floor,
                "cur_room_num": 1, "cur_tp_dir": info.get("cur_tp_dir", 0), "tower_uuid": self._tower_uuid() or 1,
                "node_id": 0}

    # Sends every tutorial and its progress. An error is only logged.
    def push_list(self) -> None:
        try:
            account_id = self._player.account_id
            progress = state_store.get_buddy_teach_progress(account_id) if account_id else {}
            listed = [entry(tutorial, progress.get(str(tutorial), 0)) for tutorial in data.FLOOR_COUNTS]
            self._player.push("gs2c_buddy_teach_list", {"buddy_teach_list": listed})
            started = {item["id"]: item["pass_floor_idx"] for item in listed if item["pass_floor_idx"]}
            self._player.log(f"[gate] pushed gs2c_buddy_teach_list ({len(listed)} teach points, progress={started})")
        except Exception as error:
            self._player.log(f"[gate] push buddy_teach_list failed: {error}")

    # Sends one tutorial's progress. An error is only logged.
    def push_tutorial(self, tutorial: int, passed_floor: int) -> None:
        try:
            self._player.push("gs2c_buddy_teach_data", {"buddy_teach_data": entry(tutorial, passed_floor)})
            self._player.log(f"[gate] pushed gs2c_buddy_teach_data (epi={tutorial}, pass_floor_idx={passed_floor})")
        except Exception as error:
            self._player.log(f"[gate] push buddy_teach_data failed: {error}")

    # A floor was cleared, as the fight server reports: saves it, moves to the next and sends the screens.
    # The tutorial is complete after its last floor.
    def floor_cleared(self, tutorial: int, floor: int) -> None:
        if tutorial not in data.STAGES:
            return
        info = data.STAGES[tutorial]
        floors = len(info["floors"])
        last = int(floor) >= floors
        passed = floor
        if self._player.account_id:
            state_store.mark_buddy_teach_floor(self._player.account_id, tutorial, floor)
            passed = int(state_store.get_buddy_teach_progress(self._player.account_id).get(str(tutorial), floor))
        self.floor = min(int(floor) + 1, floors)
        try:
            self._push_progress(info["tower_id"], point_win_result=last)
        except Exception as error:
            self._player.log(f"[gate] BUDDY_TEACH result tower_progress push failed: {error}")
        self.push_tutorial(tutorial, passed)
        self._player.log(f"[gate] BUDDY_TEACH floor cleared: point={tutorial} floor_idx={floor}/{floors} "
                         f"final={last} -> pass_floor_idx={passed}, next_floor={self.floor}")

    # The game's end-of-floor request. It has nothing to reward.
    def _on_floor_settlement(self, request: Request) -> None:
        self._player.log(f"[gate] {request.name}")
        self._player.reply(request, {"errcode": OK, "award_list": []})
