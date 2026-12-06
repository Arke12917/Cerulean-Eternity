# What each purchase gives, how monthly cards and the first top-up rewards run, and how often a gift pack may be bought.
# `state` below is the account's saved recharge record; `today` is a game day number (core/daily_reset).

import os
import random
from typing import Callable, Optional

import gamedata
from core import daily_reset

# The game's top-up products, from its own tables.
_DATA = gamedata.read_json(os.path.join(gamedata.DATA_DIR, "recharge_products.json"))
# Top-up products by id: price, the item bought, and the bonus for the first and later purchases.
MONEY = {int(number): product for number, product in _DATA["money"].items()}
# Monthly cards by type: price, length and longest total in days, rewards at purchase and per day.
CARDS = {int(number): card for number, card in _DATA["card"].items()}
# The first top-up offer: the total spent that unlocks it, and its reward for each of its days.
FIRST = _DATA["first"]
# The first top-up reward by day number.
FIRST_DAYS = {int(day): items for day, items in FIRST["days"].items()}

# The kind of a top-up product, which a purchase request names by its store id.
MONEY_PRODUCT = "money"
# The kind of a monthly card.
CARD_PRODUCT = "card"
# "No day yet" for a card's last claimed day, and "not mailed" for its expiry mail; real days are never negative.
NEVER = -1
# "This purchase counts for no time window": gifts without a reset count for the whole account.
LIFETIME_WINDOW = 0
# The reset name of a gift whose limit starts again each day, as written in the gift table.
DAILY_RESET = "daily"
# The same for a weekly limit.
WEEKLY_RESET = "weekly"
# The same for a monthly limit.
MONTHLY_RESET = "monthly"
# The weekly period's number in the exchange shop's period counting, which gifts share.
WEEKLY_PERIOD = 2
# The monthly period's number in the same counting.
MONTHLY_PERIOD = 3
# "On sale" for a gift in the gift list: the server never marks gifts otherwise.
GIFT_ON_SALE = 0


# The gift packs and what they give, cost and require; empty (with a warning) if the file cannot be read.
def _load_gifts() -> dict:
    path = os.path.join(gamedata.DATA_DIR, "gift_shop_awards.json")
    try:
        return gamedata.read_json(path)["gifts"]
    except Exception as error:
        print(f"[gate] WARNING: could not load {path}: {error}; Gift Shop will be inert")
        return {}


# Gift packs by gift id (as text, as in the data file).
GIFTS = _load_gifts()


# (kind, product number) for the store product id `key` that the game sends, or None. Each store has its own ids.
def find_product(key: Optional[str]) -> Optional[tuple[str, int]]:
    for number, product in MONEY.items():
        if key in product["keys"]:
            return MONEY_PRODUCT, number
    for card_type, card in CARDS.items():
        if key in card["keys"]:
            return CARD_PRODUCT, card_type
    return None


# Adds a purchase of `price` to the record, counting the store product `key` if given.
# The first top-up offer starts on the day the total first reaches its threshold.
def add_money(state: dict, price: int, today: int, key: Optional[str] = None) -> None:
    state["money"] = float(state.get("money", 0)) + price
    if key:
        history = state.setdefault("history", {})
        history[key] = history.get(key, 0) + 1
    if state.get("first_day") is None and state["money"] >= FIRST["cumulative_money"]:
        state["first_day"] = today


# Buys top-up product `number`; returns the items: what was bought plus the first-time or the usual bonus.
def buy_money(state: dict, number: int, today: int, key: Optional[str] = None) -> list:
    product = MONEY[number]
    first = not state.setdefault("products", {}).get(str(number))
    items = [tuple(product["item"])]
    bonus_item, bonus = (product["first_item"], product["first"]) if first else (product["extra_item"], product["extra"])
    if bonus > 0:
        items.append((bonus_item, bonus))
    state["products"][str(number)] = state["products"].get(str(number), 0) + 1
    add_money(state, product["price"], today, key)
    return items


# The top-up products as the game lists them, marking which still give the first-purchase bonus.
def money_list(state: dict) -> list:
    return [{"id": number, "bFirst": not state.get("products", {}).get(str(number))} for number in sorted(MONEY)]


# The total spent and how often each product was bought.
def recharge_summary(state: dict) -> dict:
    history = state.get("history", {})
    return {"recharge_money": float(state.get("money", 0)),
            "history_recharge_key": [{"product_key": key, "recharge_count": count} for key, count in sorted(history.items())],
            "ban_recharge_project": []}    # no product is ever barred


# The first top-up offer's screen: the day reached, whether it is unlocked and the days already claimed.
def first_offer_info(state: dict, today: int) -> dict:
    first_day = state.get("first_day")
    claimed = int(state.get("first_got", 0))
    return {"player_login_day": (today - first_day + 1) if first_day is not None else 0,
            "award_state": first_day is not None,
            "get_award_day": list(range(1, claimed + 1)),
            "day_award_state": False}    # the separate daily gift of this screen is not offered


