# Tests of the Tome of Fate Course, weekly tasks and album (features/tome_of_fate), with made-up tables.

import contextlib
import io
import os
import unittest
from unittest import mock

import support
from core import task_states

WEEK = [100]    # the stand-in week number
# The made-up data files, by name. Node 2 and chapter 2 open once node 1 is claimed.
TABLES = {
    "curse_course.json": {
        "chapters": [{"id": 1, "unlock_after_task_id": None}, {"id": 2, "unlock_after_task_id": 1}],
        "nodes": [{"id": 1, "chapter_id": 1, "level_required": 5, "unlock_after_task_id": None,
                   "unlock_condition_id": None},
                  {"id": 2, "chapter_id": 1, "level_required": 20, "unlock_after_task_id": 1,
                   "unlock_condition_id": 900},
                  {"id": 3, "chapter_id": 2, "level_required": 1, "unlock_after_task_id": 2,
                   "unlock_condition_id": 901}],
        "award_items": [[1, 100, 100], [1002, 4, 4]]},
    "curse_illustrated_ids.json": {"categories": [{"type": 1}, {"type": 4}]},
    "curse_week_tasks.json": {"tasks": [{"id": 10, "kind": "chest_opened", "threshold": 2, "items": [[3, 20]]},
                                        {"id": 11, "kind": "floor_clear", "threshold": 1, "items": [[3, 5]]}]},
    "curse_illustrated_tasks.json": {"award_items": [[3, 50]],
                                     "tasks": [{"id": 20, "type": 1, "threshold": 2}, {"id": 21, "type": 4, "threshold": 1}]},
}


# One made-up data file.
def read(path):
    return TABLES[os.path.basename(path)]


# Stands in for state_store: claims, weekly counts and collected entries.
class Store(support.ProfileStore):
    # A new account.
    def reset(self):
        self.res, self.bag, self.claimed, self.week, self.counts, self.album = {}, {}, {}, None, {}, {}

    # Changes a currency.
    def add_res_amount(self, account, item, count):
        self.res[item] = self.res.get(item, 0) + count

    # Adds to the bag.
    def add_bag_item(self, account, item, count):
        self.bag[item] = self.bag.get(item, 0) + count

    # Claimed Course nodes.
    def get_curse_course_claimed(self, account):
        return set(self.claimed.get("course", []))

    # Claims a node.
    def mark_curse_course_claimed(self, account, task):
        self.claimed.setdefault("course", []).append(task)

    # Claimed weekly tasks.
    def get_curse_week_tasks_claimed(self, account):
        return set(self.claimed.get("week", []))

    # Claims a weekly task.
    def mark_curse_week_task_claimed(self, account, task):
        self.claimed.setdefault("week", []).append(task)

    # Claimed album tasks.
    def get_curse_illustrated_tasks_claimed(self, account):
        return set(self.claimed.get("album", []))

    # Claims an album task.
    def mark_curse_illustrated_task_claimed(self, account, task):
        self.claimed.setdefault("album", []).append(task)

    # Starts a new week, keeping counts the first time.
    def apply_curse_week_reset(self, account, week):
        previous, self.week = self.week, week
        if previous in (None, week):
            return False
        self.counts, self.claimed["week"] = {}, []
        return True

    # This week's counts.
    def get_curse_week_progress(self, account):
        return dict(self.counts)

    # Counts an action.
    def increment_curse_week_progress(self, account, kind, amount):
        self.counts[kind] = self.counts.get(kind, 0) + amount
        return self.counts[kind]

    # Collected entries by section.
    def get_curse_illustrated(self, account):
        return {section: list(ids) for section, ids in self.album.items()}

    # Collects an entry; False if already there.
    def add_curse_illustrated(self, account, section, entry):
        ids = self.album.setdefault(int(section), [])
        if entry in ids:
            return False
        ids.append(entry)
        return True


STORE = Store()    # the saved account
STORE.reset()
STUBS = {    # what the real modules are replaced with
    "gamedata": support.stub_gamedata(read), "state_store": STORE,
    "clock": support.stub("clock", time=lambda: 0),
    "features.battle_pass.rules": support.stub("features.battle_pass.rules", week_index=lambda now: WEEK[0])}
