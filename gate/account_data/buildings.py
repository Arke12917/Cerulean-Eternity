# The base buildings of an account: levels, factory slots, adventures, clues and item recovery.

from typing import Optional
from saved_fields import SavedIds
from account_data.base import _load_profiles, _lock, _save_profiles


# The level of each building the account has, as a table from building type to level.
def get_building_levels(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        levels = (acct.get("building") or {}).get("levels") or {}
        return {int(k): int(v) for k, v in levels.items()}


# Raises the level of the building type `building_type` to `level`.
# A lower level never lowers it, so the level of a building only goes up.
# Returns the level the building has now.
def set_building_level(account_id: str, building_type: int, level: int) -> int:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        st = acct.setdefault("building", {})
        levels = st.setdefault("levels", {})
        key = str(building_type)
        cur = int(levels.get(key, 0))
        new_level = max(cur, int(level))
        levels[key] = new_level
        _save_profiles(data)
        return new_level


# The factory slots in use, as a table from factory id to a copy of its slot.
def get_factory_slots(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        slots = (acct.get("building") or {}).get("factory") or {}
        return {int(k): dict(v) for k, v in slots.items()}


# Starts making the material `material_id` in the factory `factory_id` at `start_time`.
# The slot starts with no speed-up.
def set_factory_slot(account_id: str, factory_id, material_id, start_time) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        st = acct.setdefault("building", {})
        slots = st.setdefault("factory", {})
        slots[str(factory_id)] = {
            "material_id": int(material_id),
            "start_time": int(start_time),
            "fast_seconds": 0,
        }
        _save_profiles(data)


# Empties the factory slot `factory_id`; nothing is saved when it was empty already.
def clear_factory_slot(account_id: str, factory_id) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        st = acct.setdefault("building", {})
        slots = st.setdefault("factory", {})
        key = str(factory_id)
        if key in slots:
            del slots[key]
            _save_profiles(data)


# Speeds up the job in the factory slot `factory_id` by `seconds`.
# The start time moves earlier by that much and the total speed-up grows.
# Returns the slot, or None when the slot is empty.
def add_factory_fast_seconds(account_id: str, factory_id, seconds):
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        st = acct.setdefault("building", {})
        slots = st.setdefault("factory", {})
        key = str(factory_id)
        slot = slots.get(key)
        if not slot:
            return None
        slot["start_time"] = int(slot["start_time"]) - int(seconds)
        slot["fast_seconds"] = int(slot.get("fast_seconds", 0)) + int(seconds)
        _save_profiles(data)
        return slot


# The adventure tasks of the type `adventure_type`: the ones on offer, the finished ones and the next refresh time.
# `finished_total` counts every task ever finished, which the history cannot: it is cleared each day or week.
# For an account from before the count was kept it starts at the tasks still in the history.
# An adventure type the account never used has no tasks and the refresh time 0.
def get_adventure_state(account_id: str, adventure_type: Optional[int]) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        adv = (acct.get("building") or {}).get("adventure") or {}
        st = adv.get(str(adventure_type)) or {}
        return {
            "current": list(st.get("current") or []),
            "history": list(st.get("history") or []),
            "next_refresh_time": int(st.get("next_refresh_time", 0)),
            "finished_total": max(int(st.get("finished_total", 0)), len(st.get("history") or [])),
        }


# Replaces the adventure tasks on offer for the type `adventure_type` by `task_list`.
# It also saves `next_refresh_time`, when the offer changes again.
def set_adventure_slate(account_id: str, adventure_type: Optional[int], task_list: list, next_refresh_time: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        st = acct.setdefault("building", {})
        adv = st.setdefault("adventure", {})
        entry = adv.setdefault(str(adventure_type), {})
        entry["current"] = task_list
        entry["next_refresh_time"] = int(next_refresh_time)
        _save_profiles(data)


# Sets the fields of the offered adventure task with the number `index`.
# Returns the task, or None when no offered task has that number.
def update_adventure_task(account_id: str, adventure_type, index: int, **fields):
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        st = acct.setdefault("building", {})
        adv = st.setdefault("adventure", {})
        entry = adv.setdefault(str(adventure_type), {})
        current = entry.setdefault("current", [])
        for task in current:
            if int(task.get("index")) == int(index):
                task.update(fields)
                _save_profiles(data)
                return task
        return None


# Moves the offered adventure task with the number `index` into the history, marked finished with state 2.
# It also counts the task in `finished_total`, which outlives the history.
# Returns the task, or None when no offered task has that number.
def complete_adventure_task(account_id: str, adventure_type, index: int):
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        st = acct.setdefault("building", {})
        adv = st.setdefault("adventure", {})
        entry = adv.setdefault(str(adventure_type), {})
        current = entry.setdefault("current", [])
        history = entry.setdefault("history", [])
        for i, task in enumerate(current):
            if int(task.get("index")) == int(index):
                moved = current.pop(i)
                moved["state"] = 2
                entry["finished_total"] = max(int(entry.get("finished_total", 0)), len(history)) + 1
                history.append(moved)
                _save_profiles(data)
                return moved
        return None


# A copy of the account's list of building clues.
def get_building_clues(account_id: str) -> list:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        return list((acct.get("building") or {}).get("clues") or [])


# Adds the clue `clue_id` that expires at `expire_time`, with the next clue uuid, and returns that uuid.
# The uuid counter is saved with the account, so a uuid is never used twice.
def add_building_clue(account_id: str, clue_id: int, expire_time: int) -> int:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        st = acct.setdefault("building", {})
        clues = st.setdefault("clues", [])
        next_uuid = int(st.get("clue_next_uuid", 1))
        st["clue_next_uuid"] = next_uuid + 1
        clues.append({"id": int(clue_id), "uuid": next_uuid, "expire_time": int(expire_time)})
        _save_profiles(data)
        return next_uuid


# Removes the clues with the uuids in `uuids`.
# Nothing is saved when none of them is found.
def remove_building_clues(account_id: str, uuids) -> None:
    account_id = str(account_id)
    uuids = {int(u) for u in uuids}
    if not uuids:
        return
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        st = acct.setdefault("building", {})
        clues = st.setdefault("clues", [])
        remaining = [c for c in clues if int(c["uuid"]) not in uuids]
        if len(remaining) != len(clues):
            st["clues"] = remaining
            _save_profiles(data)


# When the item `item_id` was last recovered over time, or None when it never was.
def get_item_recover_last_time(account_id: str, item_id: int) -> Optional[int]:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        store = (acct.get("item_recover") or {})
        val = store.get(str(item_id))
        return int(val) if val is not None else None


# Saves `last_recover_time`, when the item `item_id` was last recovered over time.
def set_item_recover_last_time(account_id: str, item_id: int, last_recover_time: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        store = acct.setdefault("item_recover", {})
        store[str(item_id)] = int(last_recover_time)
        _save_profiles(data)


# The ids of the building tasks the account claimed, as a set.
get_building_tasks_claimed = SavedIds("building_tasks_claimed").as_set
# Records a claimed building task; it saves only when the id is new, so a task is never claimed twice.
mark_building_task_claimed = SavedIds("building_tasks_claimed").claim


# Replaces the history of finished tasks of the adventure type `adventure_type` by `history`.
def set_adventure_history(account_id, adventure_type: int, history) -> None:
    with _lock:
        data = _load_profiles()
        entry = ((data.setdefault(str(account_id), {}).setdefault("building", {})).setdefault("adventure", {})).setdefault(str(adventure_type), {})
        entry["history"] = history
        _save_profiles(data)


# Saves the time `ts` at which the finished adventure task with the number `index` was claimed.
# It sets the newest history entry with that number, and does nothing when there is none.
def set_history_claimed_at(account_id: str, adventure_type: int, index: int, ts: int) -> None:
    with _lock:
        data = _load_profiles()
        entry = (((data.get(str(account_id)) or {}).get("building") or {}).get("adventure") or {}).get(str(adventure_type)) or {}
        for task in reversed(entry.get("history") or []):
            if int(task.get("index")) == int(index):
                task["claimed_at"] = int(ts)
                _save_profiles(data)
                return