# The first top-up reward days that are due and not claimed; they open one per day from the unlock.
def due_first_days(state: dict, today: int) -> list[int]:
    first_day = state.get("first_day")
    if first_day is None:
        return []
    latest = min(len(FIRST_DAYS), today - first_day + 1)
    return list(range(int(state.get("first_got", 0)) + 1, latest + 1))


# Claims every due first top-up day at once; returns the items, or None when nothing is due.
def claim_first_offer(state: dict, today: int) -> Optional[list]:
    days = due_first_days(state, today)
    if not days:
        return None
    items = [(item_id, count) for day in days for item_id, count in FIRST_DAYS[day]]
    state["first_got"] = days[-1]
    return items


# The days a monthly card still runs, counting today.
def card_days_left(state: dict, card_type: int, today: int) -> int:
    card = state.get("cards", {}).get(str(card_type))
    if not card:
        return 0
    return max(0, int(card["remaining"]) - (today - int(card["day"])))


# Buys a card: adds its days to any left. Returns the purchase reward, or None if the card's longest total would be passed.
def buy_card(state: dict, card_type: int, today: int, key: Optional[str] = None) -> Optional[list]:
    config = CARDS[card_type]
    left = card_days_left(state, card_type, today)
    if left + config["duration"] > config["limit"]:
        return None
    card = state.setdefault("cards", {}).get(str(card_type)) or {"got_day": NEVER}
    card.update(remaining=left + config["duration"], day=today)
    state["cards"][str(card_type)] = card
    add_money(state, config["price"], today, key)
    return [tuple(item) for item in config["buy_award"]]


# Claims a running card's reward for today; returns (fixed items, random items), or None if not running or claimed today.
# `rng` is a parameter so tests can fix the random draw.
def claim_card_day(state: dict, card_type: int, today: int, rng=random) -> Optional[tuple[list, list]]:
    if card_days_left(state, card_type, today) <= 0:
        return None
    card = state["cards"][str(card_type)]
    if int(card.get("got_day", NEVER)) == today:
        return None
    config = CARDS[card_type]
    card["got_day"] = today
    fixed = [tuple(config["daily_award"])] if config.get("daily_award") else []
    drop = []
    choices = config.get("drop") or []
    if choices:
        pick = rng.choices(choices, weights=[choice["weight"] for choice in choices])[0]
        drop.append((pick["item"], rng.randint(pick["min"], pick["max"])))
    return fixed, drop


# One card as the game receives it: whether today's reward is claimed, and the days left.
def card_info(state: dict, card_type: int, today: int) -> dict:
    card = state.get("cards", {}).get(str(card_type))
    return {"type": card_type, "is_got": bool(card) and int(card.get("got_day", NEVER)) == today,
            "duration": card_days_left(state, card_type, today)}


# Every running card.
def running_cards(state: dict, today: int) -> list:
    return [card_info(state, card_type, today) for card_type in sorted(CARDS) if card_days_left(state, card_type, today) > 0]


# (card type, its last day) of cards that ran out without an expiry mail for that period yet.
# The last day is saved once mailed, so buying the card again gets a new mail when it runs out again.
def expired_unmailed_cards(state: dict, today: int) -> list[tuple[int, int]]:
    found = []
    for card_type in sorted(CARDS):
        card = state.get("cards", {}).get(str(card_type))
        if not card or card_days_left(state, card_type, today) > 0:
            continue
        end = int(card["day"]) + int(card["remaining"])
        if int(card.get("expiry_mailed", NEVER)) != end:
            found.append((card_type, end))
    return found


# The number of the gift's time window at `timestamp`: purchases with the same number count against one limit.
# `period_key` counts the weekly and monthly periods the way the exchange shop does.
def gift_window(reset_type: Optional[str], timestamp: int, period_key: Callable[[int, int], int]) -> int:
    if reset_type == DAILY_RESET:
        return daily_reset.day_index(timestamp)
    if reset_type == WEEKLY_RESET:
        return period_key(WEEKLY_PERIOD, timestamp)
    if reset_type == MONTHLY_RESET:
        return period_key(MONTHLY_PERIOD, timestamp)
    return LIFETIME_WINDOW


# How many times the gift was bought in the current window. `bought` is the account's record for this gift.
# Records without a saved window fall back to the last purchase time, which only tells whether it was bought once.
def bought_in_window(bought: dict, gift: dict, now: int, period_key: Callable[[int, int], int]) -> int:
    reset_type = gift.get("reset_type")
    if not reset_type:
        return bought["count"]
    window = gift_window(reset_type, now, period_key)
    if bought.get("window_key") is not None:
        return bought.get("window_count", 0) if bought["window_key"] == window else 0
    return 1 if bought["last_buy_time"] and gift_window(reset_type, bought["last_buy_time"], period_key) == window else 0
