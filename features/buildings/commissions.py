# Field Station commissions: which are offered, when they refresh, sending characters, rerolls and claiming rewards.
# Each type keeps a "current" list (offered and under way) and a "history" of claimed ones, in numbered slots.

import random
from typing import Callable, NamedTuple, Optional, Sequence

import clock
from features.experience_tasks import experience
import state_store
from core import awards, daily_reset
from features.buildings import data

# The four commission types, in the game's building table:
NORMAL = 1    # several a day, topped up each day
WEEKLY = 2    # a new set each week
BIRD = 3      # one a day from the Experience task chain ("birds")
CHEST = 4     # one a day that opens a chapter treasure chest
WEEKLY_TYPES = (WEEKLY,)      # types that get a new set every week
DAILY_TYPES = (BIRD, CHEST)    # types that get a new set every day
# Slots per type, as the game's screen has them.
SLOTS = {NORMAL: 5, WEEKLY: 3, BIRD: 1, CHEST: 1}
# New normal commissions each day, up to the Field Station level's total.
NORMAL_NEW_PER_DAY = 3
# A commission's state, in the game's ADVENTURE_TASK_STATE numbers (claimed ones are COMPLETE, 2).
OFFERED = 0      # not sent yet
UNDER_WAY = 1    # characters are away on it
# Hours a commission takes if its quality does not say.
DEFAULT_HOURS = 6
SECONDS_PER_HOUR = 3600    # to turn those hours into seconds
# Seconds a dropped clue stays usable if its table row does not say (one week).
DEFAULT_CLUE_SECONDS = 7 * daily_reset.DAY_SECONDS
# Each sent character a clue favours adds this chance (in ten thousandths) of dropping it.
FAVOURED_CHARACTER_BONUS = 2000
CHANCE_SCALE = 10000.0    # the clue odds are in ten thousandths
# The team limit type "needs this character".
NEEDS_CHARACTER = 1
# Claimed commissions sent to the game, newest last.
HISTORY_SHOWN = 20


# What a claim does along the way; each is called at that moment because the sends it makes read the data so far.
class ClaimEvents(NamedTuple):
    chest_opened: Callable    # (chest id): a chapter chest was opened
    clue_found: Callable      # (clue id, uuid, expiry): a new clue dropped
    task_unlocked: Callable   # (experience task id, commission id): a bird commission opened an Experience task


# The Field Station level, 0 if not built.
def station_level(account_id: str) -> int:
    return state_store.get_building_levels(account_id).get(data.FIELD_STATION, 0) if account_id else 0


# How many of each quality are offered at a Field Station level (one list entry per quality, from quality 1).
def _quality_counts(commission_type: int, level: int) -> Optional[list]:
    table = data.COMMISSION_TYPES.get(commission_type) or {}
    rows = table.get("task_count_by_level") or []
    if not rows:
        return None
    return rows[min(max(level, 1), len(table.get("levels") or [1]), len(rows)) - 1]


# A new offered commission in a slot.
def _offer(index: int, commission_id: int, quality: int) -> dict:
    return {"index": index, "id": commission_id, "quality": quality, "buddy_ids": [], "accept_time": 0,
            "state": OFFERED, "flush_count": 0}


# A whole new set for a type at a level. Which commissions come up follows the time, not chance.
def new_set(account_id: str, commission_type: int, level: int) -> list:
    table = data.COMMISSION_TYPES.get(commission_type)
    if not table or level <= 0 or not table.get("task_count_by_level"):
        return []
    counts = _quality_counts(commission_type, level)
    offers: list = []
    seed = int(clock.time())
    is_bird = table.get("type") == BIRD
    for quality, count in enumerate(counts, start=1):
        if count <= 0:
            continue
        pool = data.COMMISSIONS_BY_QUALITY.get(quality) or []
        if not pool:
            continue
        for position in range(count):
            if is_bird:    # the next bird of the Experience chain that the story has reached
                commission_id = experience.next_bird_task(experience.load(account_id),
                                                          set(state_store.get_finished_node_ids(account_id)))
                if commission_id is None:
                    continue
            else:
                commission_id = pool[(seed + commission_type * 7 + quality * 3 + position) % len(pool)]
            offers.append(_offer(len(offers) + 1, commission_id, quality))
    return offers


