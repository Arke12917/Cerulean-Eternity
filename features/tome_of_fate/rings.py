# Tome of Fate ring progress and destiny levels, the weekly Keys of Karma, blessings and the contribution shop.

from typing import Optional

import clock
import state_store
import test_rig
from features.battle_pass import rules as battle_pass
from features.tome_of_fate import data


# Each ring's progress {ring: {"pass_flooridx": floors cleared, "bit": ...}}. A developer switch can open all rings.
def progress_view(account_id: str) -> dict:
    progress = {ring: dict(row) for ring, row in state_store.get_curse_ring_progress(account_id).items()}
    if test_rig.unlock_all_curse_rings():
        for info in data.STAGES.values():
            row = progress.setdefault(info["config_id"], {"pass_flooridx": 0, "bit": 0})
            row["pass_flooridx"] = max(int(row.get("pass_flooridx", 0)), len(info["floors"]))
    return progress


# One ring's saved progress, with no floors cleared if it has none.
def saved_progress(account_id: str, ring: int) -> dict:
    return state_store.get_curse_ring_progress(account_id).get(ring, {"pass_flooridx": 0, "bit": 0})


# A ring as the game receives it. `levels` is the account's destiny level per destiny group.
def ring_entry(ring: int, progress: dict, levels: dict) -> dict:
    stage = data.STAGE_BY_RING.get(ring)
    group = data.STAGES[stage].get("destiny_type") if stage else None
    return {"id": int(ring), "bit": int(progress.get("bit", 0)), "pass_flooridx": int(progress.get("pass_flooridx", 0)),
            "destiny_level": int(levels.get(group, 0)) if group is not None else 0}


# The drop chosen on each ring that lets the player choose.
def chosen_drops(account_id: str) -> list:
    chosen = state_store.get_curse_drop_selection(account_id)
    return [{"curse_id": ring_id, "drop_index": chosen[ring["drop"]]}
            for ring_id, ring in sorted(data.DESTINY_RINGS.items())
            if ring["drop_type"] == data.CHOOSABLE_DROP and ring["drop"] in chosen]


# The ring list screen.
def ring_list(account_id: str) -> dict:
    blessings = sorted(state_store.get_curse_bless_unlocked(account_id))
    progress = progress_view(account_id)
    levels = state_store.get_curse_destiny_levels(account_id)
    return {"point_week_get": 0, "curse_data": [ring_entry(ring, row, levels) for ring, row in sorted(progress.items())],
            "bless_data": blessings, "is_red": False, "challenge_red": False,
            "curse_drop_datas": chosen_drops(account_id)}


# The most floors cleared in each ring tower.
def best_floors(account_id: str) -> list:
    best: dict = {}
    for ring, row in progress_view(account_id).items():
        stage = data.STAGE_BY_RING.get(ring)
        if stage is None:
            continue
        tower = data.STAGES[stage]["tower_id"]
        best[tower] = max(best.get(tower, 0), row["pass_flooridx"])
    return [{"tower_id": tower, "max_floor": floor} for tower, floor in sorted(best.items())]


# The destiny levels a finished run of `floors` floors adds.
def destiny_gain(floors: int) -> int:
    return sum(data.DESTINY_LEVELS_PER_FLOOR.get(floor, 0) for floor in range(1, floors + 1))


# Picks which drop a ring's chests give. Returns (answer, log text or None).
def select_drop(account_id: str, wanted: dict) -> tuple[int, Optional[str]]:
    ring = data.DESTINY_RINGS.get(int(wanted.get("curse_id") or 0))
    index = int(wanted.get("drop_index") or 0)
    options = (data.DESTINY.get("select") or {}).get(str(ring["drop"])) if ring else None
    if not ring or ring["drop_type"] != data.CHOOSABLE_DROP or not options or str(index) not in options:
        return data.BAD_REQUEST, None
    state_store.set_curse_drop_selection(account_id, ring["drop"], index)
    return 0, (f"CURSE_RING destiny drop for select group {ring['drop']}: option {index} "
               f"(layer {options[str(index)]['drop']})")


