# An account's achievements: completion (kept once reached), counts, claims, group milestones and title / card rewards.
# Other features import this module; the data and check names they need are available from it.

from typing import Optional

import clock
import state_store
from core import claim_states, task_states
from features.achievements.checks import (CHECKS, MAX_FRAGMENT_RUNS, TOME_CLEAR, UNTRACKED, Context, Lookups,
                                          progress_of)
from features.achievements.data import (ACH_BY_TASK, ACHS, GROUPS, KILL_BY_KINDS, PROGRESS, UNHIT_PAIRS,
                                        chapter_box_ids)

# The names other modules take from the checks and the data through this module.
__all__ = ["ACHS", "ACH_BY_TASK", "GROUPS", "PROGRESS", "KILL_BY_KINDS", "UNHIT_PAIRS", "CHECKS", "TOME_CLEAR", "UNTRACKED",
           "Context", "Lookups", "progress_of", "chapter_box_ids"]

# The item id ranges of titles and business cards, which are collections rather than bag items.
TITLE_RANGE = (910000, 919999)    # titles
CARD_RANGE = (940000, 949999)     # business cards
# The error numbers of milestone and task claims. Only 0 is in the game's error table.
OK = 0
REFUSED = 1       # unknown, not done or claimed already
NOT_REACHED = 2   # the group has too few achievements for this milestone
# The empty cell of a group's row of four milestones.
NO_MILESTONE = {"id": 0, "state": 0, "finish_time": 0, "progress": {"id": 0, "progress": 0}}


# The saved state: "done" task id -> time reached, claimed tasks, claimed milestones, counts, titles and cards.
def load(account_id: str) -> dict:
    saved = state_store.get_achievements(account_id)
    saved.setdefault("done", {})
    saved.setdefault("claimed", [])
    saved.setdefault("pclaimed", {})
    saved.setdefault("counters", {})
    saved.setdefault("titles", [])
    saved.setdefault("cards", [])
    return saved


# Saves the state.
def save(account_id: str, state: dict) -> None:
    state_store.set_achievements(account_id, state)


# Adds to one of the counts that goals read.
def bump(account_id: str, counter: str, amount: int = 1) -> None:
    state = load(account_id)
    state["counters"][counter] = state["counters"].get(counter, 0) + amount
    save(account_id, state)


# Whether this task id is an achievement.
def is_task(task_id: int) -> bool:
    return task_id in ACH_BY_TASK


# Whether this is a milestone id. Nothing calls it (on the list of unused things).
def is_progress(milestone_id) -> bool:
    return milestone_id in PROGRESS


# Counts battle pass quests completed in the current day and week, each quest once per period.
# `tasks` is the battle pass task progress (loaded if not given). Returns whether anything new was counted.
def note_battle_pass(account_id: str, tasks: Optional[dict] = None) -> bool:
    from features.battle_pass import rules as battle_pass
    if tasks is None:
        tasks = battle_pass.load(account_id)[1]
    state = load(account_id)
    seen = state.setdefault("bp_seen", {})
    point_tasks = set(battle_pass.DATA["daily_points"]) | set(battle_pass.DATA["weekly_points"])    # not quests
    moved = False
    for kind, period in ((battle_pass.DAILY, battle_pass.day_index()), (battle_pass.WEEKLY, battle_pass.week_index())):
        record = seen.get(kind)
        if not record or record.get("period") != period:
            record = seen[kind] = {"period": period, "ids": []}
        for task_id in battle_pass.task_ids():
            if task_id in point_tasks or battle_pass.period_of(task_id) != kind or task_id in record["ids"]:
                continue
            if battle_pass.state_of(tasks, task_id) != task_states.IN_PROGRESS:
                record["ids"].append(task_id)
                state["counters"]["bp_" + kind] = state["counters"].get("bp_" + kind, 0) + 1
                moved = True
    if moved:
        save(account_id, state)
    return moved


# Records the day's first draw. Returns False if the day's first draw was already recorded.
def note_first_draw(account_id: str, day: int) -> bool:
    state = load(account_id)
    if state.get("draw_day") == day:
        return False
    state["draw_day"] = day
    save(account_id, state)
    return True


# The counts a cleared Tome of Fate run adds to, from its statistics.
def tome_clear_keys(stats: dict) -> list:
    keys = []
    for achievement in ACHS.values():
        rule = TOME_CLEAR.get(achievement["type"])
        if not rule:
            continue
        statistic, compare = rule
        wanted = int(achievement["params"][0])
        if compare == "run":
            reached, key = stats[statistic] >= 1, MAX_FRAGMENT_RUNS
        else:
            reached = (wanted in stats[statistic]) if compare == "in" else (stats[statistic] >= wanted)
            key = "tomeclear_%d_%d" % (achievement["type"], wanted)
        if reached and key not in keys:
            keys.append(key)
    return keys


