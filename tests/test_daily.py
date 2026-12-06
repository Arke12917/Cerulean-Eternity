# Tests of the daily reset (core/daily_reset) and the daily rewards (features/daily), with made-up tables.

import calendar
import unittest
from unittest import mock

import support
from core import daily_reset
from core.router import Request, Router


# The timestamp of a UTC date and hour.
def moment(year, month, day, hour=0):
    return calendar.timegm((year, month, day, hour, 0, 0))


# Made-up data files: two sign-in rows for November, and a 3-day event (days 1 and 2 give currency 3, day 3 a bag item).
FILES = {
    "sign_in.json": {"months": {"11": [[1, 3, 10], [2, 1500, 1]]}},
    "seven_signin.json": {"activity_id": 9, "period_days": 3, "days": [
        {"day": 1, "claim_id": 101, "item_id": 3, "item_count": 5}, {"day": 2, "claim_id": 102, "item_id": 3, "item_count": 6},
        {"day": 3, "claim_id": 103, "item_id": 2000, "item_count": 1}]},
    "notices.json": {"notices": [{"uuid": 1, "title": "News"}]},
}
GAMEDATA = support.stub("gamedata", DATA_DIR="data", read_json=lambda path: FILES[path.replace("\\", "/").split("/")[-1]])    # the files
STORE = support.ProfileStore()    # stands in for the saved accounts; each test adds the functions it needs
# The real rules and gate side, each given the stand-ins it imports.
rules = support.import_with("features.daily.rules", {"gamedata": GAMEDATA})
daily_gate = support.import_with("features.daily.gate", {"gamedata": GAMEDATA, "state_store": STORE})    # tested with the rules


# The reset time.
class DailyResetTest(unittest.TestCase):
    # A day runs from the reset hour to the next one.
    def test_a_day_starts_at_the_reset_hour(self):
        before, after = moment(2026, 11, 28, 4), moment(2026, 11, 28, 5)
        self.assertEqual(daily_reset.day_index(after), daily_reset.day_index(before) + 1)
        self.assertEqual(daily_reset.next_day_start(before), after)
        self.assertEqual(daily_reset.day_index(after, reset_hour=0), daily_reset.day_index(before, reset_hour=0))

    # Weeks start on Monday at the reset hour (28 November 2026 is a Saturday).
    def test_weeks_start_on_monday(self):
        self.assertEqual(daily_reset.next_week_start(moment(2026, 11, 28, 12)), moment(2026, 11, 30, 5))
        self.assertEqual(daily_reset.next_week_start(moment(2026, 11, 30, 4)), moment(2026, 11, 30, 5))
        self.assertEqual(daily_reset.next_week_start(moment(2026, 11, 30, 5)), moment(2026, 12, 7, 5))


# The sign-in and notice rules.
class RulesTest(unittest.TestCase):
    # Before the reset hour on the 1st it is still the previous month; February knows leap years.
    def test_the_game_month(self):
        self.assertEqual(rules.month_key(moment(2026, 12, 1, 4)), "2026-11")
        self.assertEqual(rules.sign_in_info({}, moment(2028, 2, 10, 12))["total_days"], 29)

    # The count belongs to its month, and today's sign-in shows as done.
    def test_sign_in_screen(self):
        now = moment(2026, 11, 28, 12)
        state = {"month_key": "2026-11", "count": 4, "last_day_index": daily_reset.day_index(now)}
        info = rules.sign_in_info(state, now)
        self.assertEqual((info["completed_days"], info["today_done"]), (4, True))
        self.assertEqual(rules.sign_in_info(state, moment(2026, 12, 2, 12))["completed_days"], 0)

    # Rewards, claim ids, claimable days and the claimed bits.
    def test_rewards(self):
        self.assertEqual(rules.sign_in_reward(11, 2), (1500, 1))
        self.assertIsNone(rules.sign_in_reward(11, 3))
        self.assertIsNone(rules.sign_in_reward(11, None))
        self.assertEqual(rules.event_day(102)["day"], 2)
        self.assertIsNone(rules.event_day(None))
        self.assertEqual([day["day"] for day in rules.claimable_days({"login_day": 2, "claimed_days": [1]})], [2])
        self.assertEqual(rules.claimed_bits([1, 3, 3]), 0b101)

    # A notice without an end never expires.
    def test_notices(self):
        [notice] = rules.notice_list([{"uuid": "1"}], {1})
        self.assertEqual((notice["is_read"], notice["end_time"], notice["type"]), (True, rules.NEVER_ENDS, rules.SYSTEM_NOTICE))

    # A missing data file leaves an empty table.
    def test_missing_file(self):
        with mock.patch.object(rules.gamedata, "read_json", side_effect=OSError("gone")):
            self.assertEqual(rules._load("x.json", "nothing happens", {}), {})


