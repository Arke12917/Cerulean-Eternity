# The draw banners: what a draw can drop, guaranteed drops and pity, free draws, and what duplicates turn into.
# Words used below, as in the game's tables: a banner is a "pool". Banners of one "group" share their counters.
# A "layer" is a weighted list of cells; a cell is either another layer or one item.
# A "guarantee" forces a cell after a number of draws without it. `state` is the account's saved draw record.

import os
import random
from typing import Optional

import clock
import gamedata
import state_store
from core import daily_reset


# {number: row} of one of the game's tables, which the data file stores as a list (row n is number n + 1) or as a map.
def _by_number(table) -> dict:
    return {index + 1: row for index, row in enumerate(table)} if isinstance(table, list) else {int(key): row for key, row in table.items()}


# The draw tables, copied from the game's own data.
_DATA = gamedata.read_json(os.path.join(gamedata.DATA_DIR, "retrieval.json"))
# Banners.
POOLS = _by_number(_DATA["pools"])
# Layers: number -> [cell, weight, name] entries.
LAYERS = _by_number(_DATA["layers"])
# Item cells: number -> [item id, smallest count, largest count].
BASE = _by_number(_DATA["base"])
# Guarantees of a layer: [counter slot, forced cell, shared counter id, draws without it before it is forced].
GUARANTEE = _by_number(_DATA["guarantee"])
# Banner groups: how many past draws the history keeps, in "Arg", read according to "SaveType".
GROUPS = _by_number(_DATA["groups"])
# The choices of a "choose your target" banner, each with its own layer.
CHOOSE = _by_number(_DATA["choose"])
# One-time "pick a character" rewards for drawing often enough on some banners.
SELECT_REWARD = _by_number(_DATA["select_reward"])
# Timed free-draw events.
FREE_DRAW = _by_number(_DATA["free_draw"])
# Each character's star quality.
BUDDY_QUALITY = _by_number(_DATA["buddy_quality"])

# The banners that are open, all the time: this project's choice, since the real game rotated banners on dates now past.
ACTIVE_POOLS = [2, 3, 2005] + list(range(1000, 1009)) + list(range(3001, 3010))
# The newcomer banner, whose free draw uses its second, better layer.
STARTER_POOLS = (2,)
# The type of the banners where the player chooses a target, as in the banner table.
CHOOSE_POOL_TYPE = 4
# The save type of groups whose history length is the first "Arg" number; others use the second.
FIRST_ARG_SAVE_TYPE = 1

# Item ids that are characters; the game keeps characters in this id range.
BUDDY_ID_MIN, BUDDY_ID_MAX = 1001000, 1001999
# A character's duplicate becomes their "form" item: this number plus the character's position in the id range.
FORM_ITEM_BASE = 20000
# The marks currency that duplicates and high-quality weapons also pay.
MARKS_ITEM = 24
# The seals currency that three-star weapons pay.
SEALS_ITEM = 23
# Marks a duplicate pays, by the character's stars.
MARKS_PER_DUPLICATE = {5: 10, 4: 2}
# Marks it pays when the form item is maxed and cannot be given, by stars.
MARKS_WHEN_MAXED = {5: 15, 4: 3}
# The most form items the game can hold of one kind.
FORM_MAX_COUNT = 99999999
# What drawing a weapon also pays, by its stars: (currency, amount).
WEAPON_SEALS = {5: (MARKS_ITEM, 7), 4: (MARKS_ITEM, 2), 3: (SEALS_ITEM, 10)}
# The stars assumed for a character missing from the quality table: the lowest that is drawn.
DEFAULT_BUDDY_QUALITY = 4
# Stars from which a draw counts as top quality.
TOP_QUALITY = 5

