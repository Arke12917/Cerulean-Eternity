# What the monthly sign-in and the 7-day sign-in event give, and the server's notices as the game receives them.

import calendar
import os
import time
from typing import Optional

import gamedata
from core import daily_reset

# How the game is told where a reward came from (its SYSTEM_TYPE list).
# SIGN_IN makes the game wait for the sign-in animation before it shows the reward.
FROM_SIGN_IN = 1
# No source: the game shows the usual reward window at once.
NO_SOURCE = 0
# The game's SYSTEM notice type, which puts a notice in the System tab.
SYSTEM_NOTICE = 2
# The end time of a notice that sets none: 1 January 2100, so it never expires.
NEVER_ENDS = 4102444800
# Where the server's notices are written; read on every use, so editing the file needs no restart.
NOTICES_PATH = os.path.join(gamedata.DATA_DIR, "notices.json")


# The content of data file `file_name`, or `empty` with a warning that says what stops working (`effect`).
def _load(file_name: str, effect: str, empty: dict) -> dict:
    path = os.path.join(gamedata.DATA_DIR, file_name)
    try:
        return gamedata.read_json(path)
    except Exception as error:
        print(f"[gate] WARNING: could not load {path}: {error}; {effect}")
        return empty


# The monthly sign-in rewards from the game's table: month number (as text) -> [sign-in number, item id, count].
SIGN_IN_REWARDS = _load("sign_in.json", "the sign-in screen will be empty", {}).get("months", {})
# The 7-day sign-in event from the game's tables: its activity id, length in days and each day's reward.
SEVEN_DAY_EVENT = _load("seven_signin.json", "Seeking Traces of Time will crash-loop on open (no sign-in data)", {})


# The calendar date the game is on at `now`: the reset hour, not midnight, starts a new day.
def game_date(now: int) -> time.struct_time:
    return time.gmtime(now - daily_reset.RESET_HOUR * daily_reset.HOUR_SECONDS)


# The month the sign-in count belongs to, as "YYYY-MM"; counts start again each month.
def month_key(now: int) -> str:
    date = game_date(now)
    return "%04d-%02d" % (date.tm_year, date.tm_mon)


# The monthly sign-in screen as the game receives it, from the account's saved sign-in `state`.
def sign_in_info(state: dict, now: int) -> dict:
    date = game_date(now)
    return {
        "month": date.tm_mon,
        "total_days": calendar.monthrange(date.tm_year, date.tm_mon)[1],
        "completed_days": state.get("count", 0) if state.get("month_key") == month_key(now) else 0,
        "today_done": state.get("last_day_index") == daily_reset.day_index(now),
        "next_timestamp": daily_reset.next_day_start(now),
    }


# The (item id, count) for the `number`th sign-in of `month`, or None when the table has no such row.
def sign_in_reward(month: int, number: int) -> Optional[tuple[int, int]]:
    rows = SIGN_IN_REWARDS.get(str(month)) or []
    row = next((row for row in rows if row[0] == number), None)
    return (row[1], row[2]) if number and row else None


# The 7-day event's reward row with this claim id, as the game names rewards, or None.
def event_day(claim_id: Optional[int]) -> Optional[dict]:
    return next((day for day in SEVEN_DAY_EVENT.get("days", []) if day["claim_id"] == claim_id), None)


# Whether the event day can be claimed: reached by login days and not claimed yet. `state` is the account's progress.
def is_claimable(day: int, state: dict) -> bool:
    return day <= state["login_day"] and day not in state["claimed_days"]


# Every event day the account can claim now, in the event's order.
def claimable_days(state: dict) -> list[dict]:
    return [day for day in SEVEN_DAY_EVENT.get("days", []) if is_claimable(day["day"], state)]


# The claimed days as the game receives them: bit 0 is day 1.
def claimed_bits(claimed_days: list) -> int:
    bits = 0
    for day in set(claimed_days):
        bits |= 1 << (day - 1)
    return bits


# The server's notices as the game receives them, from the file's `entries`; `read` holds the ids the player has opened.
def notice_list(entries: list, read: set) -> list:
    return [{
        "uuid": int(notice["uuid"]),
        "title": notice.get("title", ""),
        "content": notice.get("content", ""),
        "is_read": int(notice["uuid"]) in read,
        "create_time": int(notice.get("start_time", 0)),
        "start_time": int(notice.get("start_time", 0)),
        "end_time": int(notice.get("end_time", NEVER_ENDS)),
        "type": SYSTEM_NOTICE,
        "jump_image": notice.get("jump_image", ""),    # no picture to jump to
    } for notice in entries]
