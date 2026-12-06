# Which maze points are open, what clearing or failing one gives, and the maze's tasks.
# `state` below is the account's saved progress in the maze.

import os

import clock
import gamedata
import state_store

# The maze's tables, copied from the game's own data.
DATA = gamedata.read_json(os.path.join(gamedata.DATA_DIR, "ponder_maze.json"))
# The activity number the game puts in the maze's messages.
ACTIVITY_ID = DATA["activity_id"]
# Maze points by id: when each opens, which point comes before it and which ponder each outcome gives.
POINTS = {point["id"]: point for point in DATA["points"]}
# The maze's tasks by id.
TASKS = {task["id"]: task for task in DATA["tasks"]}
# The maze's battles by battle id.
BATTLES = {battle["epi_id"]: battle for battle in DATA["battles"]}
# What the tasks count, as numbered in the game's task table.
COND_POINT_PASSED = 1190    # a given point cleared
COND_PONDER_COUNT = 1191    # how many different ponders were collected


# The battle each maze battle starts, by battle id, in the form the server's stage table uses.
def routes() -> dict:
    return {battle["epi_id"]: dict(
        tower_id=battle["tower_id"], floor_id=battle["floor_id"], room_num=battle["room_num"], room_id=battle["room_id"],
        cur_tp_dir=0,    # entered from no particular door
        star_conditions=[dict(condition) for condition in battle["star_conditions"]], scene_logic=battle["scene_logic"],
        ponder_battle=True) for battle in DATA["battles"]}


# The account's saved maze progress, with every part present.
def load(account_id: str) -> dict:
    saved = state_store.load_profile(account_id).get("ponder") or {}
    return {
        "points": dict(saved.get("points") or {}),             # point id -> seen and cleared marks
        "fight_nodes": list(saved.get("fight_nodes") or []),   # maze battle spots already won
        "ponders": list(saved.get("ponders") or []),           # ponders collected
        "claimed": list(saved.get("claimed") or []),           # claimed task ids
    }


# Saves the maze progress.
def save(account_id: str, state: dict) -> None:
    state_store.update_profile(account_id, ponder=state)


# Whether a point is cleared.
def is_passed(state: dict, point_id: int) -> bool:
    return bool((state["points"].get(str(point_id)) or {}).get("passed"))


# Whether the point before this one is cleared, or there is none.
def _previous_passed(state: dict, point_id: int) -> bool:
    previous = POINTS[point_id]["pre_point"]
    return not previous or is_passed(state, previous)


# Whether the point can be played: its opening time has passed and the point before it is cleared.
def is_open(state: dict, point_id: int) -> bool:
    return POINTS[point_id]["unlock_time"] <= clock.time() and _previous_passed(state, point_id)


# One point as the game receives it; the "new" dot shows on open points never looked at or cleared.
def entry(state: dict, point_id: int) -> dict:
    record = state["points"].get(str(point_id)) or {}
    previous_done = _previous_passed(state, point_id)
    time_reached = POINTS[point_id]["unlock_time"] <= clock.time()
    is_new = bool(previous_done and time_reached and not record.get("read") and not record.get("passed"))
    return {"id": point_id, "condition_open": previous_done, "time_open": time_reached, "is_red": is_new,
            "is_passed": bool(record.get("passed"))}


# Every point, by id.
def entries(state: dict) -> list:
    return [entry(state, point_id) for point_id in sorted(POINTS)]


# Marks a point as looked at, which removes its "new" dot. False for an unknown point.
def click_red(state: dict, point_id: int) -> bool:
    if point_id not in POINTS:
        return False
    state["points"].setdefault(str(point_id), {})["read"] = True
    return True


# Records the outcome of an open point: winning clears it, and either outcome may give a ponder.
# False (nothing saved) for an unknown or closed point.
def report(state: dict, point_id: int, won: bool) -> bool:
    if point_id not in POINTS or not is_open(state, point_id):
        return False
    point = POINTS[point_id]
    record = state["points"].setdefault(str(point_id), {})
    record["read"] = True
    if won:
        record["passed"] = True
    ponder = point["target_ponder"] if won else point["def_ponder"]
    if ponder and ponder not in state["ponders"]:
        state["ponders"].append(ponder)
    return True


# Records a won battle spot in the maze; True if it is new.
def battle_node_passed(state: dict, battle_spot: int) -> bool:
    if battle_spot in state["fight_nodes"]:
        return False
    state["fight_nodes"].append(int(battle_spot))
    return True


# The whole maze as the game receives it.
def list_body(state: dict) -> dict:
    return {"activity_id": ACTIVITY_ID, "ponder_points": entries(state), "pass_fight_nodes": sorted(state["fight_nodes"]),
            "ponder_id_list": sorted(state["ponders"])}


# (progress, whether complete) of one of the maze's tasks.
# An unknown kind of task is an error, so that a new kind in the data cannot sit silently at zero.
def task_progress(state: dict, task: dict) -> tuple[int, bool]:
    kind, params, needed = task["type"], task["params"], task["value"]
    if kind == COND_POINT_PASSED:
        count = 1 if is_passed(state, params[1]) else 0
    elif kind == COND_PONDER_COUNT:
        count = len(state["ponders"])
    else:
        raise ValueError(f"unhandled ponder maze task condition type {kind} (task {task['id']})")
    return count, count >= needed