# This project's extra "soft pity", for guarantees of 70 or 50 draws.
# The guaranteed cell's weight starts rising after this many draws without it.
SOFT_PITY_START = {70: 40, 50: 25}
# Draws without it between each further rise of the multiplier by 1.
SOFT_PITY_STEP = 5
# Points where the multiplier jumps higher, by guarantee length; none are set (on the list of unused things).
SOFT_PITY_JUMPS: dict[int, dict[int, int]] = {}
# The most layers followed from one cell, a guard against tables that loop.
MAX_LAYER_DEPTH = 8
# How long ago the game is told draws opened, so newcomer features show as running.
OPENED_DAYS_AGO = 30
# "No draw yet" for each of the two draw sizes (single, ten) when counting used free draws.
NO_FREE_USED = (0, 0)
# "No target chosen" on a choose banner.
NO_CHOICE = 0
# "No daily draw limit", which banners do not have here.
NO_DAY_LIMIT = 0


# The form item a duplicate of this character becomes.
def form_item(buddy_id: int) -> int:
    return FORM_ITEM_BASE + buddy_id - BUDDY_ID_MIN


# (form item, how many, marks) for a duplicate of a character; `form_owned` is how many forms the player holds.
def duplicate_rewards(buddy_id: int, form_owned: int = 0) -> tuple[int, int, int]:
    stars = BUDDY_QUALITY.get(buddy_id, DEFAULT_BUDDY_QUALITY)
    if form_owned >= FORM_MAX_COUNT:
        return form_item(buddy_id), 0, MARKS_WHEN_MAXED.get(stars, MARKS_WHEN_MAXED[DEFAULT_BUDDY_QUALITY])
    return form_item(buddy_id), 1, MARKS_PER_DUPLICATE.get(stars, MARKS_PER_DUPLICATE[DEFAULT_BUDDY_QUALITY])


# Whether a drawn item is a character.
def is_buddy(item_id: int) -> bool:
    return BUDDY_ID_MIN <= item_id <= BUDDY_ID_MAX


# The characters the draws can give: those in the cells of the game's draw tables, and the ones a choice banner offers.
# Characters outside it (such as story characters) cannot be unlocked by drawing, so what they unlock is free to everyone.
DRAWN_CHARACTERS = frozenset([row[0] for row in BASE.values() if is_buddy(row[0])]
                             + [row["BuddyId"] for row in CHOOSE.values()])


# The account's draw record, with the parts every function expects.
def load(account_id: str) -> dict:
    state = state_store.get_retrieval(account_id)
    state.setdefault("groups", {})
    state.setdefault("selected", [])
    return state


# Saves the account's draw record.
def save(account_id: str, state: dict) -> None:
    state_store.set_retrieval(account_id, state)


# The saved record of a banner group, created empty on first use.
def _group(state: dict, group_id: int) -> dict:
    group = state["groups"].setdefault(str(group_id), {})
    group.setdefault("pools", {})       # per banner: draws made, chosen target, free draws used
    group.setdefault("counters", {})    # guarantee counters, shared by the group's banners
    group.setdefault("records", [])     # draw history
    return group


# The saved record of one banner in its group, created empty on first use.
def _pool_state(group: dict, pool_id: int) -> dict:
    pool_state = group["pools"].setdefault(str(pool_id), {"draw_cnt": 0, "choose_id": NO_CHOICE})
    pool_state.setdefault("free", list(NO_FREE_USED))
    return pool_state


# The guarantee ids a banner shows counters for.
def guarantee_ids(pool: dict) -> list[int]:
    return [guarantee for guarantee in pool["Guarantee"] if guarantee]


# One banner as the game receives it.
def _pool_body(group: dict, pool_id: int) -> dict:
    pool_state = _pool_state(group, pool_id)
    return {"id": pool_id, "draw_cnt": pool_state["draw_cnt"], "day_limit_cnt": NO_DAY_LIMIT,
            "choose_id": pool_state.get("choose_id", NO_CHOICE), "free_cnts": list(pool_state["free"])}


# The guarantee counters the game shows: the main counter of each slot (further slots are named "id.slot").
def _main_counters(group: dict) -> list:
    return [{"id": int(key), "cnt": value} for key, value in group["counters"].items() if "." not in key]