# When the current day or week started for a type.
def _period_start(commission_type: int, now: int) -> int:
    if commission_type in WEEKLY_TYPES:
        return daily_reset.next_week_start(now) - daily_reset.DAYS_PER_WEEK * daily_reset.DAY_SECONDS
    return daily_reset.next_day_start(now) - daily_reset.DAY_SECONDS


# Tidies a type's lists: every current commission in its own slot, and history only from this day or week.
# Dropping older history also keeps the lifetime commission count too low (on the list of bugs to fix).
def _tidy(account_id: str, commission_type: int, saved: dict, now: int) -> dict:
    slots = SLOTS.get(commission_type)
    if not slots or not account_id:
        return saved
    period_start = _period_start(commission_type, now)
    current = [dict(task) for task in saved["current"]]
    history = [dict(task) for task in saved["history"] if int(task.get("claimed_at", 0)) >= period_start]
    taken, packed = set(), []
    for task in sorted(current, key=lambda t: int(t["index"])):
        index = int(task["index"])
        if not 1 <= index <= slots or index in taken:
            index = next((i for i in range(1, slots + 1) if i not in taken), None)
            if index is None:
                continue
            task["index"] = index
        taken.add(index)
        packed.append(task)
    history = [task for task in history if 1 <= int(task["index"]) <= slots and int(task["index"]) not in taken]
    if packed != saved["current"] or history != saved["history"]:
        state_store.set_adventure_slate(account_id, commission_type, packed, saved["next_refresh_time"])
        state_store.set_adventure_history(account_id, commission_type, history)
        saved = state_store.get_adventure_state(account_id, commission_type)
    return saved


# Qualities still missing from the current list, highest first.
def _missing_qualities(counts: list, current: list) -> list:
    have: dict = {}
    for task in current:
        have[task["quality"]] = have.get(task["quality"], 0) + 1
    return [quality for quality in range(len(counts), 0, -1)
            for _ in range(max(0, counts[quality - 1] - have.get(quality, 0)))]