# A stand-in connection that records what is sent to it.
class Player:
    account_id = "a"              # any logged-in account
    client_channel = "global"     # the English game, the usual case

    # Starts with nothing recorded.
    def __init__(self):
        self.events = []    # what happened, as (kind, detail), kept in order because order matters

    # Records a log line.
    def log(self, text):
        self.events.append(("log", text))

    # Records a message sent to the game.
    def push(self, name, body):
        self.events.append((name, body))

    # Records an answer.
    def reply(self, request, body):
        self.events.append(("reply", body))

    # The recorded kinds, without log lines.
    def sent(self):
        return [kind for kind, _detail in self.events if kind != "log"]


# The messages, with a stand-in connection and storage.
class DailyTest(unittest.TestCase):
    # A fresh account on day 2 of the event, with recorded grants.
    def setUp(self):
        self.grants, self.claimed, self.signed = [], [], []
        STORE.get_sign_in_state = lambda account: {}
        STORE.record_sign_in = lambda account, month, day: self.signed.append(month) or len(self.signed)
        STORE.add_res_amount = lambda account, item, count: self.grants.append(("currency", item, count))
        STORE.add_bag_item = lambda account, item, count: self.grants.append(("bag", item, count))
        STORE.get_seven_signin_state = lambda account: {"login_day": 3, "claimed_days": list(self.claimed)}
        STORE.mark_seven_signin_claimed = lambda account, day: self.claimed.append(day)
        STORE.advance_seven_signin_login = lambda account, today, period: 2
        STORE.get_notices_read = lambda account: set()
        self.player, self.router = Player(), Router()
        self.daily = daily_gate.Daily(self.player, lambda: self.player.push("bag", None), lambda: self.player.push("res", None))
        self.daily.register(self.router)

    # Sends one request.
    def ask(self, name, **body):
        self.assertTrue(self.router.dispatch(Request(name, 1, 1, body)))

    # The answer comes before the reward messages, and only once.
    def test_sign_in(self):
        with mock.patch.object(daily_gate.clock, "time", lambda: moment(2026, 11, 28, 12)):
            self.ask("c2gs_sign_in")
        self.assertEqual(self.player.sent(), ["reply", "bag", "res", "gs2c_award_record"])
        self.assertEqual(self.grants, [("currency", 3, 10)])

    # A failure is answered with "success" exactly once.
    def test_a_failing_sign_in_still_answers(self):
        STORE.record_sign_in = mock.Mock(side_effect=RuntimeError("broken"))
        self.ask("c2gs_sign_in")
        self.assertEqual(self.player.sent(), ["reply"])

    # Without a reward row the game is still answered, and nothing is granted.
    def test_sign_in_without_a_reward(self):
        with mock.patch.object(daily_gate.clock, "time", lambda: moment(2026, 10, 3, 12)):
            self.ask("c2gs_sign_in")
        self.assertEqual((self.player.sent(), self.grants), (["reply"], []))

    # Refused event claims get no answer; "claim all" adds rewards up by item.
    def test_event_claims(self):
        self.ask("c2gs_activity_seven_sign_in_gain_reward", id=999)
        self.claimed.append(3)
        self.ask("c2gs_activity_seven_sign_in_gain_reward", id=103)
        self.assertEqual(self.player.sent(), [])
        self.ask("c2gs_activity_seven_sign_in_batch_gain")
        award = next(body for kind, body in self.player.events if kind == "gs2c_award_record")
        self.assertEqual(award["award_list"], [{"id": 3, "count": 11, "uuid": 0}])
        self.assertEqual(sorted(self.claimed), [1, 2, 3])

    # A single claim grants the day's reward to the bag.
    def test_single_event_claim(self):
        self.ask("c2gs_activity_seven_sign_in_gain_reward", id=103)
        self.assertEqual(self.grants, [("bag", 2000, 1)])
        self.assertEqual(self.player.sent(), ["reply", "bag", "res", "gs2c_award_record"])

    # The login messages, and a notice marked read only when saving works.
    def test_login_messages_and_notice_read(self):
        self.daily.push_seven_day_event()
        self.daily.push_sign_in()
        self.daily.push_notices()
        self.assertEqual(self.player.sent(), ["gs2c_activity_seven_sign_in", "gs2c_sign_in_history", "gs2c_notice_list"])
        STORE.mark_notice_read = mock.Mock(side_effect=RuntimeError("broken"))
        self.ask("c2gs_notice_read", uuid=1)
        self.assertNotIn("reply", self.player.sent())


if __name__ == "__main__":
    unittest.main()