# A banner group as the game receives it, with a zero counter for every guarantee that has not counted yet.
def _group_body(state: dict, group_id: int) -> dict:
    group = _group(state, group_id)
    pool_ids = [pool_id for pool_id in ACTIVE_POOLS if POOLS[pool_id]["Group"] == group_id]
    pools = [_pool_body(group, pool_id) for pool_id in pool_ids]
    counters = _main_counters(group)
    for pool_id in pool_ids:
        for guarantee in guarantee_ids(POOLS[pool_id]):
            if not any(entry["id"] == guarantee for entry in counters):
                counters.append({"id": guarantee, "cnt": 0})
    return {"id": group_id, "draw_pool_list": pools, "guarantee_list": counters, "draw_record_list": list(group["records"])}


# Every open banner group, the claimed pick rewards, and when draws opened. `now` is a parameter for tests.
def group_list_body(account_id: str, now: Optional[int] = None) -> dict:
    state = load(account_id)
    now = int(clock.time()) if now is None else now
    group_ids = sorted({POOLS[pool_id]["Group"] for pool_id in ACTIVE_POOLS})
    return {"draw_group": [_group_body(state, group_id) for group_id in group_ids],
            "buddy_select_id_list": list(state["selected"]),
            "system_open_time": now - OPENED_DAYS_AGO * daily_reset.DAY_SECONDS}


# A random cell from a layer's [cell, weight, name] entries, by weight; the last one if all weights are zero.
def _pick(cells: list, rng) -> Optional[int]:
    total = sum(cell[1] for cell in cells)
    if total <= 0:
        return cells[-1][0] if cells else None
    roll = rng.random() * total
    reached = 0
    for cell_id, weight, _name in cells:
        reached += weight
        if roll < reached:
            return cell_id
    return cells[-1][0]


# The saved name of a guarantee counter: the shared id, plus the slot for slots after the first.
def _counter_key(inherit: int, slot: int) -> str:
    return str(inherit) if slot == 1 else f"{inherit}.{slot}"


# How many draws passed without a guarantee's cell.
def _counter(group: dict, inherit: int, slot: int) -> int:
    return group["counters"].get(_counter_key(inherit, slot), 0)


# Sets a guarantee counter.
def _set_counter(group: dict, inherit: int, slot: int, value: int) -> None:
    group["counters"][_counter_key(inherit, slot)] = value


# The cell a guarantee forces on this draw, or None: the first whose limit this draw would reach.
def _forced_cell(group: dict, entries: list) -> Optional[int]:
    return next((cell for slot, cell, inherit, limit in entries if _counter(group, inherit, slot) + 1 >= limit), None)


# Counts the drawn `cell` against the guarantees. A hit also resets the counters of every later guarantee.
def _count_guarantees(group: dict, entries: list, cell: int) -> None:
    for position, (slot, guaranteed, inherit, _limit) in enumerate(entries):
        hit = cell == guaranteed or any(cell == entry[1] for entry in entries[:position])
        _set_counter(group, inherit, slot, 0 if hit else _counter(group, inherit, slot) + 1)


# A cell drawn from a layer with its own guarantees (used for layers inside a banner's top layer).
def _pick_guarded(group: dict, layer_id: int, rng) -> Optional[int]:
    entries = GUARANTEE.get(layer_id, [])
    forced = _forced_cell(group, entries)
    cell = forced if forced is not None else _pick(LAYERS[layer_id], rng)
    _count_guarantees(group, entries, cell)
    return cell


# Follows `cell_id` down the layers to an item and returns (item id, count), or None for a broken table.
# With a `group`, guarantees of inner layers apply and are counted.
def resolve(cell_id: int, rng, group: Optional[dict] = None) -> Optional[tuple[int, int]]:
    for _depth in range(MAX_LAYER_DEPTH):
        if cell_id in LAYERS:
            guarded = group is not None and GUARANTEE.get(cell_id)
            cell_id = _pick_guarded(group, cell_id, rng) if guarded else _pick(LAYERS[cell_id], rng)
            continue
        leaf = BASE.get(cell_id)
        if leaf is None:
            return None
        item_id, low, high = leaf
        return item_id, rng.randint(low, max(low, high))
    return None


