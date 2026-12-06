# Side-story stage data and tower layout.

from typing import Optional
import os
import gamedata

# The side story stages, built from the game's own tower, floor, connection, room and scene logic config.
_PATH = os.path.join(gamedata.DATA_DIR, "sidestory", "stages.json")
# The side story stages and the default and choice NPCs.
DATA = gamedata.read_json(_PATH)

# Episode id -> the stage with its tower, its floors and the rooms of each floor; hard mode stages are added below.
STAGES = {int(k): v for k, v in DATA["stages"].items()}
# The ids of the hard mode stages that were added to STAGES; the machine allows no backtracking on their chain floors.
HARD_STAGES = set()
try:
    _hard = {int(k): v for k, v in gamedata.read_json(os.path.join(gamedata.DATA_DIR, "hardmode", "stages.json"))["stages"].items()}
    STAGES.update(_hard)
    HARD_STAGES = set(_hard)
except FileNotFoundError:
    pass
# The stages whose cleared rooms must not be entered again: a cleared room's scene is rebuilt from scratch on re-entry.
# Its whole opening plays again, and restoring the scene for a revisit is not implemented.
# They are the linear chains Witness, Endless Exploration and Path of Suffering, and two more.
NO_BACKTRACK_STAGES = {10029906, 10029907, 10029911, 10029912, 10029914}
# The character used when a stage names none: the one most tower rows name, the plain Combo character.
GOD_NPC_DEFAULT = DATA["god_npc_default"]
# Choice NPC id -> the scene event logic that handles its options.
CHOOSE_NPCS = {int(k): v for k, v in DATA["choose_npcs"].items()}
# Choice NPC id -> option -> whether the option leaves the NPC choosable, as the scene event logic says.
# It is empty when the file cannot be read, and then an NPC counts as used after any option.
try:
    CHOOSE_RETAIN = {int(k): {int(o): bool(r) for o, r in v["retain"].items()} for k, v in gamedata.read_json(os.path.join(gamedata.DATA_DIR, "choose_npcs.json"))["npcs"].items()}
except Exception as _e:
    print(f"[gate] WARNING: could not load choose_npcs.json: {_e}; choice NPCs will be marked consumed after any option")
    CHOOSE_RETAIN = {}

# The room type of a maze entrance room.
MAZE_ROOM_TYPE = 28
# The scene of chapter 1's maze; a maze room on it uses the constants below, and any other is built from its maze group.
CH1_MAZE_SCENE = "1_WZSQ"
# The internal room key of the second step of a group maze; later steps count up from it.
MAZE_STEP_BASE = 90
# The door that is the right pick in the chapter 1 maze.
MAZE_CORRECT_DIR = 2
# The right picks in a row that complete the maze.
MAZE_PICK_LIMIT = 3
# The four doors of the maze room.
MAZE_WAYPOINTS = (1, 2, 3, 4)
# The doors a pick reloads the room through, one of them at random.
MAZE_LOOP_DIRS = (1, 2)
# The door that leaves the maze once it is complete.
MAZE_COMPLETE_DIR = 3
# The door that a wrong pick leaves through, into the ambush room.
MAZE_PUNISH_DIR = 4
# The server's internal key of the ambush room.
# The game never gets it as a room number: the ambush scene is loaded into the maze room's own slot, as in chapter 1.
MAZE_PUNISH_ROOM_NUM = 99
# The door of the ambush room that leads back to the maze.
MAZE_PUNISH_EXIT_DIR = 1
# The doors of the ambush room that loop onto its own slot: 2 reloads the entry and 1 is the exit.
MAZE_PUNISH_LOOP_DIRS = (1, 2)


# The room and door that the maze room `maze_rn` of the floor `fl` leads on to, or None when it leads nowhere new.
# It is the first connection of the maze room to a room that cannot be reached from the start without passing it.
def _forward_target(fl: dict, maze_rn: int) -> Optional[tuple]:
    rooms = fl["rooms"]
    seen, todo = {fl["start_room_num"]}, [fl["start_room_num"]]
    while todo:
        cur = todo.pop()
        for c in rooms[str(cur)]["connections"].values():
            t = c["target_room_num"]
            if t != maze_rn and t not in seen and str(t) in rooms:
                seen.add(t)
                todo.append(t)
    for c in rooms[str(maze_rn)]["connections"].values():
        if c["target_room_num"] not in seen:
            return c["target_room_num"], c["target_dir"]
    return None


