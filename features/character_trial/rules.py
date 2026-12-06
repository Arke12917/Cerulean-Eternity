# Which trial rows are running, their reward status and "new" marks, and claiming.
# A row is one trial: a character, a trial stage, a reward and the dates it runs. One character may have several rows.

import os
from typing import Optional

import clock
import gamedata
import state_store

# The trial table from the game's data.
DATA = gamedata.read_json(os.path.join(gamedata.DATA_DIR, "buddy_probation.json"))
# The rows by id.
ROWS = {row["id"]: row for row in DATA["rows"]}
# The reward statuses the game shows, its BUDDY_PROBATION_AWARD_STATUS list.
NOT_ACTIVE_AWARD, ACTIVE_AWARD, GET_AWARD = 1, 2, 3    # trial not passed, reward ready, reward claimed

# The error numbers of the trial's answers. Only 0 is in the game's error table; the others show no message.
OK = 0
NOT_RUNNING = 1     # unknown row, or outside its dates
NOT_CLAIMABLE = 2   # not passed yet, or claimed already


# The account's saved read and claimed row ids.
def load(account_id: str) -> dict:
    saved = state_store.load_profile(account_id).get("probation") or {}
    return {"read": list(saved.get("read") or []), "claimed": list(saved.get("claimed") or [])}


# Saves them.
def save(account_id: str, state: dict) -> None:
    state_store.update_profile(account_id, probation=state)


# The rows running at time `now` (the current time if not given; a parameter for tests).
def active_rows(now: Optional[float] = None) -> list:
    now = clock.time() if now is None else now
    return [row for row in DATA["rows"] if row["start"] <= now <= row["end"]]


# A row's reward status; `passed` holds the account's passed stage ids.
def award_status(state: dict, row: dict, passed: set) -> int:
    if row["id"] in state["claimed"]:
        return GET_AWARD
    return ACTIVE_AWARD if row["episode_id"] in passed else NOT_ACTIVE_AWARD


# One row as the game receives it.
def entry(state: dict, row: dict, passed: set) -> dict:
    return {"id": row["id"], "award_status": award_status(state, row, passed), "is_new": row["id"] not in state["read"]}


# Every running row, as sent at login.
def list_body(account_id: str) -> dict:
    state = load(account_id)
    passed = set(state_store.get_episodes_passed(account_id))
    return {"probation_buddy_list": [entry(state, row, passed) for row in active_rows()]}


# One running row's update message, or None when the row is not running.
def entry_for(account_id: str, row_id: int) -> Optional[dict]:
    row = ROWS.get(row_id)
    if row is None or row not in active_rows():
        return None
    return {"probation_buddy_data": entry(load(account_id), row, set(state_store.get_episodes_passed(account_id)))}


# The running rows whose trial stage this is.
def rows_of_episode(episode_id: int) -> list[int]:
    return [row["id"] for row in active_rows() if row["episode_id"] == episode_id]


# The running rows of the same character as `row_id`, itself included; empty if it is not running.
# The game treats them as one: reading or claiming one covers all.
def sibling_ids(row_id: int) -> list[int]:
    row, running = ROWS.get(row_id), active_rows()
    if row is None or row not in running:
        return []
    return [other["id"] for other in running if other["buddy_id"] == row["buddy_id"]]


# Marks a character's running rows as seen. Returns an error number.
def mark_read(account_id: str, row_id: int) -> int:
    ids = sibling_ids(row_id)
    if not ids:
        return NOT_RUNNING
    state = load(account_id)
    unread = [i for i in ids if i not in state["read"]]
    if unread:
        state["read"] += unread
        save(account_id, state)
    return OK


# Claims a passed row's reward, which claims and reads all the character's rows. Returns (error number, items).
def claim(account_id: str, row_id: int) -> tuple[int, list]:
    row = ROWS.get(row_id)
    if row is None or row not in active_rows():
        return NOT_RUNNING, []
    state = load(account_id)
    if award_status(state, row, set(state_store.get_episodes_passed(account_id))) != ACTIVE_AWARD:
        return NOT_CLAIMABLE, []
    ids = sibling_ids(row_id)
    state["claimed"] += [i for i in ids if i not in state["claimed"]]
    state["read"] += [i for i in ids if i not in state["read"]]
    save(account_id, state)
    return OK, [tuple(item) for item in row["items"]]