# Gives the Keys of Karma due since the last Monday they were given, up to the holding limit.
# The first time gives one week's keys. Returns the log text, or None if this week's keys were given.
def recover_keys(account_id: str) -> Optional[str]:
    week = battle_pass.week_index(int(clock.time()))
    last = state_store.get_curse_key_week(account_id)
    if last == week:
        return None
    due = data.KARMA_KEYS_PER_WEEK if last is None else data.KARMA_KEYS_PER_WEEK * max(0, week - last)
    held = state_store.get_res_amounts(account_id).get(data.KARMA_KEY_ITEM, 0)
    due = max(0, min(due, data.KARMA_KEY_LIMIT - held))
    if due:
        state_store.add_res_amount(account_id, data.KARMA_KEY_ITEM, due)
    state_store.set_curse_key_week(account_id, week)
    return f"Key of Karma weekly recovery: +{due} (week {week}, last {last})"


# How many Keys of Karma the account holds.
def keys_held(account_id: str) -> int:
    return state_store.get_res_amounts(account_id).get(data.KARMA_KEY_ITEM, 0)


# Unlocks a blessing: it needs the blessings before it and costs blessing currency.
# Returns (answer, log text or None).
def buy_blessing(account_id: str, blessing_id) -> tuple[int, Optional[str]]:
    blessing = data.BLESSINGS.get(blessing_id)
    if blessing is None or not account_id:
        return data.BAD_REQUEST, None
    unlocked = state_store.get_curse_bless_unlocked(account_id)
    if blessing_id in unlocked or any(needed not in unlocked for needed in (blessing.get("PreBlessId") or [])):
        return data.BAD_REQUEST, None
    cost = int(blessing.get("CostCnt") or 0)
    if blessing.get("CostItem") != data.BLESSING_ITEM:
        return data.BAD_REQUEST, f"bless {blessing_id} CostItem={blessing.get('CostItem')} -- unsupported cost item, refusing"
    if state_store.get_res_amounts(account_id).get(data.BLESSING_ITEM, 0) < cost:
        return data.NOT_ENOUGH, None
    state_store.add_res_amount(account_id, data.BLESSING_ITEM, -cost)
    state_store.mark_curse_bless_unlocked(account_id, blessing_id)
    return 0, f"curse bless {blessing_id} ({blessing.get('Name')}) unlocked, spent {cost} of item {data.BLESSING_ITEM}"


# Buys `count` of a contribution shop goods, up to its limit.
# A request without a whole-number count is refused as a bad request. Returns (answer, cost, (item, count) bought or None).
def buy_contribution(account_id: str, goods_id, count) -> tuple[int, int, Optional[tuple]]:
    goods = data.CONTRIBUTION_GOODS.get(data.CONTRIBUTION_SHOP, {}).get(goods_id)
    if goods is None or not isinstance(count, int) or isinstance(count, bool) or count <= 0 or not account_id:
        return data.BAD_REQUEST, 0, None
    bought = state_store.get_curse_ring_shop_buy_counts(account_id)
    if bought.get(str(goods_id), 0) + count > int(goods.get("BuyLimit") or 0):
        return data.NOT_ENOUGH, 0, None
    if goods.get("CostItem") != data.CONTRIBUTION_ITEM:
        return data.BAD_REQUEST, 0, None
    cost = int(goods.get("CostNum") or 0) * count
    if state_store.get_res_amounts(account_id).get(data.CONTRIBUTION_ITEM, 0) < cost:
        return data.NOT_ENOUGH, 0, None
    state_store.add_res_amount(account_id, data.CONTRIBUTION_ITEM, -cost)
    state_store.add_curse_ring_shop_buy_count(account_id, goods_id, count)
    return 0, cost, (int(goods["ItemID"]), int(goods["ItemNum"]) * count)
