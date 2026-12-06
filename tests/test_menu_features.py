# Tests of three small menu features: the event menu, the Clarity privilege and the experience tasks.

import json
import unittest
from unittest import mock

import support


# Stands in for features/experience_tasks/experience.py: task 1 is complete, task 2 is not.
class Experience:
    COMPLETE, GOT_AWARD, TASKS = 3, 4, {1: 1, 2: 2}    # states and tasks

    # Nothing claimed.
    def __init__(self):
        self.claimed = []    # claimed tasks

    # The saved progress.
    def load(self, account):
        return {"claimed": list(self.claimed)}

    # Saves progress.
    def save(self, account, progress):
        self.claimed = progress["claimed"]

    # One task's row.
    def entry(self, progress, task):
        return {"task_id": task, "state": self.COMPLETE if task == 1 else 2}

    # Every unclaimed task.
    def entries(self, progress):
        return [self.entry(progress, task) for task in self.TASKS if task not in progress["claimed"]]

    # A passed stage counts for task 2.
    def record_pass(self, progress, stage):
        progress["passed"] = stage
        return [2]

    # Claims the complete task once.
    def claim(self, progress, task):
        if task != 1 or task in progress["claimed"]:
            return 1, []
        progress["claimed"].append(task)
        return 0, [(2, 5)]


EXPERIENCE = Experience()    # the saved tasks
# The made-up tables: activities 3 and 4, and no bags.
GAMEDATA = support.stub_gamedata(lambda path: {"ids": ["3", "4"]} if "routine" in path else {"types": []})
GAMEDATA.table = lambda name: []
PRIVILEGES = {"clarity": {"privilege_id": 1, "item_id": 4, "amount": 80}}    # the made-up privilege
STUBS = {    # what the real modules are replaced with
    "gamedata": GAMEDATA, "clock": support.stub("clock", time=lambda: 1000), "features.experience_tasks.experience": EXPERIENCE,
    "features.progression.data": support.stub("features.progression.data", PRIVILEGES=PRIVILEGES),
    "features.multiverse.rules": support.stub("features.multiverse.rules", ACTY_TYPE=11)}
MODULES = ["features.event_menu.data", "features.event_menu.gate", "features.inventory.data",    # rebuilt
           "features.clarity_privilege.gate", "features.clarity_privilege.rules", "features.experience_tasks.gate", "features.progression.data"]
support.forget(*MODULES)
menu_gate = support.import_with("features.event_menu.gate", STUBS)          # the event menu
privilege_gate = support.import_with("features.clarity_privilege.gate", STUBS)    # the privilege
tasks_gate = support.import_with("features.experience_tasks.gate", STUBS)         # the experience tasks
support.forget(*MODULES)


# The event menu.
class EventMenuTest(unittest.TestCase):
    # Every activity ends 999 days from now; activity 3, which lasts 8 days, opens that much before the end.
    def test_activities(self):
        player = support.RecordingPlayer()
        menu_gate.push_activities(player)
        opens = {row["id"]: row["open_time"] for row in player.first("gs2c_routine_activity_list")["activitys"]}
        self.assertEqual(opens, {3: 1000 + 991 * 86400, 4: 1000})

    # Errors are logged; an unreadable table gives an empty menu.
    def test_errors(self):
        player = support.RecordingPlayer()
        player.push = mock.Mock(side_effect=RuntimeError("gone"))
        menu_gate.push_activities(player)
        self.assertIn("failed", player.lines()[-1])
        broken = support.stub("gamedata", DATA_DIR="data", read_json=mock.Mock(side_effect=OSError("missing")))
        name = "features.event_menu.data"
        support.forget(name)
        with mock.patch("builtins.print"):
            empty = support.import_with(name, {"gamedata": broken})
        support.forget(name)
        self.assertEqual(empty.ACTIVITIES, [])


# The open modes.
class OpenModesTest(unittest.TestCase):
    # Co-op is listed and joined only for accounts that have it; errors are logged.
    def test_modes(self):
        player = support.RecordingPlayer()
        joined = []
        for coop in (False, True):
            player.events.clear()
            menu_gate.push_open_modes(player, lambda: coop, {"acty_type": 9, "acty_id": 1}, lambda: joined.append(1))
            kinds = [mode["acty_type"] for mode in player.first("gs2c_acty_open_list")["acty_infos"]]
            self.assertEqual(kinds, [3, 5, 11] + ([9] if coop else []))
        self.assertEqual(joined, [1])
        menu_gate.push_open_modes(player, mock.Mock(side_effect=OSError("bad")), {}, None)
        self.assertIn("failed", player.lines()[-1])


