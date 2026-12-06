# When the new player privilege's daily Clarity can be claimed.

from typing import Optional

from core import daily_reset


# Whether the Clarity is claimable at `now` when it was last claimed at `last_claim` (None for never).
# The game's own button follows this rule (Date.get_left_time, with the privilege's one window of 0 to 86399 seconds).
# That is one claim per game day, so a claim made before the day's reset hour does not count today.
def can_claim(last_claim: Optional[int], now: int) -> bool:
    return last_claim is None or daily_reset.day_index(last_claim) < daily_reset.day_index(now)