# Marks every newly reached achievement done, keeping the time. Returns their task ids; the caller saves.
# `now` is a parameter for tests.
def detect(state: dict, ctx: Context, now: Optional[int] = None) -> list:
    now = int(clock.time()) if now is None else now
    new = []
    for achievement in ACHS.values():
        key = str(achievement["task"])
        if key in state["done"]:
            continue
        if progress_of(ctx, achievement) >= achievement["value"]:
            state["done"][key] = now
            new.append(achievement["task"])
    return new


# One achievement as the game's task list shows it. A done one shows full progress even if it has dropped since.
def task_entry(state: dict, ctx: Context, achievement: dict) -> dict:
    if str(achievement["task"]) in state["done"]:
        status = task_states.CLAIMED if achievement["task"] in state["claimed"] else task_states.CLAIMABLE
        progress = achievement["value"]
    else:
        status = task_states.IN_PROGRESS
        progress = progress_of(ctx, achievement)
    return {"id": achievement["task"], "state": status, "progress": [{"id": achievement["cond"], "progress": progress}]}


# Every achievement as the task list shows it.
def task_entries(state: dict, ctx: Context) -> list:
    return [task_entry(state, ctx, achievement) for achievement in ACHS.values()]


# How many of a group's achievements are done.
def group_done_count(state: dict, group_id: int) -> int:
    return sum(1 for a in ACHS.values() if a["group"] == group_id and str(a["task"]) in state["done"])


# The groups the player sees: general ones, and a character's once the character is owned.
def unlocked_groups(ctx: Context) -> list:
    return [group_id for group_id, group in sorted(GROUPS.items())
            if not group["unlock_buddy"] or group["unlock_buddy"] in ctx.owned]


# One cell of a group's milestone row, in the game's ACHIEVEMENT_TASK_STATE numbers.
def progress_entry(state: dict, milestone_id: int, done_count: int) -> dict:
    if not milestone_id:
        return dict(NO_MILESTONE, progress=dict(NO_MILESTONE["progress"]))
    milestone = PROGRESS[milestone_id]
    claimed_at = state["pclaimed"].get(str(milestone_id))
    status = claim_states.of(done_count >= milestone["need"], claimed_at is not None)
    return {"id": milestone_id, "state": status, "finish_time": claimed_at if claimed_at is not None else 0,
            "progress": {"id": milestone_id, "progress": min(done_count, milestone["need"])}}


# A group with its milestone row.
def group_entry(state: dict, group_id: int) -> dict:
    done = group_done_count(state, group_id)
    return {"group_id": group_id, "progress_task": [progress_entry(state, m, done) for m in GROUPS[group_id]["progress"]]}


# Claims a reached milestone once. Returns (error number, reward items); the caller saves.
def claim_progress(state: dict, milestone_id: Optional[int]) -> tuple[int, list]:
    if milestone_id not in PROGRESS or str(milestone_id) in state["pclaimed"]:
        return REFUSED, []
    milestone = PROGRESS[milestone_id]
    if group_done_count(state, milestone["group"]) < milestone["need"]:
        return NOT_REACHED, []
    state["pclaimed"][str(milestone_id)] = int(clock.time())
    return OK, [tuple(item) for item in milestone["award"]]


# Claims a done achievement's reward once. Returns (error number, reward items); the caller saves.
def claim_task(state: dict, task_id: int) -> tuple[int, list]:
    achievement = ACH_BY_TASK.get(task_id)
    if achievement is None or str(task_id) not in state["done"] or task_id in state["claimed"]:
        return REFUSED, []
    state["claimed"].append(task_id)
    return OK, [tuple(item) for item in achievement["award"]]


# Whether a reward item is a title.
def is_title(item_id: int) -> bool:
    return TITLE_RANGE[0] <= item_id <= TITLE_RANGE[1]


# Whether a reward item is a business card.
def is_card(item_id: int) -> bool:
    return CARD_RANGE[0] <= item_id <= CARD_RANGE[1]


# The reward items given as items, without titles and cards.
def grantable(items: list) -> list:
    return [(item, count) for item, count in items if not (is_title(item) or is_card(item))]


# Titles and cards that must be earned from achievements; every other one is owned from the start.
ACH_TITLES = {item for milestone in PROGRESS.values() for item, _count in milestone["award"] if is_title(item)}
# The same for business cards.
ACH_CARDS = {item for achievement in ACHS.values() for item, _count in achievement["award"] if is_card(item)}


# Records earned titles and cards. Returns the new (titles, cards).
def grant_cosmetics(state: dict, items: list) -> tuple[list, list]:
    titles = [item for item, _count in items if is_title(item) and item not in state["titles"]]
    cards = [item for item, _count in items if is_card(item) and item not in state["cards"]]
    state["titles"] += titles
    state["cards"] += cards
    return titles, cards


# The titles of `all_titles` the account owns.
def owned_titles(state: dict, all_titles: list) -> list:
    return [title for title in all_titles if title not in ACH_TITLES or title in state["titles"]]


# The business cards of `all_cards` the account owns.
def owned_cards(state: dict, all_cards: list) -> list:
    return [card for card in all_cards if card not in ACH_CARDS or card in state["cards"]]