# Modules rebuilt around the stand-ins, and forgotten again so other tests do not find them.
MODULES = ["features.battle_pass.rules"] + ["features.tome_of_fate." + name
                                            for name in ("course_data", "course", "course_gate")]
support.forget(*MODULES)
course_gate = support.import_with("features.tome_of_fate.course_gate", STUBS)    # imports the rules and tables
course, data = course_gate.course, course_gate.data    # the ones the gate uses
support.forget(*MODULES)


# A stand-in connection that records what is sent to it.
class Player:
    account_id = "a"    # any logged-in account

    # Starts with nothing recorded.
    def __init__(self):
        self.events = []    # what happened, as (kind, detail), kept in order because order matters

    # Records a log line.
    def log(self, text):
        self.events.append(("log", text))

    # Records a message sent to the game.
    def push(self, name, body):
        self.events.append((name, body))

    # The recorded kinds, without log lines.
    def sent(self):
        return [kind for kind, _detail in self.events if kind != "log"]


# The rules.
class RulesTest(unittest.TestCase):
    # A new account in week 100.
    def setUp(self):
        STORE.reset()
        WEEK[0] = 100

    # Nodes and chapters open as the nodes before them are claimed.
    def test_chapters(self):
        self.assertEqual(course.chapters("a"), [{"chapter_id": 1, "node_list": [1], "condition_list": []}])
        STORE.claimed["course"] = [1]
        self.assertEqual(course.chapters("a"), [{"chapter_id": 1, "node_list": [1, 2], "condition_list": [900]},
                                                {"chapter_id": 2, "node_list": [], "condition_list": []}])
        STORE.claimed["course"] = [1, 2]
        self.assertEqual(course.chapters("a")[1], {"chapter_id": 2, "node_list": [3], "condition_list": [901]})

    # Nodes need the Seer level; every node pays the same reward.
    def test_nodes(self):
        totals, claimed = course.claim_nodes("a", [1, 2, 99], lambda: 10)
        self.assertEqual((totals, claimed), ({1: 100, 1002: 4}, [1]))
        self.assertEqual((STORE.res, STORE.bag), ({1: 100}, {1002: 4}))
        states = [entry["state"] for entry in course.course_entries("a", 10)]
        self.assertEqual(states, [task_states.CLAIMED, task_states.IN_PROGRESS, task_states.CLAIMABLE])

    # The first week keeps counts; a later week clears them.
    def test_weeks(self):
        STORE.counts = {"chest_opened": 5}
        self.assertIsNone(course.reset_week("a"))
        self.assertIsNone(course.reset_week(""))
        self.assertEqual(course.weekly_progress("a", data.WEEKLY_TASKS[10]), (5, True))
        self.assertEqual(course.weekly_progress("", data.WEEKLY_TASKS[10]), (0, False))
        self.assertEqual(course.claim_weekly("a", [10, 11]), ({3: 20}, [10]))
        WEEK[0] = 101
        self.assertEqual(course.reset_week("a"), 101)
        self.assertEqual([entry["state"] for entry in course.weekly_entries("a")], [task_states.IN_PROGRESS] * 2)

    # Album tasks count their own section.
    def test_album(self):
        STORE.album = {1: [5, 6], 4: [1]}
        self.assertEqual(course.album("a"), [{"type": 1, "id_list": [5, 6]}, {"type": 4, "id_list": [1]}])
        self.assertEqual([entry["progress"][0]["progress"] for entry in course.album_entries("a")], [2, 1])
        self.assertEqual(course.claim_album("a", [20, 21, 10]), ({3: 100}, [20, 21]))


