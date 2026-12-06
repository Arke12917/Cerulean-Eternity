# The Tome of Fate saves and progress of an account: saves, blessings, weeks and run snapshots.

from typing import Optional
import json

from saved_fields import SavedDict, SavedIds, SavedRecord
from account_data.base import _load_profiles, _lock, _save_profiles


# The ids of the Tome of Fate course rewards the account claimed, as a set.
get_curse_course_claimed = SavedIds("curse_course_claimed").as_set
# Records a claimed Tome of Fate course reward; it saves only when the id is new, so a reward is never claimed twice.
mark_curse_course_claimed = SavedIds("curse_course_claimed").claim


# A separate copy of the account's Tome of Fate saves: for each save id, its files by index and its temporary file.
# It is copied through JSON, so a caller changing it cannot change the saved data.
def get_curse_saves(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        saves = (data.get(account_id) or {}).get("curse_saves") or {}
        return json.loads(json.dumps(saves))


# The group of the Tome of Fate save `save_id` in the account data `acct`, created empty when it is missing.
# A group holds its files by index and one temporary file that waits to be committed.
def _curse_save_group(acct: dict, save_id: int) -> dict:
    groups = acct.setdefault("curse_saves", {})
    return groups.setdefault(str(int(save_id)), {"files": {}, "temp": None})


# Saves `temp` as the temporary file of the Tome of Fate save `save_id`, replacing an earlier one.
def set_curse_save_temp(account_id: str, save_id: int, temp: dict) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        _curse_save_group(data.setdefault(account_id, {}), save_id)["temp"] = temp
        _save_profiles(data)


# Turns the temporary file of the save `save_id` into the file with the number `index`, which expires at `expire_time`.
# The temporary file is then empty.
# Returns False, and changes nothing, when there is no temporary file.
def commit_curse_save_temp(account_id: str, save_id: int, index: int, expire_time: int = 0) -> bool:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        group = _curse_save_group(data.setdefault(account_id, {}), save_id)
        temp = group.get("temp")
        if not temp:
            return False
        file = json.loads(json.dumps(temp))
        file["index"] = int(index)
        file["expire_time"] = int(expire_time)
        group["files"][str(int(index))] = file
        group["temp"] = None
        _save_profiles(data)
        return True


# Changes the phrase `old_id` in the saved file `index` of the save `save_id` to the phrase `new_id` at the level `grade`.
# Returns whether the file held that phrase.
def replace_curse_save_phrase(account_id: str, save_id, index: int, old_id, new_id, grade) -> bool:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        file = (((data.get(account_id) or {}).get("curse_saves") or {}).get(str(int(save_id))) or {}).get("files", {}).get(str(int(index)))
        if not file:
            return False
        for entry in file.get("ability_list") or []:
            if int(entry.get("id")) == int(old_id):
                entry["id"], entry["level"] = int(new_id), int(grade)
                _save_profiles(data)
                return True
        return False


# Deletes every saved file whose expire time has come at the time `now`; a file with no expire time is kept.
# Returns whether any file was deleted.
def purge_expired_curse_saves(account_id: str, now: int) -> bool:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        groups = (data.get(account_id) or {}).get("curse_saves") or {}
        changed = False
        for group in groups.values():
            for idx, f in list((group.get("files") or {}).items()):
                if 0 < int(f.get("expire_time") or 0) <= int(now):
                    del group["files"][idx]
                    changed = True
        if changed:
            _save_profiles(data)
        return changed


# Saves `index` as the number of the file used for the quick start.
def set_curse_quick_file(account_id: str, index: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        data.setdefault(account_id, {})["curse_quick_file"] = int(index)
        _save_profiles(data)


# The number of the file used for the quick start, or None when none was chosen.
def get_curse_quick_file(account_id: str) -> Optional[int]:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        return (data.get(account_id) or {}).get("curse_quick_file")


# Sets the name of the file `index` of the save `save_id` to `name`.
# Returns False when there is no such file.
def rename_curse_save(account_id: str, save_id: int, index: int, name: str) -> bool:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        group = _curse_save_group(data.setdefault(account_id, {}), save_id)
        file = group["files"].get(str(int(index)))
        if not file:
            return False
        file["name"] = str(name)
        _save_profiles(data)
        return True


# Deletes the file `index` of the save `save_id`.
# Returns False when there is no such file.
def remove_curse_save(account_id: str, save_id: int, index: int) -> bool:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        group = _curse_save_group(data.setdefault(account_id, {}), save_id)
        if group["files"].pop(str(int(index)), None) is None:
            return False
        _save_profiles(data)
        return True


# The ids of the Tome of Fate blessings the account unlocked, as a set.
get_curse_bless_unlocked = SavedIds("curse_bless_unlocked").as_set


# Records that the blessing `bless_id` is unlocked; the ids are kept as a sorted list.
def mark_curse_bless_unlocked(account_id: str, bless_id) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        unlocked = set(acct.get("curse_bless_unlocked") or [])
        unlocked.add(int(bless_id))
        acct["curse_bless_unlocked"] = sorted(unlocked)
        _save_profiles(data)


# The Tome of Fate progress of each configuration, as a table from configuration id to the floors passed and its bit value.
def get_curse_ring_progress(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        raw = (data.get(account_id) or {}).get("curse_ring_progress") or {}
        return {int(k): {"pass_flooridx": int(v.get("pass_flooridx", 0)), "bit": int(v.get("bit", 0))}
                for k, v in raw.items()}


# Saves that `floors_passed` floors of the configuration `config_id` were passed, when that is more than before.
# Returns the progress of the configuration and whether it grew.
def record_curse_ring_pass(account_id: str, config_id: int, floors_passed: int) -> tuple:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        prog = acct.setdefault("curse_ring_progress", {})
        row = prog.setdefault(str(int(config_id)), {"pass_flooridx": 0, "bit": 0})
        changed = int(floors_passed) > int(row.get("pass_flooridx", 0))
        if changed:
            row["pass_flooridx"] = int(floors_passed)
            _save_profiles(data)
        return {"pass_flooridx": int(row["pass_flooridx"]), "bit": int(row.get("bit", 0))}, changed


# The destiny level of each ring type, as a table from ring type to level.
def get_curse_destiny_levels(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        raw = (data.get(account_id) or {}).get("curse_destiny") or {}
        return {int(k): int(v) for k, v in raw.items()}


# Adds `amount` to the destiny level of the ring type `ring_type`, kept between 0 and `max_level`.
# Returns the new level.
def add_curse_destiny_level(account_id: str, ring_type: int, amount: int, max_level: int) -> int:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        levels = acct.setdefault("curse_destiny", {})
        new = max(0, min(int(levels.get(str(int(ring_type)), 0)) + int(amount), int(max_level)))
        levels[str(int(ring_type))] = new
        _save_profiles(data)
        return new


# The drop chosen for each drop group, as a table from group id to the index of the drop.
def get_curse_drop_selection(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        raw = ((_load_profiles().get(account_id) or {}).get("curse_drop_select")) or {}
        return {int(k): int(v) for k, v in raw.items()}


# Saves that the drop at `drop_index` is chosen for the drop group `group_id`.
def set_curse_drop_selection(account_id: str, group_id: int, drop_index: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        data.setdefault(account_id, {}).setdefault("curse_drop_select", {})[str(int(group_id))] = int(drop_index)
        _save_profiles(data)


# The week number kept for the Tome of Fate keys, or None when none was saved.
def get_curse_key_week(account_id: str) -> Optional[int]:
    account_id = str(account_id)
    with _lock:
        v = (_load_profiles().get(account_id) or {}).get("curse_key_week")
        return None if v is None else int(v)


# Saves `week` as the week number kept for the Tome of Fate keys.
def set_curse_key_week(account_id: str, week: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        data.setdefault(account_id, {})["curse_key_week"] = int(week)
        _save_profiles(data)


# The illustrated book of the Tome of Fate, as a table from item type to the sorted ids of the items the account has seen.
def get_curse_illustrated(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        raw = (data.get(account_id) or {}).get("curse_illustrated") or {}
        return {int(k): sorted(int(i) for i in v) for k, v in raw.items()}


# Adds the item `item_id` of the type `item_type` to the illustrated book.
# Returns False, and changes nothing, when it was already in the book.
def add_curse_illustrated(account_id: str, item_type: int, item_id: int) -> bool:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        book = acct.setdefault("curse_illustrated", {})
        ids = set(int(i) for i in book.get(str(int(item_type))) or [])
        if int(item_id) in ids:
            return False
        ids.add(int(item_id))
        book[str(int(item_type))] = sorted(ids)
        _save_profiles(data)
        return True


# The ids of the illustrated book tasks the account claimed, as a set.
def get_curse_illustrated_tasks_claimed(account_id: str) -> set:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        return set((data.get(account_id) or {}).get("curse_illustrated_tasks_claimed") or [])


# Records a claimed illustrated book task; it saves only when the id is new, so a task is never claimed twice.
mark_curse_illustrated_task_claimed = SavedIds("curse_illustrated_tasks_claimed").claim
# A copy of how many of each good the account bought in the Tome of Fate shop, by good id.
get_curse_ring_shop_buy_counts = SavedDict("curse_ring_shop_buy").shallow_copy


# Adds `num` to the number of times the good `good_id` was bought in the Tome of Fate shop.
def add_curse_ring_shop_buy_count(account_id: str, good_id, num) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        counts = acct.setdefault("curse_ring_shop_buy", {})
        counts[str(good_id)] = int(counts.get(str(good_id), 0)) + int(num)
        _save_profiles(data)


# Saves `result` as the result of the Tome of Fate run of the episode `episode_id`.
def set_curse_run_result(account_id: str, episode_id: int, result: dict) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        runs = acct.setdefault("curse_run_results", {})
        runs[str(episode_id)] = result
        _save_profiles(data)


# The saved result of the Tome of Fate run of the episode `episode_id`, or None.
def get_curse_run_result(account_id: str, episode_id: int) -> Optional[dict]:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        return (acct.get("curse_run_results") or {}).get(str(episode_id))


# A copy of the progress of the weekly Tome of Fate tasks, by kind of progress.
get_curse_week_progress = SavedDict("curse_week_progress").shallow_copy


# Starts the weekly tasks over when `week` is a new week: the progress and the claimed tasks are cleared and it returns True.
# The first week an account is seen is only recorded, and the same week again does nothing; both return False.
def apply_curse_week_reset(account_id: str, week: int) -> bool:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        last = acct.get("curse_week_task_week")
        if last == int(week):
            return False
        acct["curse_week_task_week"] = int(week)
        if last is None:
            _save_profiles(data)
            return False
        acct["curse_week_progress"] = {}
        acct["curse_week_tasks_claimed"] = []
        _save_profiles(data)
        return True


# Adds `amount` to the weekly progress of the kind `kind` and returns the new value.
def increment_curse_week_progress(account_id: str, kind: str, amount: int = 1) -> int:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        progress = acct.setdefault("curse_week_progress", {})
        progress[kind] = int(progress.get(kind, 0)) + amount
        _save_profiles(data)
        return progress[kind]


# Saves the Tome of Fate run in progress: its episode and the floor it is on.
def set_curse_ring_active_run(account_id: str, episode_id: int, floor_idx: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        acct["curse_ring_active_run"] = {
            "episode_id": int(episode_id), "floor_idx": int(floor_idx),
        }
        _save_profiles(data)


# A copy of the Tome of Fate run in progress, or None when there is none.
def get_curse_ring_active_run(account_id: str) -> Optional[dict]:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        run = acct.get("curse_ring_active_run")
        return dict(run) if run else None


# Drops the Tome of Fate run in progress together with its snapshot.
# Nothing is saved when neither existed.
def clear_curse_ring_active_run(account_id: str) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        changed = acct.pop("curse_ring_active_run", None) is not None
        changed = (acct.pop("curse_ring_run_snapshot", None) is not None) or changed
        if changed:
            _save_profiles(data)


# Stores `value` as the snapshot of the Tome of Fate run in progress, replacing the earlier one.
set_curse_ring_run_snapshot = SavedRecord("curse_ring_run_snapshot").replace


# A separate copy of the snapshot of the Tome of Fate run in progress, or None when there is none.
# It is copied through JSON, so a caller changing it cannot change the saved data.
def get_curse_ring_run_snapshot(account_id: str) -> Optional[dict]:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        snap = (data.get(account_id) or {}).get("curse_ring_run_snapshot")
        return json.loads(json.dumps(snap)) if snap else None


# The ids of the weekly Tome of Fate tasks the account claimed, as a set.
get_curse_week_tasks_claimed = SavedIds("curse_week_tasks_claimed").as_set
# Records a claimed weekly Tome of Fate task; it saves only when the id is new, so a task is never claimed twice.
mark_curse_week_task_claimed = SavedIds("curse_week_tasks_claimed").claim
