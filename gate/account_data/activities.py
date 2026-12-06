# The limited-time activities of an account: minigames, sign-ins, notices and their claimed rewards.

from typing import Optional
import time as _time

from saved_fields import SavedIds
from account_data.base import _load_profiles, _lock, _save_profiles


# The shooting game's targets of the day and the day index they were made for.
# Both are None until the first game.
def get_shooting_game_state(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        st = acct.get("shooting_game") or {}
        return {"targets": st.get("targets"), "day_index": st.get("day_index")}


# Saves the targets of the shooting game and the day index `day_index` they belong to.
def set_shooting_game_targets(account_id: str, targets: list, day_index: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        st = acct.setdefault("shooting_game", {})
        st["targets"] = targets
        st["day_index"] = day_index
        _save_profiles(data)


# Adds `count` to the total won of the item `item_id` in the shooting game and returns the new total.
def add_shooting_game_reward(account_id: str, item_id: int, count: int) -> int:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        totals = acct.setdefault("shooting_game_rewards", {})
        key = str(item_id)
        totals[key] = totals.get(key, 0) + count
        _save_profiles(data)
        return totals[key]


# The totals won in the shooting game, as a table from item id to count.
def get_shooting_game_rewards(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        totals = acct.get("shooting_game_rewards") or {}
        return {int(k): v for k, v in totals.items()}


# The fishing game result of each episode, as a table from episode id to its result.
def get_fish_game_episodes(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        eps = acct.get("fish_game_episodes") or {}
        return {int(k): v for k, v in eps.items()}


# Saves a fishing game result without lowering anything: the best score, every star ever earned, and a pass stays a pass.
# Returns the saved result together with the episode id.
def set_fish_game_episode(account_id: str, episode_id: int, score: int, star_map: list, is_pass: bool) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        eps = acct.setdefault("fish_game_episodes", {})
        key = str(episode_id)
        cur = eps.get(key) or {"score": 0, "star_map": [], "is_pass": False}
        merged = {
            "score": max(int(cur.get("score") or 0), int(score or 0)),
            "star_map": sorted(set(cur.get("star_map") or []) | set(star_map or [])),
            "is_pass": bool(cur.get("is_pass")) or bool(is_pass),
        }
        eps[key] = merged
        _save_profiles(data)
        return {"episode_id": int(episode_id), **merged}


# The ids of the fishing game tasks the account claimed, as a set.
get_fish_game_tasks_claimed = SavedIds("fish_game_tasks_claimed").as_set
# Records a claimed fishing game task; it saves only when the id is new, so a task is never claimed twice.
mark_fish_game_task_claimed = SavedIds("fish_game_tasks_claimed").claim


# The version event's episodes, with whether each was passed and how often it was cleared, and the coins earned in all.
def get_version_episode_state(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        st = acct.get("version_episode") or {}
        return {
            "episodes": dict(st.get("episodes") or {}),
            "lifetime_coin_earned": int(st.get("lifetime_coin_earned", 0)),
        }


# Marks the version event stage `point_id` as passed and counts one more clear of it.
# Returns a copy of its record.
def mark_version_episode_pass(account_id: str, point_id: int) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        st = acct.setdefault("version_episode", {})
        eps = st.setdefault("episodes", {})
        key = str(point_id)
        rec = eps.get(key) or {"is_pass": False, "clear_count": 0}
        rec["is_pass"] = True
        rec["clear_count"] = int(rec.get("clear_count", 0)) + 1
        eps[key] = rec
        _save_profiles(data)
        return dict(rec)


# Adds `amount` to the coins the account earned in the version event and returns the new total.
def add_version_episode_lifetime_coin(account_id: str, amount: int) -> int:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        st = acct.setdefault("version_episode", {})
        total = int(st.get("lifetime_coin_earned", 0)) + int(amount)
        st["lifetime_coin_earned"] = total
        _save_profiles(data)
        return total


# The Summer Feast Stall state: the best score of each episode, the level of each system and the finished system tasks.
# It also holds the score earned in all.
def get_barbecue_state(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        st = acct.get("barbecue") or {}
        return {
            "episodes": dict(st.get("episodes") or {}),
            "sys_lv": dict(st.get("sys_lv") or {}),
            "finished_sys_task_ids": list(st.get("finished_sys_task_ids") or []),
            "lifetime_score": int(st.get("lifetime_score", 0)),
        }


# Saves the score `score` of the stall episode `episode_id` when it beats the saved one.
# Returns the best score and whether this was a new best.
def set_barbecue_episode_score(account_id: str, episode_id, score) -> tuple:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        st = acct.setdefault("barbecue", {})
        eps = st.setdefault("episodes", {})
        key = str(episode_id)
        prev = int(eps.get(key, 0))
        new_best = max(prev, int(score))
        eps[key] = new_best
        _save_profiles(data)
        return new_best, new_best > prev


# Adds `amount` to the stall score earned in all and returns the new total.
def add_barbecue_lifetime_score(account_id: str, amount: int) -> int:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        st = acct.setdefault("barbecue", {})
        total = int(st.get("lifetime_score", 0)) + int(amount)
        st["lifetime_score"] = total
        _save_profiles(data)
        return total


# Saves the level `lv` of the stall system `sys_id`.
def set_barbecue_sys_lv(account_id: str, sys_id: int, lv: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        st = acct.setdefault("barbecue", {})
        sys_lv = st.setdefault("sys_lv", {})
        sys_lv[str(sys_id)] = int(lv)
        _save_profiles(data)


# Records that the stall system task `sys_task_id` is finished; nothing is written when it was already.
def mark_barbecue_sys_task_finished(account_id: str, sys_task_id: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        st = acct.setdefault("barbecue", {})
        finished = set(st.get("finished_sys_task_ids") or [])
        if int(sys_task_id) not in finished:
            finished.add(int(sys_task_id))
            st["finished_sys_task_ids"] = sorted(finished)
            _save_profiles(data)


# The ids of the stall tasks the account claimed, as a set.
get_barbecue_tasks_claimed = SavedIds("barbecue_tasks_claimed").as_set
# Records a claimed stall task; it saves only when the id is new, so a task is never claimed twice.
mark_barbecue_task_claimed = SavedIds("barbecue_tasks_claimed").claim
# The ids of the version event tasks the account claimed, as a set.
get_version_episode_tasks_claimed = SavedIds("version_episode_tasks_claimed").as_set
# Records a claimed version event task; it saves only when the id is new, so a task is never claimed twice.
mark_version_episode_task_claimed = SavedIds("version_episode_tasks_claimed").claim


# The day index on which the account last claimed the daily login reward of the shooting game, or None.
def get_daily_login_claimed_day(account_id: str) -> Optional[int]:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        return acct.get("shooting_game_daily_login_day")


# Saves `day_index` as the day the daily login reward of the shooting game was claimed.
def mark_daily_login_claimed(account_id: str, day_index: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        acct["shooting_game_daily_login_day"] = day_index
        _save_profiles(data)


# The ids of the shooting game's counter tasks the account claimed, as a set.
get_shooting_tasks_claimed = SavedIds("shooting_tasks_claimed").as_set
# Records a claimed shooting game task; it saves only when the id is new, so a task is never claimed twice.
mark_shooting_task_claimed = SavedIds("shooting_tasks_claimed").claim


# What the shooting game's tasks have counted since this was kept: Clarity spent and commissions done, by counter name.
def get_shooting_counts(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        return dict((data.get(account_id) or {}).get("shooting_game_counts") or {})


# Adds `amount` to the shooting game's counter `name` (a task counts from the moment it is first counted).
def add_shooting_count(account_id: str, name: str, amount: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        counts = data.setdefault(account_id, {}).setdefault("shooting_game_counts", {})
        counts[name] = int(counts.get(name, 0)) + int(amount)
        _save_profiles(data)


# The uuids of the notices the account read, as a set.
def get_notices_read(account_id: str) -> set:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        return set((data.get(account_id) or {}).get("notices_read") or [])


# Records that the notice `uuid` was read; nothing is written when it was already.
def mark_notice_read(account_id: str, uuid: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        read = set(acct.get("notices_read") or [])
        if int(uuid) not in read:
            read.add(int(uuid))
            acct["notices_read"] = sorted(read)
            _save_profiles(data)


# The daily sign-in state: the month it counts, the number of sign-ins in that month and the last sign-in day.
def get_sign_in_state(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        st = (data.get(account_id) or {}).get("sign_in") or {}
        return {"month_key": st.get("month_key"), "count": int(st.get("count", 0)),
                "last_day_index": st.get("last_day_index")}


# Counts a sign-in on the day `day_index` and returns the number of sign-ins in the month `month_key`.
# The count starts again at 1 in a new month, and a second sign-in on the same day returns None and counts nothing.
def record_sign_in(account_id: str, month_key, day_index):
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        st = acct.setdefault("sign_in", {})
        if st.get("last_day_index") == day_index:
            return None
        count = int(st.get("count", 0)) if st.get("month_key") == month_key else 0
        st["month_key"] = month_key
        st["count"] = count + 1
        st["last_day_index"] = day_index
        _save_profiles(data)
        return st["count"]


# The 7-day sign-in state: the login day reached, the last login day index and the days claimed.
def get_seven_signin_state(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        st = acct.get("seven_signin") or {}
        return {
            "login_day": st.get("login_day", 0),
            "last_login_day_index": st.get("last_login_day_index"),
            "claimed_days": list(st.get("claimed_days") or []),
        }


# Moves the 7-day sign-in forward by one login day, once for each day index, up to `period_days`.
# Returns the login day the account is on.
def advance_seven_signin_login(account_id: str, today_day_index: int, period_days: int) -> int:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        st = acct.setdefault("seven_signin", {})
        login_day = st.get("login_day", 0)
        last_day = st.get("last_login_day_index")
        if last_day != today_day_index:
            login_day = min(period_days, login_day + 1)
            st["login_day"] = login_day
            st["last_login_day_index"] = today_day_index
            _save_profiles(data)
        return login_day


# Records that the reward of the 7-day sign-in day `day` was claimed; nothing is written when it was already.
def mark_seven_signin_claimed(account_id: str, day: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        st = acct.setdefault("seven_signin", {})
        claimed = set(st.get("claimed_days") or [])
        if int(day) not in claimed:
            claimed.add(int(day))
            st["claimed_days"] = sorted(claimed)
            _save_profiles(data)


# The stages of the kitten escape activity `activity_id` that the account passed, as a set.
def get_kitten_stages_passed(account_id: str, activity_id: int) -> set:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        return set((acct.get("kitten_escape_passed") or {}).get(str(activity_id), []))


# Records that the stage `stage_id` of the kitten escape activity was passed; nothing is written when it was already.
def mark_kitten_stage_passed(account_id: str, activity_id: int, stage_id) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        by_activity = acct.setdefault("kitten_escape_passed", {})
        key = str(activity_id)
        passed = set(by_activity.get(key) or [])
        if int(stage_id) not in passed:
            passed.add(int(stage_id))
            by_activity[key] = sorted(passed)
            _save_profiles(data)


# The stages of the kitten escape activity `activity_id` that the account read, as a set.
def get_kitten_stages_read(account_id: str, activity_id: int) -> set:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        return set((acct.get("kitten_escape_read") or {}).get(str(activity_id), []))


# Records that the stage `stage_id` of the kitten escape activity was read; nothing is written when it was already.
def mark_kitten_stage_read(account_id: str, activity_id: int, stage_id) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        by_activity = acct.setdefault("kitten_escape_read", {})
        key = str(activity_id)
        read = set(by_activity.get(key) or [])
        if int(stage_id) not in read:
            read.add(int(stage_id))
            by_activity[key] = sorted(read)
            _save_profiles(data)


# The ids of Enki's Great Escape tasks the account claimed, as a set.
get_enki_tasks_claimed = SavedIds("enki_tasks_claimed").as_set
# Records a claimed Enki's Great Escape task; it saves only when the id is new, so a task is never claimed twice.
mark_enki_task_claimed = SavedIds("enki_tasks_claimed").claim


# The Monkey Typewriter upgrade types 1 to 6, each at level 1.
# They fill in the upgrades an account never bought.
_MONKEY_TYPER_DEFAULT_UPGRADES = {"1": 1, "2": 1, "3": 1, "4": 1, "5": 1, "6": 1}


# The Monkey Typewriter state of the activity `activity_id`.
# It holds the upgrade levels, the question and its state, the banked font and the words typed in all.
# It also holds the baseline and overheat start times.
# An upgrade never bought is at level 1, and a start time that was never saved is now.
def get_monkey_typer_state(account_id: str, activity_id: int) -> dict:
    account_id = str(account_id)
    now = int(_time.time())
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        st = (acct.get("monkey_typer") or {}).get(str(activity_id)) or {}
        return {
            "upgrades": dict(_MONKEY_TYPER_DEFAULT_UPGRADES, **(st.get("upgrades") or {})),
            "question_id": st.get("question_id"),
            "question_state": st.get("question_state"),
            "banked_font": st.get("banked_font", 0),
            "baseline_time": st.get("baseline_time", now),
            "overheat_start_time": st.get("overheat_start_time", now),
            "lifetime_words": st.get("lifetime_words", 0),
        }


# Sets each of `fields` on the Monkey Typewriter state of the activity `activity_id`.
def save_monkey_typer_state(account_id: str, activity_id: int, **fields) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        by_activity = acct.setdefault("monkey_typer", {})
        st = by_activity.setdefault(str(activity_id), {})
        st.update(fields)
        _save_profiles(data)


# The ids of the Monkey Typewriter tasks the account claimed, as a set.
get_monkey_typer_tasks_claimed = SavedIds("monkey_typer_tasks_claimed").as_set
# Records a claimed Monkey Typewriter task; it saves only when the id is new, so a task is never claimed twice.
mark_monkey_typer_task_claimed = SavedIds("monkey_typer_tasks_claimed").claim


# The positions of the gold equipment rewards of the activity `activity_id` that were claimed.
def get_gold_equip_claimed_indexes(account_id: str, activity_id) -> list:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        return list((acct.get("gold_equip_claimed") or {}).get(str(activity_id), []))


# Records that the gold equipment reward at position `index` of the activity was claimed; nothing is written when it was already.
def mark_gold_equip_claimed(account_id: str, activity_id, index: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        by_activity = acct.setdefault("gold_equip_claimed", {})
        key = str(activity_id)
        claimed = set(by_activity.get(key) or [])
        if int(index) not in claimed:
            claimed.add(int(index))
            by_activity[key] = sorted(claimed)
            _save_profiles(data)


# Records a claimed activity journey; it saves only when the id is new, so a journey is never claimed twice.
mark_activity_journey_claimed = SavedIds("journeys_claimed").claim
# The ids of the activity journeys the account claimed, as a new list.
get_journeys_claimed = SavedIds("journeys_claimed").listed
# Records a claimed level award; it saves only when the id is new, so an award is never claimed twice.
mark_level_award_claimed = SavedIds("level_awards_claimed").claim
# The ids of the level awards the account claimed, as a new list.
get_level_awards_claimed = SavedIds("level_awards_claimed").listed


# The ids of the journeys the account claimed, in the order they were claimed.
def get_journey_claimed(account_id: str) -> list:
    with _lock:
        return list(((_load_profiles().get(str(account_id)) or {}).get("journey_claimed")) or [])


# Records that the journey `journey_id` was claimed; an id already recorded is not added again.
def mark_journey_claimed(account_id: str, journey_id: int) -> None:
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(str(account_id), {})
        claimed = acct.setdefault("journey_claimed", [])
        if int(journey_id) not in claimed:
            claimed.append(int(journey_id))
            _save_profiles(data)