# Adds the machinery of every maze room to the stages `stages`, all stages when it is None.
# A maze on a scene other than chapter 1's that has steps and a punish room is built from its group.
# The others copy chapter 1's maze, with an ambush room whose id is the maze room's plus one.
def _add_mazes(stages: Optional[dict] = None) -> None:
    for st in (STAGES if stages is None else stages).values():
        for fl in st["floors"]:
            for rn, r in list(fl["rooms"].items()):
                if r["room_type"] != MAZE_ROOM_TYPE:
                    continue
                fwd = _forward_target(fl, int(rn))
                if fwd is None:
                    continue
                mg = r.get("maze_group") or {}
                steps = mg.get("steps") or []
                if (mg.get("map_info") != CH1_MAZE_SCENE and steps and mg.get("punish") and all(s_.get("correct_dir") for s_ in steps) and mg["punish"].get("exit_dir")):
                    _add_group_maze(fl, int(rn), r, mg, fwd)
                    continue
                pr_id = r["room_id"] + 1
                r["maze"] = {"forward_room_num": fwd[0], "forward_dir": fwd[1], "punish_room_num": MAZE_PUNISH_ROOM_NUM}
                fl["rooms"][str(MAZE_PUNISH_ROOM_NUM)] = {
                    "room_id": pr_id, "start_dir": 0, "end_dir": 0, "room_type": 0, "scene_logic": "", "scene_logic_asset": "", "fight_end_gated_dirs": [],
                    "connections": {str(MAZE_PUNISH_EXIT_DIR): {"target_room_num": int(rn), "target_dir": MAZE_PUNISH_EXIT_DIR, "locked": False}},
                    "maze_punishment": True, "maze_origin": int(rn)}


# Turns the maze room `rn` of the floor `fl` into a maze made of the steps of its group `mg`, leading on to `fwd`.
# Each step after the first becomes an internal room, and the ambush room is the group's punish room.
def _add_group_maze(fl: dict, rn: int, r: dict, mg: dict, fwd: tuple) -> None:
    steps = mg["steps"]
    n = len(steps)

    # The doors of the step `idx`: every waypoint loops onto the room, but the right one of the last step leaves for `fwd`.
    def connect(idx: int) -> list:
        out = []
        for d in MAZE_WAYPOINTS:
            if idx == n - 1 and d == steps[idx]["correct_dir"]:
                out.append({"src_dir": d, "target_dir": fwd[1], "target_room_num": fwd[0]})
            else:
                out.append({"src_dir": d, "target_dir": d, "target_room_num": rn})
        return out
    pexit = mg["punish"]["exit_dir"]
    r["maze"] = {"style": "group", "forward_room_num": fwd[0], "forward_dir": fwd[1], "punish_room_num": MAZE_PUNISH_ROOM_NUM, "steps": steps, "n": n,
                 "step_keys": [rn] + [MAZE_STEP_BASE + i for i in range(1, n)], "connects": [connect(i) for i in range(n)]}
    for i in range(1, n):
        fl["rooms"][str(MAZE_STEP_BASE + i)] = {
            "room_id": steps[i]["room_id"], "start_dir": 0, "end_dir": 0, "room_type": 0, "scene_logic": "", "scene_logic_asset": "", "fight_end_gated_dirs": [], "connections": {},
            "maze_step": i, "maze_origin": rn, "maze_connect": connect(i)}
    fl["rooms"][str(MAZE_PUNISH_ROOM_NUM)] = {
        "room_id": mg["punish"]["room_id"], "start_dir": 0, "end_dir": 0, "room_type": 0, "scene_logic": "", "scene_logic_asset": "", "fight_end_gated_dirs": [],
        "connections": {str(pexit): {"target_room_num": rn, "target_dir": pexit, "locked": False}},
        "maze_punishment": True, "maze_origin": rn, "maze_connect": [{"src_dir": pexit, "target_dir": pexit, "target_room_num": rn}]}


_add_mazes()


# The doors of the chapter 1 style maze room `room` at `room_num`: two self loops, the exit and the ambush.
def maze_connect(room_num: int, room: dict) -> list:
    mz = room["maze"]
    out = [{"src_dir": d, "target_dir": d, "target_room_num": room_num} for d in MAZE_LOOP_DIRS]
    out.append({"src_dir": MAZE_COMPLETE_DIR, "target_dir": mz["forward_dir"], "target_room_num": mz["forward_room_num"]})
    out.append({"src_dir": MAZE_PUNISH_DIR, "target_dir": 1, "target_room_num": mz["punish_room_num"]})
    return out


