# Tome of Fate save slots: the builds kept from finished runs, and quick clears started from one.

import json
from typing import Optional

import clock
import state_store
from core import daily_reset
from features.tome_of_fate import data

# Parts of a saved build the game is not sent; the fight server needs them to start a quick clear.
HIDDEN_BUILD_FIELDS = ("lost_value", "debuff_list", "hero_hp", "light_dust")


# A saved build as the game receives it.
def wire(build: dict) -> dict:
    return {key: value for key, value in build.items() if key not in HIDDEN_BUILD_FIELDS}


# Removes saves whose week has ended.
def _purge(account_id: str) -> None:
    state_store.purge_expired_curse_saves(account_id, int(clock.time()))


# One save group as the game receives it: its slots in order, plus the unsaved build of the last run, if any.
# `group` is the saved record if already read.
def entry(account_id: str, group_id: int, group: Optional[dict] = None) -> dict:
    _purge(account_id)
    if group is None:
        group = state_store.get_curse_saves(account_id).get(str(group_id)) or {"files": {}, "temp": None}
    slots = sorted(group.get("files", {}).items(), key=lambda slot: int(slot[0]))
    listed = {"id": int(group_id), "save_list": [wire(build) for _slot, build in slots]}
    if group.get("temp"):
        listed["temp_save_data"] = wire(group["temp"])
    return listed


# Every save group, as the game receives them.
def entries(account_id: str) -> list:
    _purge(account_id)
    saved = state_store.get_curse_saves(account_id)
    return [entry(account_id, group_id, saved.get(str(group_id))) for group_id in sorted(data.SAVE_GROUPS)]


# Picks the slot quick clears start from. Any group's slot of that number counts.
# Returns (answer, log text).
def pick_quick_slot(account_id: str, body: dict) -> tuple[int, str]:
    slot = int(body.get("save_idx") or 0)
    _purge(account_id)
    if not any(str(slot) in (group.get("files") or {}) for group in state_store.get_curse_saves(account_id).values()):
        return data.BAD_REQUEST, f"CURSE_RING set_save_id: no file in slot {slot}"
    state_store.set_curse_quick_file(account_id, slot)
    return 0, f"CURSE_RING quick fight will start from save slot {slot}"


# Keeps the last run's build in a slot, renames a slot or removes one, according to `message`.
# Returns (answer, log text, group to resend or None).
def change_slot(account_id: str, message: str, body: dict) -> tuple[int, str, Optional[int]]:
    group_id, slot = int(body.get("save_id") or 0), int(body.get("save_idx") or 0)
    group = data.SAVE_GROUPS.get(group_id)
    if group is None or not 1 <= slot <= int(group["limit"]):
        return data.BAD_REQUEST, f"CURSE_RING {message}: bad save_id {group_id} / slot {slot}", None
    if message == "c2gs_activity_curse_set_save_data":
        weekly = int(group.get("time_limit") or 0) == data.WEEKLY_SAVE
        expires = daily_reset.next_week_start(int(clock.time())) if weekly else 0    # 0 means never
        changed = state_store.commit_curse_save_temp(account_id, group_id, slot, expires)
        what = "saved the run-end build into slot"
    elif message == "c2gs_activity_curse_change_name":
        changed = state_store.rename_curse_save(account_id, group_id, slot, body.get("name") or "")
        what = "renamed slot"
    else:
        changed = state_store.remove_curse_save(account_id, group_id, slot)
        what = "removed slot"
    if not changed:
        return data.BAD_REQUEST, f"CURSE_RING {message}: nothing to do for save {group_id} slot {slot}", None
    return 0, f"CURSE_RING {what} {slot} of save group {group_id}", group_id


# Keeps a finished run's build as its save group's unsaved build.
# `equations` are the run's segments and `sect` its sect, used if the build names none.
# Returns (group, build), or None for stages without save slots.
def keep_run_build(account_id: str, stage: int, build: dict, equations: dict, sect: int) -> Optional[tuple[int, dict]]:
    group_id = data.STAGE_SAVE_GROUP.get(stage)
    if group_id is None or not account_id or group_id not in data.SAVE_GROUPS:
        return None
    kept = {
        "ornament_list": [int(ornament) for ornament in build.get("ornaments", [])],
        "ability_list": [{"id": int(ability["id"]), "level": int(ability["level"])}
                         for ability in build.get("abilities", [])],
        "equation_list": [{"id": int(key), "level": int(equation.get("level") or 1),
                           "branch_id": int(equation.get("branch_id") or 0)}
                          for key, equation in sorted(equations.items())],
        "expire_time": 0, "index": 0,    # set when the player saves it into a slot
        "sect": int(build.get("sect") or sect or 0),
        "lost_value": int(build.get("lost_value") or 0),
        "light_dust": int(build.get("light_dust") or 0),
        "debuff_list": [int(debuff) for debuff in build.get("debuffs", [])],
        "hero_hp": {str(hero): float(hp) for hero, hp in (build.get("hero_hp") or {}).items()},
    }
    state_store.set_curse_save_temp(account_id, group_id, kept)
    return group_id, kept


# Starts a quick clear from the picked slot of the stage's save group, with the reward multiple the player chose.
# Returns (answer, log text, the quick clear's state or None).
def start_quick(account_id: str, stage: int, info: dict, body: dict) -> tuple[int, str, Optional[dict]]:
    if not account_id:
        return data.BAD_REQUEST, "", None
    _purge(account_id)
    slot = state_store.get_curse_quick_file(account_id)
    group_id = data.STAGE_SAVE_GROUP.get(stage)
    group = state_store.get_curse_saves(account_id).get(str(group_id)) or {}
    build = (group.get("files") or {}).get(str(slot))
    if not build:
        return data.BAD_REQUEST, f"CURSE_RING quick fight refused: no usable save file (slot {slot}, group {group_id})", None
    multiple = max(1, min(data.MAX_QUICK_MULTIPLE, int(body.get("challenge_multiple") or 1)))
    item, cost = info["consume_item_id"], int(info["consume_count"] or 0) * multiple
    if item and cost:
        held = state_store.get_res_amounts(account_id).get(item, 0)
        if held < cost:
            return data.NOT_ENOUGH, f"CURSE_RING quick fight refused: needs {cost} of item {item}, has {held}", None
    quick = {"file": json.loads(json.dumps(build)), "mult": multiple, "slot": int(slot), "save_id": int(group_id),
             "keys": cost, "key_item": item}    # the build is copied, so the fight cannot change the saved one
    text = (f"CURSE_RING quick fight x{multiple} from slot {slot} ({build.get('name') or 'unnamed'}): "
            f"school {build.get('sect')}, {len(build.get('ability_list') or [])} phrases, "
            f"{len(build.get('ornament_list') or [])} ornaments, {len(build.get('equation_list') or [])} fragments, "
            f"cost {cost} of item {item}")
    return 0, text, quick


# Rewrites one word fragment ("ability") in a quick clear's saved slot and running copy. Returns False if it cannot.
def reforge(account_id: str, quick: Optional[dict], old_id: int, new_id: int, grade: int) -> bool:
    if not quick or not account_id or "save_id" not in quick:
        return False
    if not state_store.replace_curse_save_phrase(account_id, quick["save_id"], quick["slot"], old_id, new_id, grade):
        return False
    for ability in quick["file"].get("ability_list") or []:
        if int(ability.get("id")) == int(old_id):
            ability["id"], ability["level"] = int(new_id), int(grade)
    return True
