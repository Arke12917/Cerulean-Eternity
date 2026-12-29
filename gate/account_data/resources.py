# The currencies, bag items and shops of an account: amounts, bag rows, exchange limits, gift shop buys and recharges.

from typing import Optional
from saved_fields import SavedRecord
from account_data.base import _load_profiles, _lock, _save_profiles
from account_data.codex import add_extra_chartlet
from account_data.fashion import add_owned_fashion
from account_data.puzzles import PUZZLE_ID_MAX, PUZZLE_ID_MIN


# The amount a new account starts with of each of the currencies 2, 3, 5 and 30: 777777.
# It is the same large amount for all four, and the account changes it from there.
DEFAULT_RES_AMOUNTS = {2: 777777, 3: 777777, 5: 777777, 30: 777777}


# The amount the account has of each currency, as a table from currency id to amount.
# The four default currencies are always listed, with their starting amount until the account changes it.
# Id 1 is left out, because it is Seer experience, which the seer module keeps.
def get_res_amounts(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        stored = acct.get("res_amounts") or {}
        result = {
            res_id: int(stored.get(str(res_id), default))
            for res_id, default in DEFAULT_RES_AMOUNTS.items()
        }
        for key, val in stored.items():
            res_id = int(key)
            if res_id not in result:
                result[res_id] = int(val)
        result.pop(1, None)
        return result


# Adds `delta`, which may be negative, to the currency `res_id` and returns the new amount.
# The amount never goes below 0, and what is taken away is added up as spent.
# Id 1 is Seer experience, so a gain goes to the seer module and a loss changes nothing; both return its experience.
def add_res_amount(account_id: str, res_id: int, delta: int) -> int:
    if res_id == 1:
        from features.seer_level import seer
        if delta > 0:
            return seer.add_exp(account_id, delta)["exp"]
        return seer.load(account_id)["exp"]
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        stored = acct.setdefault("res_amounts", {})
        key = str(res_id)
        cur = int(stored.get(key, DEFAULT_RES_AMOUNTS.get(res_id, 0)))
        new_val = max(0, cur + int(delta))
        stored[key] = new_val
        if new_val < cur:
            spent = acct.setdefault("res_spent", {})
            spent[key] = int(spent.get(key, 0)) + (cur - new_val)
        _save_profiles(data)
        return new_val


# How much of the currency `res_id` the account has spent in all.
def get_res_spent(account_id: str, res_id: int) -> int:
    with _lock:
        return int((((_load_profiles().get(str(account_id)) or {}).get("res_spent")) or {}).get(str(res_id), 0))


# Changes an old bag row that was only a count into a row with a uuid and a count, and saves it back in the bag.
# The uuid is 13000000 plus a counter that is saved with the account.
# A row that already has the new form is returned as it is.
def _normalize_bag_item_row(acct: dict, key: str, row: dict) -> dict:
    if isinstance(row, dict):
        return row
    next_uuid = acct.get("next_bag_item_uuid", 1)
    acct["next_bag_item_uuid"] = next_uuid + 1
    new_row = {"uuid": 13_000_000 + next_uuid, "count": row}
    acct["bag_items"][key] = new_row
    return new_row


# Gives the account `count` of the item `item_id`.
# An outfit becomes an owned outfit and returns 1, a picture frame picture becomes an owned picture and returns 1.
# An ancient mark waits in the pending list and returns 0.
# Any other item is added to its bag row, which is created when missing, and returns the new count.
# A picture must never be a bag row: the game has no item for it, so the bag list fails on it.
def add_bag_item(account_id: str, item_id: int, count: int = 1) -> int:
    account_id = str(account_id)
    from features.wardrobe import outfits
    from features.wardrobe import data as wardrobe_data
    if outfits.is_outfit(item_id):
        add_owned_fashion(account_id, item_id)
        return 1
    if int(item_id) in wardrobe_data.ALL_PICTURES:
        add_extra_chartlet(account_id, item_id)
        return 1
    if PUZZLE_ID_MIN <= int(item_id) <= PUZZLE_ID_MAX:
        with _lock:
            data = _load_profiles()
            pend = data.setdefault(account_id, {}).setdefault("pending_puzzles", {})
            pend[str(item_id)] = int(pend.get(str(item_id), 0)) + int(count)
            _save_profiles(data)
        return 0
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        items = acct.setdefault("bag_items", {})
        key = str(item_id)
        if key not in items:
            next_uuid = acct.get("next_bag_item_uuid", 1)
            acct["next_bag_item_uuid"] = next_uuid + 1
            items[key] = {"uuid": 13_000_000 + next_uuid, "count": 0}
        row = _normalize_bag_item_row(acct, key, items[key])
        row["count"] += count
        _save_profiles(data)
        return row["count"]


# Gives each item in `item_ids` that has no bag row a row holding `default_count`.
# Items the account already has are left as they are, and nothing is saved when no row was added.
def ensure_bag_items_seeded(account_id: str, item_ids: list, default_count: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        items = acct.setdefault("bag_items", {})
        changed = False
        for item_id in item_ids:
            key = str(item_id)
            if key not in items:
                next_uuid = acct.get("next_bag_item_uuid", 1)
                acct["next_bag_item_uuid"] = next_uuid + 1
                items[key] = {"uuid": 13_000_000 + next_uuid, "count": default_count}
                changed = True
        if changed:
            _save_profiles(data)


# The bag rows of the account, as a table from item id to a copy of its row.
# Ancient marks are left out, since they are mark pieces and not bag items.
# An old row that was only a count is changed to the new form and saved.
def get_bag_items(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        items = acct.get("bag_items") or {}
        changed = False
        result = {}
        for key, row in items.items():
            if PUZZLE_ID_MIN <= int(key) <= PUZZLE_ID_MAX:
                continue
            if not isinstance(row, dict):
                row = _normalize_bag_item_row(acct, key, row)
                changed = True
            result[int(key)] = dict(row)
        if changed:
            _save_profiles(data)
        return result


# The item id of the bag row with the uuid `uuid`, or None when there is none.
def get_bag_item_id_by_uuid(account_id: str, uuid: int) -> Optional[int]:
    if uuid is None:
        return None
    for item_id, row in get_bag_items(account_id).items():
        if row.get("uuid") == uuid:
            return item_id
    return None


# Takes `count` of the item `item_id` out of the bag and returns True.
# Returns False, and takes nothing, when the account has fewer than `count` or `count` is negative.
# A negative count would add items, and counts come from the client.
def consume_bag_item(account_id: str, item_id, count) -> bool:
    account_id = str(account_id)
    if count < 0:
        return False
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        items = acct.get("bag_items") or {}
        key = str(item_id)
        row = items.get(key)
        if not isinstance(row, dict):
            row = _normalize_bag_item_row(acct, key, row) if row is not None else None
        if not row or row.get("count", 0) < count:
            return False
        row["count"] -= count
        _save_profiles(data)
        return True


# How many times the account bought the goods `goods_id` in the exchange shop `shop_id`.
def get_exchange_buy_count(account_id: str, shop_id: int, goods_id: int) -> int:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        shop = (acct.get("exchange_buy_counts") or {}).get(str(shop_id)) or {}
        return shop.get(str(goods_id), 0)


# Adds `buy_cnt` to the buy count of the goods `goods_id` in the shop `shop_id` and returns the new count.
def increment_exchange_buy_count(account_id: str, shop_id: int, goods_id: int, buy_cnt: int = 1) -> int:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        shops = acct.setdefault("exchange_buy_counts", {})
        shop = shops.setdefault(str(shop_id), {})
        key = str(goods_id)
        shop[key] = shop.get(key, 0) + buy_cnt
        _save_profiles(data)
        return shop[key]


# Clears the buy count of each goods whose reset period changed.
# `goods_periods` maps a goods id to its current period, and a goods seen for the first time only records its period.
# Returns the ids of the goods whose counts were cleared.
def apply_exchange_resets(account_id: str, shop_id: int, goods_periods: dict) -> list:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        marks = acct.setdefault("exchange_reset_marks", {}).setdefault(str(shop_id), {})
        counts = acct.setdefault("exchange_buy_counts", {}).setdefault(str(shop_id), {})
        cleared, changed = [], False
        for gid, period in goods_periods.items():
            key = str(gid)
            old = marks.get(key)
            if old != period:
                if old is not None and counts.get(key):
                    counts[key] = 0
                    cleared.append(gid)
                marks[key] = period
                changed = True
        if changed:
            _save_profiles(data)
        return cleared


# How many times the exchange `exchange_id` was used on its latest day, and the index of that day.
def get_exchange_state(account_id: str, exchange_id: int) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        row = (acct.get("exchange_uses") or {}).get(str(exchange_id)) or {}
        return {"used_today": row.get("used_today", 0), "day_index": row.get("day_index")}


# Adds `times` uses of the exchange `exchange_id` on the day `day_index` and returns the total for that day.
# The count starts at 0 again when the day is not the one it was counted for.
def record_exchange_use(account_id: str, exchange_id: int, day_index: int, times: int) -> int:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        uses = acct.setdefault("exchange_uses", {})
        key = str(exchange_id)
        row = uses.get(key) or {"used_today": 0, "day_index": day_index}
        if row.get("day_index") != day_index:
            row = {"used_today": 0, "day_index": day_index}
        row["used_today"] = row.get("used_today", 0) + times
        uses[key] = row
        _save_profiles(data)
        return row["used_today"]


# The buy record of the gift `gift_id`: the number of buys, the time of the last one, and the buy window with its count.
def get_gift_shop_buy_state(account_id: str, gift_id) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        row = (acct.get("gift_shop_buys") or {}).get(str(gift_id)) or {}
        return {"count": row.get("count", 0), "last_buy_time": row.get("last_buy_time", 0),
                "window_key": row.get("window_key"), "window_count": row.get("window_count", 0)}


# Counts one buy of the gift `gift_id` at the time `buy_time` and returns the total number of buys.
# When `window_key` is given the buys in that window are counted too, starting again at 1 for a new window.
def record_gift_shop_buy(account_id: str, gift_id: int, buy_time: int, window_key: Optional[int] = None) -> int:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        buys = acct.setdefault("gift_shop_buys", {})
        key = str(gift_id)
        row = buys.get(key) or {"count": 0, "last_buy_time": 0}
        row["count"] = row.get("count", 0) + 1
        row["last_buy_time"] = buy_time
        if window_key is not None:
            row["window_count"] = row.get("window_count", 0) + 1 if row.get("window_key") == window_key else 1
            row["window_key"] = window_key
        buys[key] = row
        _save_profiles(data)
        return row["count"]


# A separate copy of the account's recharge state; nothing changes until save_recharge_state.
def get_recharge_state(account_id: str) -> dict:
    import copy
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        return copy.deepcopy((data.get(account_id) or {}).get("recharge") or {})


# Stores `value` as the account's whole recharge state.
save_recharge_state = SavedRecord("recharge").replace


# Gives `amount` of the currency `res_id` once a day for the grant named `key`.
# Returns False, and gives nothing, when that grant was already given on `day`.
def grant_res_daily(account_id: str, key, day, res_id, amount: int) -> bool:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        claimed = acct.setdefault("grant_daily", {})
        if claimed.get(key) == day:
            return False
        claimed[key] = day
        stored = acct.setdefault("res_amounts", {})
        stored[str(res_id)] = int(stored.get(str(res_id), DEFAULT_RES_AMOUNTS.get(res_id, 0))) + int(amount)
        _save_profiles(data)
        return True


# Gives `amount` of the currency `res_id` once for the grant named `key`.
# Returns False, and gives nothing, when that grant was given before.
def grant_res_once(account_id: str, key: str, res_id: int, amount: int) -> bool:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        done = acct.setdefault("grant_once", {})
        if done.get(key):
            return False
        done[key] = True
        stored = acct.setdefault("res_amounts", {})
        stored[str(res_id)] = int(stored.get(str(res_id), DEFAULT_RES_AMOUNTS.get(res_id, 0))) + int(amount)
        _save_profiles(data)
        return True
