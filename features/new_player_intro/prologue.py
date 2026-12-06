# New-account intro: progress, floors and preset teams.

from typing import Optional
import os

import state_store
import gamedata

# The folder of this module, where the intro switch and the data folder are.
_DIR = os.path.dirname(gamedata.DATA_DIR)
# The file whose "new_account_intro" entry turns the intro on or off.
# It is read at each use, so a change needs no restart.
_SWITCH = os.path.join(_DIR, "intro_config.json")
# The key of the account data that holds the intro progress: whether it was passed, the story read and the floor.
PROFILE_KEY = "prologue"

# The intro stage, taken from the game's own config: its point, its tower and its five one-room floors.
DATA = gamedata.read_json(os.path.join(_DIR, "data", "prologue.json"))
# The preset teams of the game's story stages, from which the intro takes its fixed teams.
_TEAMS = gamedata.read_json(os.path.join(_DIR, "data", "chapter_team.json"))

# The id of the intro stage.
POINT_ID = DATA["point_id"]
# The tower of the intro stage.
TOWER_ID = DATA["tower_id"]
# The game's newbie tower challenge type, which the game's floor-to-floor advance and settlement depend on.
CHALLENGE_TYPE = 4
# The floors of the intro, in order.
FLOORS = DATA["floors"]
# Floor number -> the preset team row of that floor.
_TEAM_BY_FLOOR = {row["FloorIdx"]: row for row in _TEAMS[str(POINT_ID)]}


# Whether new accounts get the intro; true when the switch file cannot be read.
def enabled() -> bool:
    try:
        return bool(gamedata.read_json(_SWITCH).get("new_account_intro", True))
    except (OSError, ValueError):
        return True


# A copy of the intro progress of the account, or None when it has none.
def _state(account_id: str) -> Optional[dict]:
    st = (state_store.load_profile(account_id) or {}).get(PROFILE_KEY)
    return dict(st) if isinstance(st, dict) else None


# Stores the intro progress `st` of the account.
def _save(account_id: str, st: dict) -> None:
    state_store.update_profile(account_id, **{PROFILE_KEY: st})


# Starts the intro for a new account on its first floor; returns False when the intro is turned off.
def arm_new_account(account_id: str) -> bool:
    if not enabled():
        return False
    _save(account_id, {"pass": False, "read_story": False, "floor": 1})
    return True


# The progress of an account whose intro is not passed yet, or None when it has none or the intro is off.
def pending(account_id: str) -> Optional[dict]:
    if not account_id or not enabled():
        return None
    st = _state(account_id)
    return st if st and not st.get("pass") else None


# What the game is asked at login: whether to play the story and whether to pass the tower; None when nothing is due.
def newbie_info(account_id: str) -> Optional[dict]:
    st = pending(account_id)
    if st is None:
        return None
    return {"need_read_story": not st.get("read_story"), "need_pass_nb_tower": True}


# Sets `fields` on the intro progress of the account; returns False when the account has no intro.
def _change(account_id: str, **fields) -> bool:
    st = _state(account_id)
    if st is None:
        return False
    st.update(fields)
    _save(account_id, st)
    return True


# Records that the opening story was read.
def mark_story_read(account_id: str) -> bool:
    return _change(account_id, read_story=True)


# Records that the account is on the floor `floor_idx`.
def mark_floor(account_id, floor_idx) -> bool:
    return _change(account_id, floor=floor_idx)


# Records that the intro was passed, which also counts the story as read.
def mark_passed(account_id: str) -> bool:
    return _change(account_id, **{"pass": True, "read_story": True})


# The floor to continue on: the saved one, or the first when none is saved.
def resume_floor(account_id: str) -> int:
    st = _state(account_id) or {}
    f = st.get("floor")
    return f if isinstance(f, int) and 1 <= f <= len(FLOORS) else 1


# The floor `floor_idx` of the intro, counted from 1.
def floor(floor_idx: int) -> dict:
    return FLOORS[floor_idx - 1]


# The map and the room the hero starts the floor `floor_idx` in.
def start_room(floor_idx: int) -> tuple:
    fl = floor(floor_idx)
    return fl["map_id"], fl["start_room_num"]


# The intro stage in the form the game receives.
def stage() -> dict:
    return {"tower_id": TOWER_ID, "tower_char_id": DATA["tower_char_id"], "floors": FLOORS}


# The preset team of the floor `floor_idx` in the form the game receives; its robots are looked up by their fixed ids.
def team(floor_idx) -> dict:
    row = _TEAM_BY_FLOOR[floor_idx]
    buddy_of = {fixed: int(buddy) for buddy, fixed in row["BuddyRobot"].items()}
    return {"id": 0, "main_pos": row.get("MainPos") or 1,
            "buddys": [{"buddy_id": buddy_of[fixed], "pos": pos, "buddy_type": 2} for pos, fixed in enumerate(row["BuddyId"], 1)]}


# The intro tower in the form the game receives, with every floor and room, standing on the floor `cur_floor`.
def tower_info(tower_uuid, cur_floor) -> dict:
    from features.story_data import sidestory
    floor_list = [{"map_id": fl["map_id"], "status": 0, "floor_idx": fl["floor_idx"], "preview_status": False,
                   "room_tbl": [sidestory.room_info(int(rn), r["room_id"], r) for rn, r in sorted(fl["rooms"].items(), key=lambda kv: int(kv[0]))]}
                  for fl in FLOORS]
    return {"tower_id": TOWER_ID, "floor_list": floor_list, "start_floor_idx": 1, "cur_floor_idx": cur_floor,
            "cur_room_num": floor(cur_floor)["start_room_num"], "cur_tp_dir": 0, "tower_uuid": tower_uuid, "node_id": 0}


# The route of the intro on the floor `floor_idx`: its tower, its map, its start room and its room id.
def route(floor_idx: int = 1) -> dict:
    map_id, room_num = start_room(floor_idx)
    return {"tower_id": TOWER_ID, "floor_id": map_id, "room_num": room_num, "room_id": floor(floor_idx)["rooms"][str(room_num)]["room_id"],
            "cur_tp_dir": 0, "star_conditions": []}


# Clears what the account has saved about the intro's floors and rooms, so that a floor starts fresh.
def reset_scene_state(account_id: str) -> int:
    return state_store.reset_floor_scratch(account_id, [fl["map_id"] for fl in FLOORS], [r["room_id"] for fl in FLOORS for r in fl["rooms"].values()])
