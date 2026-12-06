# The heroes of an account: weapon instances, hero progress, skill progress and favor.

from typing import Optional
import time as _time

from account_data.base import _get_account_warehouse, _load_profiles, _load_warehouses, _lock, _save_profiles, _save_warehouses, load_profile


# The stats of a new weapon instance: level 1, break level 1, advance 1, no experience and not locked.
# They fill in what an instance does not store, so a saved instance needs only the stats that differ.
DEFAULT_INSTANCE_STATS = {"lv": 1, "break_lv": 1, "advance": 1, "exp": 0, "locked": False}


# All weapon instances of an account, as a table from instance id to its stats.
# Each has the default stats filled in under what is saved.
def list_instances(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_warehouses()
    acct = data.get(account_id) or {}
    out = {}
    for iid, inst in (acct.get("instances") or {}).items():
        merged = dict(DEFAULT_INSTANCE_STATS)
        merged.update(inst)
        out[int(iid)] = merged
    return out


# The stats of the weapon instance `instance_id`, with the defaults filled in, or None when the account has none.
def get_instance(account_id: str, instance_id: Optional[int]):
    account_id = str(account_id)
    with _lock:
        data = _load_warehouses()
    acct = data.get(account_id) or {}
    inst = (acct.get("instances") or {}).get(str(instance_id))
    if inst is None:
        return None
    merged = dict(DEFAULT_INSTANCE_STATS)
    merged.update(inst)
    return merged


# Gives the account a new instance of the weapon `weapon_id` for the hero `buddy_id`, and returns its instance id.
# `stat_overrides` replace the default stats, and the creation time is saved with it.
def add_instance(account_id: str, weapon_id: int, buddy_id: int, **stat_overrides) -> int:
    account_id = str(account_id)
    with _lock:
        data = _load_warehouses()
        acct = _get_account_warehouse(data, account_id)
        instance_id = acct["next_instance_id"]
        acct["next_instance_id"] = instance_id + 1
        stats = dict(DEFAULT_INSTANCE_STATS)
        stats.update(stat_overrides)
        acct["instances"][str(instance_id)] = {
            "weapon_id": weapon_id,
            "buddy_id": buddy_id,
            "create_time": int(_time.time()),
            **stats,
        }
        _save_warehouses(data)
        return instance_id


# Sets each of `fields` on the weapon instance `instance_id` and returns a copy of the result.
# It returns None, and saves nothing, when the account has no such instance.
def update_instance(account_id: str, instance_id, **fields) -> Optional[dict]:
    account_id = str(account_id)
    with _lock:
        data = _load_warehouses()
        acct = data.get(account_id) or {}
        inst = (acct.get("instances") or {}).get(str(instance_id))
        if inst is None:
            return None
        inst.update(fields)
        _save_warehouses(data)
        return dict(inst)


# Deletes the weapon instance `instance_id` and returns whether it was deleted.
# A locked instance is kept unless `bypass_lock` is set, and the one a hero has equipped is always kept.
def delete_instance(account_id: str, instance_id: int, bypass_lock: bool = False) -> bool:
    account_id = str(account_id)
    with _lock:
        data = _load_warehouses()
        acct = data.get(account_id) or {}
        instances = acct.get("instances") or {}
        inst = instances.get(str(instance_id))
        if inst is None:
            return False
        if inst.get("locked") and not bypass_lock:
            return False
        equipped = acct.get("equipped") or {}
        if equipped.get(str(inst["buddy_id"])) == instance_id:
            return False
        del instances[str(instance_id)]
        _save_warehouses(data)
        return True


# The instance id of the weapon that hero `buddy_id` has equipped, or None when it has none.
def get_equipped_instance_id(account_id: str, buddy_id: int) -> Optional[int]:
    account_id = str(account_id)
    with _lock:
        data = _load_warehouses()
    acct = data.get(account_id) or {}
    val = (acct.get("equipped") or {}).get(str(buddy_id))
    return int(val) if val is not None else None


# Saves that hero `buddy_id` has the weapon instance `instance_id` equipped.
def set_equipped_instance_id(account_id: str, buddy_id: int, instance_id) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_warehouses()
        acct = _get_account_warehouse(data, account_id)
        acct["equipped"][str(buddy_id)] = instance_id
        _save_warehouses(data)


# Gives the account the hero `buddy_id` with a new instance of the starter weapon `blue_weapon_id`, equipped.
# A hero that already has a weapon equipped is left as it is, and its equipped instance id is returned.
def unlock_buddy_with_starter_weapon(account_id: str, buddy_id: int, blue_weapon_id: int) -> int:
    account_id = str(account_id)
    existing = get_equipped_instance_id(account_id, buddy_id)
    if existing is not None:
        return existing
    get_buddy_progress(account_id, buddy_id)
    update_buddy_progress(account_id, buddy_id)
    instance_id = add_instance(account_id, blue_weapon_id, buddy_id)
    set_equipped_instance_id(account_id, buddy_id, instance_id)
    return instance_id


# The progress of a new hero: level 1, break level 1, advance 1, talent level 1 and no experience.
# It fills in what a hero does not store, so a saved hero needs only the values that differ.
DEFAULT_BUDDY_PROGRESS = {"lv": 1, "break_lv": 1, "advance": 1, "talent_lv": 1, "exp": 0}


# The progress of hero `buddy_id`, with the defaults filled in, also for a hero the account does not own.
def get_buddy_progress(account_id: str, buddy_id: int) -> dict:
    profile = load_profile(account_id)
    all_progress = profile.get("buddy_progress") or {}
    stored = all_progress.get(str(buddy_id))
    if not stored:
        return dict(DEFAULT_BUDDY_PROGRESS)
    merged = dict(DEFAULT_BUDDY_PROGRESS)
    merged.update(stored)
    return merged


# Whether the account owns the hero `buddy_id`, which is whether it has a saved progress for it.
def is_buddy_owned(account_id: str, buddy_id: int) -> bool:
    profile = load_profile(account_id)
    all_progress = profile.get("buddy_progress") or {}
    return str(buddy_id) in all_progress


# The ids of the heroes the account owns, sorted.
def list_owned_buddy_ids(account_id: str) -> list:
    profile = load_profile(account_id)
    all_progress = profile.get("buddy_progress") or {}
    return sorted(int(bid) for bid in all_progress.keys())


# Sets each of `fields` on the progress of hero `buddy_id` and returns a copy of the result.
# It also makes the account own the hero, since owning one is having its progress saved.
def update_buddy_progress(account_id: str, buddy_id: int, **fields) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        all_progress = acct.setdefault("buddy_progress", {})
        stored = dict(DEFAULT_BUDDY_PROGRESS)
        stored.update(all_progress.get(str(buddy_id)) or {})
        stored.update(fields)
        all_progress[str(buddy_id)] = stored
        _save_profiles(data)
        return dict(stored)


# The progress of a skill that was never upgraded: level 1.
DEFAULT_SKILL_PROGRESS = {"lv": 1}


# The key under which the progress of skill `skill_id` of hero `buddy_id` is saved: the two ids joined by a colon.
def _skill_key(buddy_id: int, skill_id: Optional[int]) -> str:
    return f"{buddy_id}:{skill_id}"


# The progress of skill `skill_id` of hero `buddy_id`, with the defaults filled in.
def get_skill_progress(account_id: str, buddy_id: int, skill_id: Optional[int]) -> dict:
    profile = load_profile(account_id)
    all_progress = profile.get("skill_progress") or {}
    stored = all_progress.get(_skill_key(buddy_id, skill_id))
    if not stored:
        return dict(DEFAULT_SKILL_PROGRESS)
    merged = dict(DEFAULT_SKILL_PROGRESS)
    merged.update(stored)
    return merged


# How many times the skills of each hero were upgraded, as a table from hero to upgrades.
# A skill starts at the default level and only an upgrade raises it, so the levels gained are the upgrades done.
def get_skill_upgrades_by_buddy(account_id: str) -> dict:
    upgrades: dict = {}
    for key, progress in (load_profile(account_id).get("skill_progress") or {}).items():
        buddy_id = int(str(key).split(":")[0])
        gained = max(0, int(progress.get("lv", DEFAULT_SKILL_PROGRESS["lv"])) - DEFAULT_SKILL_PROGRESS["lv"])
        upgrades[buddy_id] = upgrades.get(buddy_id, 0) + gained
    return upgrades


# Sets each of `fields` on the progress of skill `skill_id` of hero `buddy_id` and returns a copy of the result.
def update_skill_progress(account_id: str, buddy_id: int, skill_id, **fields) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        all_progress = acct.setdefault("skill_progress", {})
        key = _skill_key(buddy_id, skill_id)
        stored = dict(DEFAULT_SKILL_PROGRESS)
        stored.update(all_progress.get(key) or {})
        stored.update(fields)
        all_progress[key] = stored
        _save_profiles(data)
        return dict(stored)


# The favor of hero `buddy_id`: its level, its experience, the experience already given by items and the award level taken.
# A hero with no saved favor starts at level 1 with nothing given.
def get_buddy_favor(account_id: str, buddy_id: int) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        row = (acct.get("buddy_favor") or {}).get(str(buddy_id)) or {}
        return {
            "favor_lv": row.get("favor_lv", 1),
            "favor_exp": row.get("favor_exp", 0),
            "favor_item_already_exp": row.get("favor_item_already_exp", 0),
            "gained_favor_award_level": row.get("gained_favor_award_level", 1),
        }


# Saves the favor of hero `buddy_id`: its level, its experience, the experience already given by items and the award level taken.
def set_buddy_favor(account_id: str, buddy_id: int, favor_lv: int, favor_exp: int,
                     favor_item_already_exp: int, gained_favor_award_level: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        favors = acct.setdefault("buddy_favor", {})
        favors[str(buddy_id)] = {
            "favor_lv": favor_lv,
            "favor_exp": favor_exp,
            "favor_item_already_exp": favor_item_already_exp,
            "gained_favor_award_level": gained_favor_award_level,
        }
        _save_profiles(data)