# The connection side.
class CourseGateTest(unittest.TestCase):
    # A new account and a Course whose services are recorded.
    def setUp(self):
        STORE.reset()
        WEEK[0] = 100
        self.player, self.achieved = Player(), mock.Mock()
        self.listed = [{"id": task} for task in (10, 11, 20, 21)]
        self.tome = course_gate.TomeCourse(self.player, course_gate.CourseServices(
            seer_level=lambda: 30, push_task_list=lambda: self.listed,
            push_task=lambda task: self.player.push("task", task["id"]), push_achievements=self.achieved))

    # The task list gets nodes, weekly and album tasks only when logged in.
    def test_entries(self):
        self.assertEqual([len(self.tome.course_task_entries()), len(self.tome.weekly_task_entries()),
                          len(self.tome.album_task_entries())], [3, 2, 2])
        self.player.account_id = ""
        self.assertEqual(self.tome.course_task_entries() + self.tome.weekly_task_entries()
                         + self.tome.album_task_entries(), [])

    # Claiming nodes re-sends the chapters; weekly and album rewards are combined.
    def test_claims(self):
        self.assertEqual(self.tome.claim_nodes([1])[1], [1])
        self.assertEqual(self.player.sent(), ["gs2c_activity_curse_chapter_list"])
        self.player.events.clear()
        self.assertEqual(self.tome.claim_nodes([1]), ({}, []))
        self.assertEqual(self.player.sent(), [])
        STORE.counts, STORE.album = {"chest_opened": 2}, {1: [5, 6]}
        self.assertEqual(self.tome.claim_weekly_and_album([10, 20]), ({3: 70}, [10, 20]))
        self.player.account_id = ""
        self.assertEqual((self.tome.claim_nodes([1]), self.tome.claim_weekly_and_album([10])), (({}, []), ({}, [])))

    # Counting an action shows that action's tasks; a new week is logged.
    def test_count_week(self):
        self.tome.count_week(data.CHEST_OPENED, 3)
        self.assertEqual((STORE.counts, self.player.sent()), ({"chest_opened": 3}, ["task"]))
        WEEK[0] = 101
        self.tome.count_week(data.FLOOR_CLEARED)
        self.assertIn("reset for week 101", " ".join(str(detail) for _kind, detail in self.player.events))
        self.tome._services = self.tome._services._replace(push_task_list=mock.Mock(side_effect=RuntimeError("gone")))
        self.tome.count_week(data.CHEST_OPENED)
        self.assertIn("failed", self.player.events[-1][1])

    # A new album entry is sent, then achievements, then its section's tasks; a known one does nothing.
    def test_unlock(self):
        self.listed = [{"id": 20}]
        self.tome.unlock_album_entry(data.SECT, 5)
        self.assertEqual(self.player.sent(), ["gs2c_activity_curse_illustrated_update", "task"])
        self.achieved.assert_called_once_with(data.ALBUM_ACHIEVEMENTS)
        self.player.events.clear()
        self.tome.unlock_album_entry(data.SECT, 5)
        self.assertEqual(self.player.sent(), [])
        self.tome._services = self.tome._services._replace(push_task_list=mock.Mock(side_effect=RuntimeError("gone")))
        self.tome.unlock_album_entry(data.SECT, 6)
        self.assertIn("failed", self.player.events[-1][1])
        self.player.account_id = ""
        self.player.events.clear()
        self.tome.unlock_album_entry(data.SECT, 7)
        self.tome.count_week(data.CHEST_OPENED)
        self.assertEqual(self.player.events, [])

    # The screens log errors instead of raising, and send nothing before login.
    def test_pushes(self):
        self.tome.push_chapters()
        self.tome.push_album()
        self.assertEqual(self.player.sent(),
                         ["gs2c_activity_curse_chapter_list", "gs2c_activity_curse_illustrated_list"])
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        for push in (self.tome.push_chapters, self.tome.push_album):
            self.player.events.clear()
            push()
            self.assertIn("failed", self.player.events[-1][1])
        self.player.account_id = ""
        self.player.events.clear()
        self.tome.push_chapters()
        self.tome.push_album()
        self.assertEqual(self.player.events, [])

    # Missing tables leave every part empty with a warning each.
    def test_unreadable(self):
        broken = support.stub_gamedata(mock.Mock(side_effect=OSError("missing")))
        name = "features.tome_of_fate.course_data"
        support.forget(name)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            empty = support.import_with(name, {"gamedata": broken})
        support.forget(name)
        self.assertEqual((empty.CHAPTERS, empty.NODES, empty.NODE_REWARD, empty.ALBUM_CATEGORIES,
                          empty.WEEKLY_TASKS, empty.ALBUM_TASKS, empty.ALBUM_TASK_REWARD), ([], {}, [], [], {}, {}, []))
        self.assertEqual(output.getvalue().count("WARNING"), 4)


if __name__ == "__main__":
    unittest.main()