# The Clarity privilege.
class PrivilegeTest(unittest.TestCase):
    # A player with no claims; the bonus is kept here like the inventory keeps it, and the claims like the account keeps them.
    def setUp(self):
        self.player = support.RecordingPlayer()
        self.bonus = 0
        self.saved_claims: dict = {}    # what the account has saved, so that a second connection can read it
        self.privilege = self.connect(self.player)

    # A privilege on `player`'s connection that reads and writes the same saved claims as every other one of this test.
    def connect(self, player):
        return privilege_gate.ClarityPrivilege(player, privilege_gate.PrivilegeServices(
            add_clarity=self.add, push_currencies=lambda: player.push("currencies", None),
            load_claims=lambda: json.loads(json.dumps(self.saved_claims)),
            save_claims=lambda claims: self.saved_claims.update(claims)))

    # Adds to the bonus.
    def add(self, amount):
        self.bonus += amount
        return self.bonus

    # A claim sends the currencies, the privilege, the answer and the reward window, in that order.
    def test_claim(self):
        self.privilege._on_claim(mock.Mock(body={"privilege_id": 1}))
        self.assertEqual(self.player.sent(),
                         ["currencies", "gs2c_new_bie_privilege_update", "reply", "gs2c_award_record"])
        status = self.player.first("gs2c_new_bie_privilege_update")
        self.assertEqual((status["get_reward_list"], status["end_time"], self.bonus),
                         ([{"id": 1, "last_reward_time": 1000}], 1000 + 999 * 86400, 80))
        self.assertEqual(self.player.first("gs2c_award_record")["award_list"][0]["count"], 80)

    # A second claim on the same game day is refused and gives nothing; the next game day it works again.
    # (It used to give another 80 Clarity every time it was sent.)
    def test_one_claim_a_day(self):
        day = 86400
        with mock.patch.object(privilege_gate.clock, "time", return_value=10 * day + 6 * 3600):
            self.privilege._on_claim(mock.Mock(body={"privilege_id": 1}))
        with mock.patch.object(privilege_gate.clock, "time", return_value=11 * day + 4 * 3600):    # before the reset hour
            self.privilege._on_claim(mock.Mock(body={"privilege_id": 1}))
        self.assertEqual(self.bonus, 80)
        self.assertIn("already claimed", self.player.lines()[-1])
        with mock.patch.object(privilege_gate.clock, "time", return_value=11 * day + 6 * 3600):    # after it
            self.privilege._on_claim(mock.Mock(body={"privilege_id": 1}))
        self.assertEqual(self.bonus, 160)

    # Logging in again the same game day does not allow another claim, and the status still lists the first one.
    # (The claim time used to be kept on the connection only, so every login could claim again.)
    def test_claim_survives_a_new_login(self):
        day = 86400
        with mock.patch.object(privilege_gate.clock, "time", return_value=10 * day + 6 * 3600):
            self.privilege._on_claim(mock.Mock(body={"privilege_id": 1}))
        second = support.RecordingPlayer()    # the same account on a new connection
        again = self.connect(second)
        with mock.patch.object(privilege_gate.clock, "time", return_value=10 * day + 9 * 3600):
            again.push_status()
            again._on_claim(mock.Mock(body={"privilege_id": 1}))
        self.assertEqual(self.bonus, 80)
        self.assertEqual(second.first("gs2c_new_bie_privilege_update")["get_reward_list"],
                         [{"id": 1, "last_reward_time": 10 * day + 6 * 3600}])
        self.assertIn("already claimed", second.lines()[-1])

    # Another privilege is not answered; a message without fields is only logged.
    def test_refused(self):
        self.privilege._on_claim(mock.Mock(body={"privilege_id": 2}))
        self.privilege._on_claim(mock.Mock(body=None))
        self.assertEqual((self.player.sent(), self.bonus), ([], 0))

    # The status logs errors instead of raising, and the claim message is registered.
    def test_errors_and_register(self):
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        self.privilege.push_status()
        self.assertIn("failed", self.player.lines()[-1])
        router = mock.Mock()
        self.privilege.register(router)
        self.assertEqual(router.add.call_args.args[0], "c2gs_get_privilege_reward")


# The experience tasks.
class ExperienceTasksTest(unittest.TestCase):
    # Nothing claimed.
    def setUp(self):
        EXPERIENCE.__init__()
        self.player = support.RecordingPlayer()
        self.given = []    # rewards given
        self.tasks = tasks_gate.ExperienceTasks(self.player, lambda items, source_system_id: self.given.append(items))

    # A claim gives the reward once and sends the task as claimed.
    def test_claim(self):
        self.tasks._on_claim(mock.Mock(body={"task_id": 1}))
        self.assertEqual(self.player.sent(), ["gs2c_update_event_data", "reply"])
        self.assertEqual((self.player.first("gs2c_update_event_data")["event_data"]["state"], self.given),
                         (4, [[(2, 5)]]))
        for body in ({"task_id": 1}, {"task_id": 2}, None):
            self.player.events.clear()
            self.tasks._on_claim(mock.Mock(body=body))
            self.assertEqual(self.player.sent(), ["reply"])
        self.player.account_id = ""
        self.assertEqual(self.tasks._claim(1), (1, []))

    # The list and single tasks; errors are logged; nothing is listed without an account.
    def test_screens(self):
        self.tasks.push_list()
        self.assertEqual(len(self.player.first("gs2c_chain_cenre_event_data")["event_list"]), 2)
        self.tasks.push_task(9)
        self.assertIn("failed", self.player.lines()[-1])
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        self.tasks.push_list()
        self.assertIn("failed", self.player.lines()[-1])
        self.player.account_id = ""
        self.player.events.clear()
        self.tasks.push_list()
        self.assertEqual(self.player.events, [])

    # A cleared stage is recorded and names the tasks it counts for.
    def test_record_pass(self):
        self.assertEqual(self.tasks.record_pass(5), [2])

    # The claim message is registered.
    def test_register(self):
        router = mock.Mock()
        self.tasks.register(router)
        self.assertEqual(router.add.call_args.args[0], "c2gs_get_event_reward")


if __name__ == "__main__":
    unittest.main()
