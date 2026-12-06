# Brute Force handicaps, floor scores, records and score tasks.

from typing import Callable, Optional

import state_store
from core import event_tasks, task_states
from features.brute_force import data


# The score coefficient for the picked handicaps, to two places.
def coefficient(entry_ids: list) -> float:
    total = data.BASE_COEFFICIENT
    for entry_id in entry_ids:
        entry = data.ENTRIES.get(entry_id)
        if entry:
            total += entry[1]
    return round(total, 2)


# The picked handicaps' buffs as (skills the fight server casts, battle buffs the game applies).
def buffs_for(entry_ids: list) -> tuple[list, list]:
    skills, battle = [], []
    for entry_id in entry_ids:
        entry = data.ENTRIES.get(entry_id)
        if entry:
            (battle if entry[0] in data.BATTLE_BUFFS else skills).append(entry[0])
    return skills, battle


# The score for clearing a floor with this many kills in this time, times the handicap coefficient.
def floor_score(kills: int, floor_seconds: float, coeff: float) -> int:
    kills, seconds = max(0, int(kills or 0)), max(0.0, float(floor_seconds or 0.0))
    performance = data.SCORE_SCALE * (kills ** data.SCORE_POWER)
    if seconds > data.PAR_SECONDS:
        performance *= data.DECAY ** ((seconds - data.PAR_SECONDS) / data.WINDOW_SECONDS)
    return int(round(performance * float(coeff or 1.0)))


# A tier's best saved score.
def best_score(scores: dict, tier) -> int:
    return int((scores.get(str(tier)) or {}).get("score", 0))


# Every tier as the game's tier list shows it: open, with no end time and no extra rewards.
def tier_list(scores: dict) -> list:
    listed = []
    for tier, _name, _kind, _stage, _fight in data.TIERS:
        best = best_score(scores, tier)
        listed.append({"id": tier, "is_open": True, "end_time": 0, "score": best, "history_max_score": best,
                       "addition_award_lv": 0, "addition_award_ids": [], "privilege_ids": []})
    return listed


# Every score task as the game's task list shows it, with the tier's best score as its progress.
def task_entries(account_id: str) -> list:
    scores = state_store.get_infinite_scores(account_id) if account_id else {}
    claimed = set(state_store.get_infinite_tasks_claimed(account_id) if account_id else [])
    listed = []
    for task_id in data.SCORE_TASK_IDS:
        stage, needed = data.SCORE_TASKS[task_id]
        best = best_score(scores, data.TIER_BY_STAGE.get(stage))
        listed.append(task_states.entry(task_id, task_id in claimed, best >= needed, best))
    return listed


# Claims the requested score tasks that are reached and not claimed yet, once each.
# Their items are paid through `add_item(item, count)`.
# Returns ({item: total}, ids claimed).
# These tasks were marked claimed without paying anything, although the game's list shows each one's items.
def claim_score_tasks(account_id: str, task_ids: list, add_item: Callable[[int, int], None]) -> tuple[dict, list]:
    if not account_id:
        return {}, []
    scores = state_store.get_infinite_scores(account_id)

    # The items of a score task that is reached, or None.
    def reward_of(task_id: int) -> Optional[list]:
        if task_id not in data.SCORE_TASKS:
            return None
        stage, needed = data.SCORE_TASKS[task_id]
        reached = best_score(scores, data.TIER_BY_STAGE.get(stage)) >= needed
        return data.SCORE_REWARDS.get(task_id, []) if reached else None

    return event_tasks.claim_listed(task_ids, set(state_store.get_infinite_tasks_claimed(account_id)), reward_of, add_item,
                                    lambda task_id: state_store.mark_infinite_task_claimed(account_id, task_id))


# The tower of a stage on floor `floor` (kept within its floors): one room per floor, with no teleporting.
def tower(stage: int, tower_id: int, floor: int, tower_uuid: int) -> dict:
    info = data.STAGES[stage]
    floors = [{"map_id": map_id, "status": 0, "floor_idx": number, "preview_status": False, "room_tbl": [
        {"room_num": 1, "room_id": map_id, "status": 0, "pack_custom_info": "", "pack_special_status": "",
         "random_room": False, "random_room_connect": [], "lock_list": [], "maze_room": False,
         "maze_room_connect": [], "room_tp_open": False}]}
        for number, map_id in enumerate(info["floors"], 1)]
    floor = max(1, min(int(floor or 1), len(info["floors"])))
    return {"tower_id": tower_id, "floor_list": floors, "start_floor_idx": floor, "cur_floor_idx": floor,
            "cur_room_num": 1, "cur_tp_dir": info.get("cur_tp_dir", 1), "tower_uuid": tower_uuid, "node_id": 0}
