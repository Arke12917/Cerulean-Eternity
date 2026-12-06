# The exchange and exchange shop tables, their limits and resets, and paying and receiving.

import os
from typing import Optional

import clock
import gamedata
import state_store
from core import daily_reset, item_ids
from features.battle_pass import rules as battle_pass


# One table, or empty with a warning that says what stays empty.
def _load(name: str, key: str, effect: str) -> dict:
    path = os.path.join(gamedata.DATA_DIR, name)
    try:
        table = gamedata.read_json(path)[key]
        rows = table.items() if isinstance(table, dict) else ((row["id"], row) for row in table)
        return {int(row_id): row for row_id, row in rows}
    except Exception as error:
        print(f"[gate] WARNING: could not load {path}: {error}; {effect}")
        return {}


# Currency exchanges by id: what is paid (with rising prices), what is received and how often a day.
EXCHANGES = _load("item_exchange.json", "exchanges",
                  "item-exchange (Celestial Orchard diamond/rune-shard panels) will be empty")
# The exchange shops, in the order the game lists them.
SHOP_IDS = (1001, 1002, 1003, 1004, 1005, 1006, 1007)
# Shop id -> goods id -> the item sold, its price, quota, reset and any character it needs.
SHOPS = {shop_id: _load(f"exchange_shop_{shop_id}_goods.json", "entries",
                        f"exchange shop {shop_id} catalog will be empty") for shop_id in SHOP_IDS}

# How often a goods quota resets ("reset_type" in the shop tables).
DAILY_RESET_TYPE = 1
WEEKLY_RESET_TYPE = 2     # each week
MONTHLY_RESET_TYPE = 3    # each calendar month
MONTHS_PER_YEAR = 12      # to number months across years
# Stamina (item 4) is unlimited on this server: paying with it costs nothing and receiving it adds nothing.
STAMINA_ITEM = 4
# The shop animation data the old server sends names Mutual Aid Points (item 30) with a count of 0.
ANIMATION_ITEM = 30
ANIMATION_COUNT = 0    # the count sent with it
# The "reset time" the shop list sends: quotas are reset by the server instead.
NO_RESET_TIME = 0


# The number of the period a quota counts in: a day, week or calendar month (by the daily reset), or 0 for never.
def period_key(reset_type: int, now: Optional[int] = None) -> int:
    now = int(clock.time()) if now is None else now
    if reset_type == DAILY_RESET_TYPE:
        return battle_pass.day_index(now)
    if reset_type == WEEKLY_RESET_TYPE:
        return battle_pass.week_index(now)
    if reset_type == MONTHLY_RESET_TYPE:
        date = clock.gmtime(now - daily_reset.RESET_HOUR * daily_reset.HOUR_SECONDS)
        return date.tm_year * MONTHS_PER_YEAR + date.tm_mon
    return 0


# Clears the purchase counts of a shop's goods whose period has changed. Returns the cleared goods ids.
def apply_resets(account_id: str, shop_id: int) -> list:
    goods = SHOPS.get(shop_id) or {}
    periods = {goods_id: period_key(row["reset_type"]) for goods_id, row in goods.items() if row.get("reset_type")}
    if periods and account_id:
        return state_store.apply_exchange_resets(account_id, shop_id, periods)
    return []


# A shop as the game receives it, with how often each of its goods was bought.
def shop_entry(account_id: str, shop_id: int) -> dict:
    goods = [{"id": goods_id, "buy_cnt": state_store.get_exchange_buy_count(account_id, shop_id, goods_id), "new": False}
             for goods_id in SHOPS[shop_id]]
    return {"shop_id": shop_id, "reset_time": NO_RESET_TIME, "goods_list": goods}


# How many uses of an exchange are left today.
def remaining(account_id: str, exchange_id: int) -> int:
    row = EXCHANGES.get(exchange_id)
    if not row or not account_id:
        return 0
    today = daily_reset.day_index(int(clock.time()))
    saved = state_store.get_exchange_state(account_id, exchange_id)
    used = saved["used_today"] if saved["day_index"] == today else 0
    return max(0, int(row["tries_limit"]) - used)


# The total price of `times` uses when `left` are left today: each use of the day costs the next price listed.
def price(row: dict, left: int, times: int) -> int:
    prices, limit = row["num"], int(row["tries_limit"])
    total = 0
    for step in range(times):
        use_number = limit - (left - step) + 1
        total += prices[min(max(use_number, 1), len(prices)) - 1]
    return total


# How much of an item the account can pay with.
def owned_amount(account_id: str, item_id: int) -> float:
    if item_id == STAMINA_ITEM:
        return float("inf")
    if item_id <= item_ids.LAST_CURRENCY_ID:
        return state_store.get_res_amounts(account_id).get(item_id, 0)
    return state_store.get_bag_items(account_id).get(item_id, {}).get("count", 0)


# Takes `count` of an item, a currency or from the bag; stamina costs nothing.
def pay(account_id: str, item_id: int, count: int) -> None:
    if item_id == STAMINA_ITEM:
        return
    if item_id <= item_ids.LAST_CURRENCY_ID:
        state_store.add_res_amount(account_id, item_id, -count)
    else:
        state_store.consume_bag_item(account_id, item_id, count)


# Adds an exchange's result; stamina adds nothing.
def receive(account_id: str, item_id: int, count: int) -> None:
    if item_id == STAMINA_ITEM:
        return
    if item_id <= item_ids.LAST_CURRENCY_ID:
        state_store.add_res_amount(account_id, item_id, count)
    else:
        state_store.add_bag_item(account_id, item_id, count)


# Records today's uses.
def record_use(account_id: str, exchange_id: int, times: int) -> None:
    state_store.record_exchange_use(account_id, exchange_id, daily_reset.day_index(int(clock.time())), times)


# Why buying `count` of a shop's goods is refused, or None. The price is checked separately.
def goods_refusal(account_id: str, shop_id, goods_id, row: dict, count: int) -> Optional[str]:
    quota = row.get("quota") or 0
    bought = state_store.get_exchange_buy_count(account_id, shop_id, goods_id)
    needed = row.get("condition_buddy")
    if quota and bought + count > quota:
        return f"quota {bought}+{count} > {quota}"
    if needed and not state_store.is_buddy_owned(account_id, needed):
        return f"buddy {needed} not owned"
    return None
