# Daily things on the game server: claims sign-in rewards and sends the sign-in screens and notices.

from typing import Callable, Optional

import clock
import gamedata
import state_store
from core import daily_reset, item_ids
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from features.daily import rules

# "No bag entry" in a reward message: the game only needs the item and count to show it.
NO_BAG_ID = 0


# One player's daily rewards and notices.
class Daily:
    # `player` is the connection. The two functions resend the bag and the currencies after a reward.
    # They are passed in because the bag and currencies belong to the inventory.
    def __init__(self, player: Connection, push_bag: Callable[[], None], push_resources: Callable[[], None]) -> None:
        self._player = player                    # the connection these belong to
        self._push_bag = push_bag                # shows the new bag contents
        self._push_resources = push_resources    # shows the new currency amounts

    # Tells `router` which messages are these, so that the list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_notice_read", self._on_notice_read)
        router.add("c2gs_sign_in_history", self._on_sign_in_screen)
        router.add("c2gs_sign_in", self._on_sign_in)
        router.add("c2gs_activity_seven_sign_in_gain_reward", self._on_claim_event_day)
        router.add("c2gs_activity_seven_sign_in_batch_gain", self._on_claim_event_days)

    # Sent at login

    # Sends the server's notices. An error is only logged.
    def push_notices(self) -> None:
        try:
            notices = self._notices()
            self._player.push("gs2c_notice_list", {"notices": notices})
            self._player.log(f"[gate] pushed gs2c_notice_list ({len(notices)} server notices)")
        except Exception as error:
            self._player.log(f"[gate] push notice_list failed: {error}")

    # Sends the monthly sign-in screen. An error is only logged.
    def push_sign_in(self) -> None:
        try:
            info = self._sign_in_info()
            self._player.push("gs2c_sign_in_history", info)
            self._player.log(f"[gate] pushed gs2c_sign_in_history {info}")
        except Exception as error:
            self._player.log(f"[gate] push sign_in_history failed: {error}")

    # Counts today as a login day of the 7-day event (once per day) and sends the event. An error is only logged.
    def push_seven_day_event(self) -> None:
        if not rules.SEVEN_DAY_EVENT or not self._player.account_id:
            return
        try:
            event = rules.SEVEN_DAY_EVENT
            today = daily_reset.day_index(int(clock.time()))
            login_day = state_store.advance_seven_signin_login(self._player.account_id, today, event["period_days"])
            claimed = state_store.get_seven_signin_state(self._player.account_id)["claimed_days"]
            bits = rules.claimed_bits(claimed)
            self._player.push("gs2c_activity_seven_sign_in",
                              {"activity_sign_in": event["activity_id"], "reward_bit": bits, "login_day": login_day})
            self._player.log(f"[gate] pushed gs2c_activity_seven_sign_in login_day={login_day} reward_bit={bits:07b}")
        except Exception as error:
            self._player.log(f"[gate] push seven_sign_in failed: {error}")

    # Client messages

    # Saves that a notice was opened. The game only gets an answer if saving worked.
    def _on_notice_read(self, request: Request) -> None:
        try:
            if self._player.account_id and request.body.get("uuid") is not None:
                state_store.mark_notice_read(self._player.account_id, request.body["uuid"])
            self._player.reply(request, {"errcode": OK, "is_read": True})
        except Exception as error:
            self._player.log(f"[gate] c2gs_notice_read failed: {error}")

    # Answers with the monthly sign-in screen.
    def _on_sign_in_screen(self, request: Request) -> None:
        self._player.reply(request, self._sign_in_info())

    # Signs in for today and gives the reward; a second try the same day only answers "success".
    # The answer is sent before the reward messages, and exactly once even if something fails.
    def _on_sign_in(self, request: Request) -> None:
        answered = False
        try:
            reward = self._sign_in_today()
            if reward is not None:
                self._player.reply(request, {"errcode": OK})
                answered = True
                self._show_rewards([reward], rules.FROM_SIGN_IN)
        except Exception as error:
            self._player.log(f"[gate] c2gs_sign_in failed: {error}")
        if not answered:
            self._player.reply(request, {"errcode": OK})

    # Claims one day of the 7-day event (`request` names it). A refused claim gets no answer.
    def _on_claim_event_day(self, request: Request) -> None:
        try:
            claim_id = request.body.get("id")
            day = rules.event_day(claim_id)
            if day is None or not self._player.account_id:
                self._player.log(f"[gate] seven_sign_in_gain_reward REFUSED: unknown claim id {claim_id}")
                return
            if not rules.is_claimable(day["day"], state_store.get_seven_signin_state(self._player.account_id)):
                self._player.log(f"[gate] seven_sign_in_gain_reward REFUSED: day {day['day']} not claimable")
                return
            reward = self._claim_day(day)
            self._player.reply(request, {"errcode": OK})
            self._show_rewards([reward], rules.NO_SOURCE)
            self._player.log(f"[gate] 7-day sign-in day {day['day']} granted {reward}")
        except Exception as error:
            self._player.log(f"[gate] activity_seven_sign_in_gain_reward failed: {error}")

    # Claims every open day of the event at once and shows the rewards added up by item.
    def _on_claim_event_days(self, request: Request) -> None:
        try:
            if not self._player.account_id:
                return
            totals: dict[int, int] = {}
            for day in rules.claimable_days(state_store.get_seven_signin_state(self._player.account_id)):
                item_id, count = self._claim_day(day)
                totals[item_id] = totals.get(item_id, 0) + count
            self._player.reply(request, {"errcode": OK})
            if totals:
                self._show_rewards(list(totals.items()), rules.NO_SOURCE)
            self._player.log(f"[gate] 7-day sign-in claim all granted={totals}")
        except Exception as error:
            self._player.log(f"[gate] activity_seven_sign_in_batch_gain failed: {error}")

    # Helpers

    # The sign-in screen for the player now.
    def _sign_in_info(self) -> dict:
        state = state_store.get_sign_in_state(self._player.account_id) if self._player.account_id else {}
        return rules.sign_in_info(state, int(clock.time()))

    # Records today's sign-in and adds its reward; returns (item id, count), or None if there is nothing to give.
    def _sign_in_today(self) -> Optional[tuple]:
        info = self._sign_in_info()
        if not self._player.account_id or info["today_done"]:
            return None
        now = int(clock.time())
        number = state_store.record_sign_in(self._player.account_id, rules.month_key(now), daily_reset.day_index(now))
        reward = rules.sign_in_reward(info["month"], number)
        if reward is None:
            self._player.log(f"[gate] c2gs_sign_in: no reward row for month={info['month']} #{number}")
            return None
        self._add_item(*reward)
        self._player.log(f"[gate] c2gs_sign_in month={info['month']} sign-in #{number} granted {reward}")
        return reward

    # Adds the event day's reward and records the day as claimed; returns (item id, count).
    def _claim_day(self, day: dict) -> tuple[int, int]:
        item_id, count = day["item_id"], day["item_count"]
        self._add_item(item_id, count)
        state_store.mark_seven_signin_claimed(self._player.account_id, day["day"])
        return item_id, count

    # Adds `count` of an item as currency or to the bag. These rewards skip the bag size check (on the list to fix).
    def _add_item(self, item_id: int, count: int) -> None:
        if item_id <= item_ids.LAST_CURRENCY_ID:
            state_store.add_res_amount(self._player.account_id, item_id, count)
        else:
            state_store.add_bag_item(self._player.account_id, item_id, count)

    # Shows the new amounts, then the reward window for `rewards` [(item id, count)] from `source`.
    # A failing reward window is only logged: the items are already given.
    def _show_rewards(self, rewards: list, source: int) -> None:
        self._push_bag()
        self._push_resources()
        try:
            awards = [{"id": item_id, "count": count, "uuid": NO_BAG_ID} for item_id, count in rewards]
            self._player.push("gs2c_award_record", {"award_list": awards, "source_system_id": source})
        except Exception as error:
            self._player.log(f"[gate] gs2c_award_record push failed: {error}")

    # The notices from the server's notice file, with the player's read marks. An unreadable file means no notices.
    def _notices(self) -> list:
        try:
            entries = gamedata.read_json(rules.NOTICES_PATH).get("notices", [])
        except Exception as error:
            self._player.log(f"[gate] notices.json unreadable: {error}")
            return []
        read = state_store.get_notices_read(self._player.account_id) if self._player.account_id else set()
        return rules.notice_list(entries, read)