# The normal commissions after the daily top-up, or None if it is not due yet.
def _daily_top_up(account_id: str, saved: dict, level: int, now: int) -> Optional[list]:
    counts = _quality_counts(NORMAL, level)
    if counts is None:
        return None
    total = sum(counts)
    current = list(saved["current"])
    due = saved["next_refresh_time"]
    if not due:    # the first set
        return current if current else new_set(account_id, NORMAL, level)
    if now < due:
        return None
    days = (now - due) // daily_reset.DAY_SECONDS + 1
    wanted = min(NORMAL_NEW_PER_DAY * days, max(0, total - len(current)))
    every_quality = [quality for quality, count in enumerate(counts, 1) for _ in range(count)]
    missing = _missing_qualities(counts, current)
    taken = {int(task["index"]) for task in current + list(saved["history"])}
    used = {task["id"] for task in current}
    seed = int(now)
    for position in range(wanted):
        for attempt in range(len(every_quality) or 1):    # try the missing quality first, then others
            if position < len(missing) and attempt == 0:
                quality = missing[position]
            else:
                quality = every_quality[(seed + position + attempt) % len(every_quality)]
            pool = [c for c in (data.COMMISSIONS_BY_QUALITY.get(quality) or []) if c not in used]
            if pool:
                commission_id = pool[(seed // 7 + position * 3) % len(pool)]
                slot = next((n for n in range(1, SLOTS[NORMAL] + 1) if n not in taken), None)
                if slot is None:
                    return current
                used.add(commission_id)
                taken.add(slot)
                current.append(_offer(slot, commission_id, quality))
                break
    return current


# A normal commission claimed after the day it was offered gives its slot a new one right away.
def _refill_slot(account_id: str, index, log: Callable[[str], None]) -> None:
    saved = state_store.get_adventure_state(account_id, NORMAL)
    state_store.set_adventure_history(account_id, NORMAL, [t for t in saved["history"] if int(t["index"]) != int(index)])
    level = station_level(account_id)
    counts = _quality_counts(NORMAL, level)
    if counts is None or level <= 0:
        return
    current = list(saved["current"])
    if len(current) >= sum(counts):
        return
    qualities = _missing_qualities(counts, current) or [q for q, count in enumerate(counts, 1) for _ in range(count)]
    used = {task["id"] for task in current}
    for quality in qualities:
        pool = [c for c in (data.COMMISSIONS_BY_QUALITY.get(quality) or []) if c not in used]
        if pool:
            commission_id = pool[int(clock.time() // 7) % len(pool)]
            current.append(_offer(int(index), commission_id, quality))
            state_store.set_adventure_slate(account_id, NORMAL, current, saved["next_refresh_time"])
            log(f"[gate] NORMAL dispatch {index} claimed after its day: slot refilled with task {commission_id} "
                f"(quality {quality})")
            return


# When a type's next refresh is due after one made at `now`.
def _next_refresh(commission_type: int, now: int) -> int:
    if commission_type in WEEKLY_TYPES:
        return daily_reset.next_week_start(now)
    if commission_type in DAILY_TYPES:
        return daily_reset.next_day_start(now)
    return 0


# A type's lists, refreshed and tidied as due. Every read of the commissions goes through here.
# A missing account or a type the game does not have gets empty lists and nothing is saved.
# A request without a type used to leave a junk entry named "None" in the saved account.
def lists(account_id: str, commission_type: int) -> dict:
    if not account_id or commission_type not in data.COMMISSION_TYPES:
        return {"current": [], "history": [], "next_refresh_time": 0}
    saved = state_store.get_adventure_state(account_id, commission_type)
    level = station_level(account_id)
    now = int(clock.time())
    weekly = commission_type in WEEKLY_TYPES
    period = daily_reset.DAYS_PER_WEEK * daily_reset.DAY_SECONDS if weekly else daily_reset.DAY_SECONDS
    latest = daily_reset.next_week_start(now) if weekly else daily_reset.next_day_start(now)
    if saved["next_refresh_time"] > latest:    # a time saved by a clock that ran ahead
        saved = dict(saved, next_refresh_time=latest - period)
    if commission_type in SLOTS:
        saved = _tidy(account_id, commission_type, saved, now)
    needs_new_set = not saved["current"] and level > 0
    if commission_type in WEEKLY_TYPES + DAILY_TYPES:
        needs_new_set = level > 0 and saved["next_refresh_time"] == 0
    if commission_type == NORMAL:
        needs_new_set = False
        if level > 0:
            topped_up = _daily_top_up(account_id, saved, level, now)
            if topped_up is not None:
                state_store.set_adventure_slate(account_id, NORMAL, topped_up, daily_reset.next_day_start(now))
                saved = state_store.get_adventure_state(account_id, NORMAL)
    kept = []
    due = now >= saved["next_refresh_time"]
    if (weekly and saved["next_refresh_time"] and due) or (commission_type in DAILY_TYPES and level > 0 and due):
        needs_new_set = True
        kept = [task for task in saved["current"] if task.get("accept_time")]    # ones under way stay
    if needs_new_set:
        offers = new_set(account_id, commission_type, level)
        if kept:
            top = max(int(task["index"]) for task in kept)
            fresh = offers[:max(0, len(offers) - len(kept))]
            for number, task in enumerate(fresh, start=1):
                task["index"] = top + number
            offers = kept + fresh
        state_store.set_adventure_slate(account_id, commission_type, offers, _next_refresh(commission_type, now))
        saved = state_store.get_adventure_state(account_id, commission_type)
    return _tidy(account_id, commission_type, saved, now)


# The offered or running commission in a slot, or None.
def find(account_id: str, commission_type: int, index: int) -> Optional[dict]:
    return next((task for task in lists(account_id, commission_type)["current"] if task["index"] == index), None)


# Why the team does not meet the commission's limits, or None.
def _team_refusal(commission: dict, characters: list) -> Optional[str]:
    for limit_id in commission.get("team_limit_id") or []:
        limit = data.TEAM_LIMITS.get(limit_id)
        if limit and limit["type"] == NEEDS_CHARACTER:
            required = limit["arg"][0] if limit.get("arg") else None
            if required and required not in characters:
                return f"team limit {limit_id} requires buddy {required}"
    return None


# Sends characters on an offered commission, using up the named clues, which can raise its reward.
# `clues_used(uuids)` is called once they are removed. Returns why it was refused, or None.
def accept(account_id: str, commission_type, index, characters: list, clue_uuids: list, target_clue_id: int,
           clues_used: Callable) -> Optional[str]:
    task = find(account_id, commission_type, index)
    if not task:
        return f"no offered task at type={commission_type} index={index}"
    if task["state"] != OFFERED:
        return f"task type={commission_type} index={index} already accepted/claimed"
    commission = data.COMMISSIONS.get(task["id"])
    if not commission:
        return f"unknown task id {task['id']}"
    refusal = _team_refusal(commission, characters)
    if refusal:
        return refusal
    clue_kinds = []
    if clue_uuids:
        owned = {int(clue["uuid"]): int(clue["id"]) for clue in state_store.get_building_clues(account_id)}
        clue_kinds = [owned[int(uuid)] for uuid in clue_uuids if int(uuid) in owned]
        state_store.remove_building_clues(account_id, clue_uuids)
        clues_used(clue_uuids)
    state_store.update_adventure_task(
        account_id, commission_type, index, buddy_ids=list(characters), accept_time=int(clock.time()), state=UNDER_WAY,
        using_clue_ids=[int(uuid) for uuid in clue_uuids or []], clue_types=clue_kinds,
        target_clue_id=int(target_clue_id) if target_clue_id else 0)
    return None


# Swaps an offered commission for another of its quality, picked by the time. `rerolls` counts the swaps made.
def reroll(account_id: str, commission_type: int, index: int, task: dict, rerolls: int) -> Optional[int]:
    pool = data.COMMISSIONS_BY_QUALITY.get(task["quality"]) or []
    if not pool:
        return None
    new_id = pool[(task["id"] + int(clock.time())) % len(pool)]
    if new_id == task["id"] and len(pool) > 1:
        new_id = pool[(pool.index(new_id) + 1) % len(pool)]
    state_store.update_adventure_task(account_id, commission_type, index, id=new_id, flush_count=rerolls + 1)
    return new_id


# The clue odds of a quality at a Field Station level: the highest listed level at or below it with odds.
def _base_clue_chance(quality: int, level: int) -> int:
    odds = (data.QUALITIES.get(quality) or {}).get("ratio") or []
    for listed in range(level, 0, -1):
        if listed - 1 < len(odds) and odds[listed - 1] > 0:
            return odds[listed - 1]
    return 0


# A commission sent after a target clue may drop it, more often with the characters the clue favours.
def _roll_target_clue(account_id: str, task: dict, found: Callable) -> None:
    clue_id = task.get("target_clue_id") or 0
    clue = data.CLUES.get(clue_id)
    if not clue:
        return
    chance = _base_clue_chance(task["quality"], station_level(account_id))
    favoured = clue.get("add_weight_buddy") or []
    chance += FAVOURED_CHARACTER_BONUS * sum(1 for character in task.get("buddy_ids", []) if character in favoured)
    if chance > 0 and random.random() < chance / CHANCE_SCALE:
        expires = int(clock.time()) + int(clue.get("valid_time") or DEFAULT_CLUE_SECONDS)
        uuid = state_store.add_building_clue(account_id, clue_id, expires)
        found(clue_id, uuid, expires)


# The chapter chests the account's finished stages hold, by id.
def reachable_chests(account_id: str) -> list:
    if not account_id:
        return []
    finished = set(state_store.get_finished_node_ids(account_id))
    groups = {group for stage, group in data.STAGE_CHEST_GROUPS.items() if stage in finished}
    return sorted(chest for chest, group in data.CHEST_GROUPS.items() if group in groups and chest in data.CHEST_AWARDS)


# A chest commission's own reward: the next unopened chapter chest, or its listed items if none is left.
def _chest_reward(account_id: str, commission: dict, events: ClaimEvents, log: Callable[[str], None]) -> list:
    opened = set(state_store.get_opened_box_ids(account_id))
    chest = next((c for c in reachable_chests(account_id) if c not in opened), None)
    if chest is not None:
        items = list(data.CHEST_AWARDS[chest])
        state_store.mark_box_opened(account_id, chest)
        events.chest_opened(chest)
        log(f"[gate] adventure BOX claim: opened real chest box_id={chest}")
        return items
    if commission.get("award_items"):
        log("[gate] adventure BOX claim: no eligible real chest left (all opened, or no finished node owns one), "
            "falling back to generic task award")
        return [tuple(commission["award_items"])]
    return []


# Claims a finished commission: its reward, a possible clue drop and the rewards of the clues used on it.
# Returns (why refused or None, [(item, count)] with each item once, the claimed commission or None).
def claim(account_id: str, commission_type: int, index: int, events: ClaimEvents, log: Callable[[str], None]) -> tuple:
    task = find(account_id, commission_type, index)
    if not task:
        return f"no task at type={commission_type} index={index}", [], None
    if task["state"] != UNDER_WAY:
        return f"task type={commission_type} index={index} not in progress", [], None
    quality = data.QUALITIES.get(task["quality"]) or {}
    duration = int(quality.get("time_hours", DEFAULT_HOURS)) * SECONDS_PER_HOUR
    elapsed = int(clock.time()) - int(task.get("accept_time", 0))
    if elapsed < duration:
        return (f"task type={commission_type} index={index} not finished ({elapsed}s/{duration}s elapsed)", [],
                None)
    commission = data.COMMISSIONS.get(task["id"]) or {}
    items = []
    if commission_type == CHEST and data.CHEST_AWARDS:
        items.extend(_chest_reward(account_id, commission, events, log))
    elif commission.get("award_items"):
        items.append(tuple(commission["award_items"]))
    _roll_target_clue(account_id, task, events.clue_found)
    for clue_id in task.get("clue_types") or []:
        clue = data.CLUES.get(clue_id)
        if clue and clue.get("award_items"):
            items.append(tuple(clue["award_items"]))
    claimed = state_store.complete_adventure_task(account_id, commission_type, index)
    state_store.set_history_claimed_at(account_id, commission_type, index, int(clock.time()))
    started_today = int(task.get("accept_time", 0)) >= daily_reset.next_day_start(int(clock.time())) - daily_reset.DAY_SECONDS
    if commission_type == NORMAL and not started_today:
        _refill_slot(account_id, index, log)
    if task["id"] in experience.BIRDS:
        chain = experience.load(account_id)
        unlocked = experience.unlock_group(chain, experience.BIRDS[task["id"]]["group"])
        if unlocked is not None:
            experience.save(account_id, chain)
            events.task_unlocked(unlocked, task["id"])
    totals: dict = {}
    for item_id, count in items:
        totals[item_id] = totals.get(item_id, 0) + count
    return None, list(totals.items()), claimed


# How many commissions of a type the account has ever finished, which achievements and building tasks call the lifetime count.
# It is the saved running total, not the history: the history is cleared each day or week.
def finished_count(account_id: str, wanted_type: int) -> int:
    if not account_id:
        return 0
    return sum(state_store.get_adventure_state(account_id, commission_type)["finished_total"]
               for commission_type, row in data.COMMISSION_TYPES.items() if row.get("type") == wanted_type)


# A commission as the game receives it; claimed ones list no characters.
def entry(task: dict, commission_type: int, claimed: bool = False) -> dict:
    characters = [] if claimed else [{"buddy_id": c, "is_help_fight": False} for c in task.get("buddy_ids", [])]
    row = {"index": task["index"], "id": task["id"], "buddy_list": characters, "explore_time": task.get("accept_time", 0),
           "using_clue_ids": [int(u) for u in task.get("using_clue_ids") or []], "state": task.get("state", 0),
           "flush_count": task.get("flush_count", 0), "type": commission_type, "drop_clue_id": 0, "history_buddy": [],
           "history_clue": 0, "award_list": []}
    target = task.get("target_clue_id") or 0
    if target:
        row["target_clue_id"] = target
    return row


# One commission just claimed, as the claim-all answer lists it: with its characters and without its clues.
# `items` are the (item, count) rewards it paid and `dropped_clue` the clue it dropped, or 0.
# The game's reward summary lists exactly these, so without them it showed nothing (the rewards were paid all the same).
def claimed_entry(task: dict, commission_type: int, items: Sequence[tuple] = (), dropped_clue: int = 0) -> dict:
    row = entry(task, commission_type)
    row.update(using_clue_ids=[], state=2, drop_clue_id=dropped_clue, award_list=[awards.entry(item, count) for item, count in items])
    return row


# A type's whole data as the game receives it.
def type_entry(account_id: str, commission_type: int) -> dict:
    saved = lists(account_id, commission_type)
    return {"type": commission_type,
            "current_task_list": [entry(task, commission_type) for task in saved["current"]],
            "history_task_list": [entry(task, commission_type, True) for task in saved["history"][-HISTORY_SHOWN:]],
            "next_refresh_time": saved["next_refresh_time"]}
