# Tests of the battle task tables (features/battle_tasks), with made-up data files.

import json
import os
import tempfile
import unittest
from unittest import mock

import support

FOLDER = tempfile.TemporaryDirectory()    # the made-up data folder
# The made-up folder of room tables, as the data folder has it.
EVENTS = os.path.join(FOLDER.name, "room_events")
os.makedirs(EVENTS)
FILES = {"chapter1_battle_tasks.json": {"1011": [{"task_id": 1}], "1012": [{"task_id": 2}]},
         "chapter2_battle_tasks.json": {"_comment": "x", "2011": [{"task_id": 3}], "node_active_task": {"7": "3"}}}    # chapter 3's file is missing
for name, content in FILES.items():
    with open(os.path.join(EVENTS, name), "w", encoding="utf-8") as handle:
        json.dump(content, handle)

# What the real data module is replaced with.
STUBS = {"gamedata": support.stub("gamedata", DATA_DIR=FOLDER.name, table=lambda name: {"a": 1},
                                  read_json=lambda path: json.load(open(path, encoding="utf-8")))}
support.forget("features.battle_tasks.data")
with mock.patch("builtins.print"):
    data = support.import_with("features.battle_tasks.data", STUBS)    # the module under test
support.forget("features.battle_tasks.data")


# The battle task tables.
class BattleTasksTest(unittest.TestCase):
    # Chapter 1's chains come first and chapter 2's are added, with the "_" notes and the node table left out of the chains.
    def test_chains(self):
        self.assertEqual(data.BATTLE_TASKS_BY_FLOOR, {1011: [{"task_id": 1}], 1012: [{"task_id": 2}], 2011: [{"task_id": 3}]})

    # The task a node has active is read as numbers; a chapter whose file is missing has none.
    def test_active_tasks(self):
        self.assertEqual(data.CH2_NODE_ACTIVE_TASK, {7: 3})
        self.assertEqual(data.CH3_NODE_ACTIVE_TASK, {})

    # The completion triggers come from the named table.
    def test_triggers(self):
        self.assertEqual(data.BATTLE_TASK_COMPLETION_TRIGGERS, {"a": 1})


if __name__ == "__main__":
    unittest.main()