# The layer a draw on this banner starts from: the chosen target's on a choose banner, else the banner's own.
def layer_for(pool_id: int, pool_state: dict) -> int:
    pool = POOLS[pool_id]
    if pool["Type"] == CHOOSE_POOL_TYPE and pool_state.get("choose_id"):
        choice = CHOOSE.get(pool_state["choose_id"])
        if choice and choice["DropList"]:
            return choice["DropList"][0]["id"]
    return pool["DropList"][0]["id"]


# How much heavier the guaranteed cell is after `misses` draws without it, for a guarantee of `limit` draws.
def soft_pity_multiplier(misses: int, limit: int) -> int:
    start = SOFT_PITY_START[limit]
    if misses < start:
        return 1
    multiplier = 2 + (misses - start) // SOFT_PITY_STEP
    for point in sorted(SOFT_PITY_JUMPS.get(limit, {})):
        if misses >= point:
            multiplier = max(multiplier, SOFT_PITY_JUMPS[limit][point])
    return multiplier


# The layer's cells with `top_cell`'s weight multiplied; the others shrink so the total stays the same.
def _boosted(cells: list, top_cell: int, multiplier: int) -> list:
    total = sum(cell[1] for cell in cells)
    base = next((cell[1] for cell in cells if cell[0] == top_cell), 0)
    if multiplier <= 1 or not base:
        return cells
    boosted = min(total, base * multiplier)
    rest = (total - base) or 1
    return [[cell[0], boosted if cell[0] == top_cell else cell[1] * (total - boosted) / rest, cell[2]] for cell in cells]


# One draw from a banner's top layer: its guarantee forces the cell, or soft pity raises its weight.
# Returns the item and whether the guarantee forced it (some achievements count only unforced luck).
def roll_once(group: dict, layer_id: int, rng) -> tuple[Optional[tuple[int, int]], bool]:
    entries = GUARANTEE.get(layer_id, [])
    cells = LAYERS[layer_id]
    forced = _forced_cell(group, entries)
    if forced is None and entries and entries[0][3] in SOFT_PITY_START:
        slot, top_cell, inherit, limit = entries[0]
        cells = _boosted(cells, top_cell, soft_pity_multiplier(_counter(group, inherit, slot), limit))
    cell = forced if forced is not None else _pick(cells, rng)
    _count_guarantees(group, entries, cell)
    return resolve(cell, rng, group), forced is not None


# The record of a timed free-draw event, starting its count again each day if the event refreshes daily.
def _event_record(state: dict, event_id: int, now: int) -> dict:
    record = state.setdefault("free", {}).setdefault(str(event_id), {"day": daily_reset.day_index(now), "used": {}})
    if FREE_DRAW[event_id].get("DailyRefresh") and record["day"] != daily_reset.day_index(now):
        record["day"], record["used"] = daily_reset.day_index(now), {}
    return record


# The used free draws of the timed events, as the game receives them. `now` is a parameter for tests.
def free_body(state: dict, now: Optional[int] = None) -> list:
    now = int(clock.time()) if now is None else now
    used = []
    for event_id in FREE_DRAW:
        record = _event_record(state, event_id, now)
        used += [{"id": event_id, "index": int(size), "count": count} for size, count in sorted(record["used"].items()) if count]
    return used


# Where a free draw of this size would come from: ("pool", size) for the banner's own, ("limited", event, size), or None.
def _free_source(state: dict, pool: dict, pool_state: dict, size_index: int, now: int) -> Optional[tuple]:
    if (pool["FreeCount"] or NO_FREE_USED)[size_index - 1] - pool_state["free"][size_index - 1] > 0:
        return ("pool", size_index)
    event_id = pool.get("LimitedTimeFreeId")
    event = FREE_DRAW.get(event_id)
    if event and (event["Start"] or 0) < now < (event["End"] or 0):
        used = _event_record(state, event_id, now)["used"].get(str(size_index), 0)
        if event["FreeCount"][size_index - 1] - used > 0:
            return ("limited", event_id, size_index)
    return None