# The floor `floor_idx` of the stage, counted from 1.
def floor_of(stage, floor_idx):
    return stage["floors"][floor_idx - 1]


# The number of the floor of the stage that is on the map `map_id`, or None.
def floor_idx_of_map(stage, map_id: int):
    for fl in stage["floors"]:
        if fl["map_id"] == map_id:
            return fl["floor_idx"]
    return None


# The map, room number, room id and scene logic of the first room of the stage.
def start_room(stage: dict) -> tuple:
    fl = stage["floors"][0]
    rn = fl["start_room_num"]
    r = fl["rooms"][str(rn)]
    return fl["map_id"], rn, r["room_id"], r["scene_logic"]


# The route of each stage by its episode id: the tower, map, room and scene logic it starts in; the stages have no stars.
def routes() -> dict:
    out = {}
    for epi, st in STAGES.items():
        map_id, rn, room_id, scene_logic = start_room(st)
        out[epi] = dict(tower_id=st["tower_id"], floor_id=map_id, room_num=rn, room_id=room_id, cur_tp_dir=0, star_conditions=[], scene_logic=scene_logic, sidestory=True)
    return out


# The room in the form the game receives; a maze room carries its doors.
def room_info(room_num, room_id, room=None) -> dict:
    return {
        "room_num": room_num,
        "room_id": room_id,
        "status": 0,
        "pack_custom_info": "",
        "pack_special_status": "",
        "random_room": False,
        "random_room_connect": [],
        "lock_list": [],
        "maze_room": False,
        "maze_room_connect": [],
        "room_tp_open": False,
        "maze_room_status": 0,
        "maze_room_group_id": 0,
        **_maze_fields(room_num, room),
    }


# The fields that make `room` a maze room (its own doors, or the ambush room's), or none for an ordinary room.
def _maze_fields(room_num, room) -> dict:
    if room is None:
        return {}
    if room.get("maze_connect"):
        return {"maze_room": True, "maze_room_connect": room["maze_connect"]}
    if "maze" in room and room["maze"].get("style") == "group":
        return {"maze_room": True, "maze_room_connect": room["maze"]["connects"][0]}
    if "maze" in room:
        return {"maze_room": True, "maze_room_connect": maze_connect(room_num, room)}
    if room.get("maze_punishment"):
        return {"maze_room": True, "maze_room_connect": [{"src_dir": d, "target_dir": d, "target_room_num": room["maze_origin"]} for d in MAZE_PUNISH_LOOP_DIRS]}
    return {}


# The floors `floors` in the form the game receives, each with its rooms except the internal ones.
# With a `lock_state`, every room that is not a maze also carries all its doors in that state.
def floor_list(floors: list, lock_state: Optional[int] = None) -> list:
    out = []
    for fl in floors:
        rooms = sorted(((int(rn), r["room_id"], r) for rn, r in fl["rooms"].items() if not r.get("maze_origin")))
        room_tbl = []
        for rn, rid, r in rooms:
            info = room_info(rn, rid, r)
            if lock_state is not None and not info.get("maze_room"):
                info["lock_list"] = [{"target_room_num": c["target_room_num"], "locak_state": lock_state} for c in r["connections"].values()]
            room_tbl.append(info)
        out.append({"map_id": fl["map_id"], "room_tbl": room_tbl, "status": 0, "floor_idx": fl["floor_idx"], "preview_status": False})
    return out


# The tower of the stage `epi_id` in the form the game receives, with every floor and its rooms except the internal ones.
def tower_info(epi_id, tower_id: int, tower_uuid) -> dict:
    st = STAGES[epi_id]
    first = st["floors"][0]
    return {
        "tower_id": tower_id,
        "floor_list": floor_list(st["floors"]),
        "start_floor_idx": 1,
        "cur_floor_idx": 1,
        "cur_room_num": first["start_room_num"],
        "cur_tp_dir": 0,
        "tower_uuid": tower_uuid,
        "node_id": 0,
    }


# Clears what the account saved about the floors and rooms of the stage `epi_id`, so that it starts fresh.
def reset_persisted(account_id: str, epi_id: int) -> int:
    import state_store
    st = STAGES[epi_id]
    floors = [fl["map_id"] for fl in st["floors"]]
    rooms = [r["room_id"] for fl in st["floors"] for r in fl["rooms"].values()]
    return state_store.reset_floor_scratch(account_id, floors, rooms)
