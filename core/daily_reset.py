# When the game's day and week start, which decides every daily and weekly limit.

from typing import Optional

# The hour (UTC) the game's day starts: this project's own choice, which the game is told at login.
RESET_HOUR = 5
# Seconds in a day, to turn timestamps into day numbers.
DAY_SECONDS = 86400
# Seconds in an hour, to apply the reset hour.
HOUR_SECONDS = 3600
# Days from a week start (Monday) to 1 January 1970, a Thursday, where timestamps start counting.
DAYS_FROM_MONDAY_TO_1970 = 3
# Days in a week, to find week starts.
DAYS_PER_WEEK = 7


# The number of the game day containing `timestamp`: two moments share a number exactly when no reset lies between them.
# `reset_hour` is a parameter so tests can use another hour.
def day_index(timestamp: int, reset_hour: Optional[int] = None) -> int:
    reset_hour = RESET_HOUR if reset_hour is None else reset_hour
    return (timestamp - reset_hour * HOUR_SECONDS) // DAY_SECONDS


# When the day after the one containing `timestamp` starts.
def next_day_start(timestamp: int, reset_hour: Optional[int] = None) -> int:
    reset_hour = RESET_HOUR if reset_hour is None else reset_hour
    return (day_index(timestamp, reset_hour) + 1) * DAY_SECONDS + reset_hour * HOUR_SECONDS


# When the week after the one containing `timestamp` starts: weeks start on Monday at the reset hour.
def next_week_start(timestamp: int, reset_hour: Optional[int] = None) -> int:
    reset_hour = RESET_HOUR if reset_hour is None else reset_hour
    week = (day_index(timestamp, reset_hour) + DAYS_FROM_MONDAY_TO_1970) // DAYS_PER_WEEK
    monday = (week + 1) * DAYS_PER_WEEK - DAYS_FROM_MONDAY_TO_1970
    return monday * DAY_SECONDS + reset_hour * HOUR_SECONDS