# Rolls a draw of size `size_index` (1 = single, 2 = ten). Returns (None, result) or (reason it is refused, None).
# The result lists the items, which were forced, and the cost (currency, amount: 0 when free) with its free source.
# Once the cost is paid, finish() records the draw. `rng` and `now` are parameters for tests.
def draw(state: dict, pool_id: int, size_index: int, rng=None, now: Optional[int] = None) -> tuple[Optional[str], Optional[dict]]:
    rng = rng or random
    now = int(clock.time()) if now is None else now
    if pool_id not in ACTIVE_POOLS:
        return "pool not open", None
    pool = POOLS[pool_id]
    if size_index < 1 or size_index > len(pool["DrawCnt"]) or not pool["DrawCnt"][size_index - 1]:
        return "bad cnt_index", None
    pulls = pool["DrawCnt"][size_index - 1]
    group = _group(state, pool["Group"])
    pool_state = _pool_state(group, pool_id)
    free = _free_source(state, pool, pool_state, size_index, now)
    layer = layer_for(pool_id, pool_state)
    if pool_id in STARTER_POOLS and len(pool["DropList"]) > 1 and free and free[0] == "pool":
        layer = pool["DropList"][1]["id"]
    leaves, forced = [], []
    for _pull in range(pulls):
        leaf, was_forced = roll_once(group, layer, rng)
        forced.append(was_forced)
        if leaf is None:
            return "empty drop layer", None
        leaves.append(leaf)
    discount = 1 if size_index == 1 else pool["Discount"]
    cost = (pool["CostId"], 0 if free else int(pool["CostCnt"] * pulls * discount))
    # "pulls" and "group_id" are not read by anyone (on the list of unused things).
    return None, {"pulls": pulls, "leaves": leaves, "group_id": pool["Group"], "cost": cost, "free": free, "forced": forced}


# Records a paid draw: counts it, uses up the free draw, and adds `results` to the history. Returns the update for the game.
def finish(state: dict, pool_id: int, results: list, now: Optional[int] = None, free: Optional[tuple] = None) -> dict:
    now = int(clock.time()) if now is None else now
    pool = POOLS[pool_id]
    group = _group(state, pool["Group"])
    pool_state = _pool_state(group, pool_id)
    pool_state["draw_cnt"] += len(results)
    if free and free[0] == "pool":
        pool_state["free"][free[1] - 1] += 1
    elif free:
        used = _event_record(state, free[1], now)["used"]
        used[str(free[2])] = used.get(str(free[2]), 0) + 1
    group_config = GROUPS[pool["Group"]]
    limit = group_config["Arg"][0] if group_config["SaveType"] == FIRST_ARG_SAVE_TYPE else group_config["Arg"][1]
    records = [{"id": result["id"], "cnt": result["cnt"], "time": now} for result in results]
    group["records"] = (group["records"] + records)[-limit:]
    return {"draw_pool": _pool_body(group, pool_id), "guarantee_list": _main_counters(group), "draw_record_list": records,
            "time": now}


# How many draws the account ever made.
def total_draws(state: dict) -> int:
    return sum(pool.get("draw_cnt", 0) for group in state["groups"].values() for pool in group["pools"].values())


# Chooses the target on a choose banner (NO_CHOICE clears it). Returns why it is refused, or None.
def set_choose(state: dict, pool_id: int, choice_id: int) -> Optional[str]:
    pool = POOLS.get(pool_id)
    if pool is None or pool_id not in ACTIVE_POOLS or pool["Type"] != CHOOSE_POOL_TYPE:
        return "not a choose pool"
    if choice_id != NO_CHOICE and (choice_id not in CHOOSE or CHOOSE[choice_id]["Group"] not in pool["Arg"]):
        return "bad choose id"
    _pool_state(_group(state, pool["Group"]), pool_id)["choose_id"] = choice_id
    return None


# Why the account cannot take this pick reward with this character, or None.
def select_reward_check(state: dict, reward_id: int, buddy_id: int) -> Optional[str]:
    reward = SELECT_REWARD.get(reward_id)
    if reward is None or buddy_id not in reward["BuddyId"]:
        return "bad reward"
    if reward_id in state["selected"]:
        return "already claimed"
    total = 0
    for group in state["groups"].values():
        for pool_id in reward["DrawPool"]:
            total += (group["pools"].get(str(pool_id)) or {}).get("draw_cnt", 0)
    if total < reward["Count"]:
        return "not enough draws"
    return None
