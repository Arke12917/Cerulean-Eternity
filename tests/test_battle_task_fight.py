# Tests of the battle task banner of one fight (features/battle_tasks/fight_tasks), with a made-up fight and made-up floor chains.

import types
import unittest
from unittest import mock

import support

# The made-up chain of floor 10: three tasks, bound to the rooms with logic numbers 101, 102 and 103.
CHAIN = [{"task_id": 1, "room_contace": "101&x", "desc": "a"}, {"task_id": 2, "room_contace": "102", "desc": "b"},
         {"task_id": 3, "room_contace": "103", "desc": "c"}]
# The made-up task tables: floor 10 has the chain and floor 11 has none.
TASK_DATA = support.stub(
    "features.battle_tasks.data", BATTLE_TASKS_BY_FLOOR={10: CHAIN}, CH2_NODE_ACTIVE_TASK={7: 2}, CH3_NODE_ACTIVE_TASK={8: 2},
    BATTLE_TASK_COMPLETION_TRIGGERS={10: {1: {"event": "fight_end", "room_logic_num": 101},
                                          2: {"event": "story_end", "story_id": 55}}})
# The made-up rooms of floors 10 and 11: room numbers 1 to 3 hold the logic numbers 101 to 103.
ROOMS = support.stub("features.fight_rooms.data", MAP_CONNECT={10: {1: {"logic_num": 101}, 2: {"logic_num": 102},
                                                                    3: {"logic_num": 103}}, 11: {1: {"logic_num": 201}}})
# What the real modules are replaced with.
STUBS = {"features.battle_tasks.data": TASK_DATA, "features.fight_rooms.data": ROOMS,
         "features.story_data.chapter1": support.stub("features.story_data.chapter1", NODE_TO_FLOOR={4: {"first_room_id": 102}})}
support.forget("features.battle_tasks.fight_tasks", *STUBS)
with mock.patch("builtins.print"):
    fight_tasks = support.import_with("features.battle_tasks.fight_tasks", STUBS)    # the module under test
support.forget("features.battle_tasks.fight_tasks", *STUBS)


# A made-up fight session: it records what is sent and holds where the player is.
class FakeFight(support.RecordingPlayer):
    # Starts on floor 10, room 1, tracking no task, with no chapter 2 or 3 node and no side story machine.
    def __init__(self):
        super().__init__("a")
        self.current_floor_id = 10    # the floor the player is on
        self.current_room_num = 1    # the room the player is in
        self.current_task_id = None    # the tracked task
        self.wave_kill_count = 4    # the waves of enemies killed so far
        self._ch2_node_id = None    # the chapter 2 node, when in chapter 2
        self._ch3_node_id = None    # the chapter 3 node, when in chapter 3
        self.audited = []    # the audit events
        # The node exits, which find the node of every room to be 4.
        self.node_exits = types.SimpleNamespace(_resolve_node_for_room_logic_num=lambda floor, logic_num: 4)

    # The stage machine, which is this made-up session itself, as it answers the calls.
    @property
    def stage_machine(self):
        return self

    # The side story machine, of which there is none.
    def _ss_machine(self):
        return None


    # The run audit, which is this made-up session itself, as it records the audit calls.
    @property
    def run_audit(self):
        return self

    # Records an audit event.
    def _audit(self, kind, data):
        self.audited.append((kind, data))

    # Records a reply.
    def send_reply(self, name, session_id, body, proto_id):
        self.events.append(("reply", name))


# The banner's behaviour.
class BattleTaskFightTest(unittest.TestCase):
    # Starts a banner on a fresh fight.
    def setUp(self):
        self.fight = FakeFight()
        self.banner = fight_tasks.BattleTaskFight(self.fight)

    # The task of the room the player is in is found by its logic number, and a room with none gives nothing.
    def test_match_room_task(self):
        self.assertEqual(self.banner._match_room_task(), (1, "a"))
        self.fight.current_room_num = 3
        self.assertEqual(self.banner._match_room_task(), (3, "c"))
        self.fight.current_floor_id = 11
        self.fight.current_room_num = 1
        self.assertEqual(self.banner._match_room_task(), (None, None))

    # With no room match the tracked task stays, unless it is from another floor, which resets to the first.
    def test_select_task(self):
        self.fight.current_room_num = 9
        self.assertEqual(self.banner._select_battle_task(), (1, "a"))
        self.fight.current_task_id = 2
        self.assertEqual(self.banner._select_battle_task(), (2, "b"))
        self.fight.current_task_id = 999
        self.assertEqual(self.banner._select_battle_task(), (1, "a"))

    # The first push lists no finished tasks and marks the room's task, and a later one lists the finished ones before it.
    def test_push_list(self):
        self.banner._push_battle_task()
        self.assertEqual(self.fight.first("gs2c_battle_task_list"),
                         {"task_list": [{"id": 1, "state": 2, "progress": [], "dur_value": 0}], "mark_task": 1})
        self.fight.current_room_num = 3
        self.banner._push_battle_task()
        sent = [body for kind, body in self.fight.events if kind == "gs2c_battle_task_list"][-1]
        self.assertEqual([task["id"] for task in sent["task_list"]], [1, 2, 3])
        self.assertEqual([task["state"] for task in sent["task_list"]], [3, 3, 2])
        self.assertEqual(self.fight.current_task_id, 3)

    # A floor with no tasks gets an empty list, and none is tracked.
    def test_push_empty_floor(self):
        self.fight.current_floor_id = 11
        self.fight.current_task_id = 5
        self.banner._push_battle_task()
        self.assertEqual(self.fight.first("gs2c_battle_task_list"), {"task_list": [], "mark_task": 0})
        self.assertIsNone(self.fight.current_task_id)

    # A chapter 2 node shows its own task, and everything before it in the chain as finished.
    def test_push_chapter2_node(self):
        self.fight._ch2_node_id = 7
        self.banner._push_battle_task()
        self.assertEqual(self.fight.first("gs2c_battle_task_list")["mark_task"], 2)
        self.assertEqual(self.fight.current_task_id, 2)

    # Chapter 3 keeps the tracked task when it is already past the node's own.
    def test_push_chapter3_node(self):
        self.fight._ch3_node_id = 8
        self.fight.current_task_id = 3
        self.banner._push_battle_task()
        self.assertEqual(self.fight.current_task_id, 3)

    # A side story machine sends its own list, and nothing else is sent.
    def test_push_side_story(self):
        machine = mock.Mock()
        self.fight._ss_machine = lambda: machine
        self.banner._push_battle_task()
        machine.push_task_list.assert_called_once_with()
        self.assertEqual(self.fight.sent(), [])

    # A chapter 2 node with no task of its own in the chain falls through to the room's task, and says so.
    def test_push_unknown_node_falls_through(self):
        self.fight._ch2_node_id = 99
        self.banner._push_battle_task()
        self.assertEqual(self.fight.first("gs2c_battle_task_list")["mark_task"], 1)
        self.assertTrue(any("falling through to generic resolution" in line for line in self.fight.lines()))

    # A chapter 3 node moves to its own task when the tracked one is behind it.
    def test_push_chapter3_node_ahead_of_tracked(self):
        self.fight._ch3_node_id = 8
        self.fight.current_task_id = 1
        self.banner._push_battle_task()
        self.assertEqual(self.fight.first("gs2c_battle_task_list")["mark_task"], 2)

    # A room whose task is behind the tracked one does not take the banner back.
    def test_push_does_not_regress(self):
        self.fight.current_task_id = 3
        self.banner._push_battle_task()
        self.assertEqual(self.fight.first("gs2c_battle_task_list")["mark_task"], 3)
        self.assertTrue(any("would regress below tracked 3" in line for line in self.fight.lines()))

    # With no room match and nothing tracked, the task after the last one passed in the node's rooms is shown.
    def test_push_resumes_after_passed_room(self):
        rooms = ROOMS.MAP_CONNECT[10]
        rooms[4] = {"logic_num": 104}    # a room that no task is bound to
        self.addCleanup(rooms.pop, 4)
        self.fight.current_room_num = 4
        self.banner._push_battle_task()
        self.assertEqual(self.fight.first("gs2c_battle_task_list")["mark_task"], 2)
        self.assertTrue(any("resuming at task_id=2" in line for line in self.fight.lines()))

    # A failing send is logged and does not escape.
    def test_push_failure_is_logged(self):
        # A send that always fails.
        def failing(name, body):
            raise RuntimeError("down")
        self.fight.push = failing
        self.banner._push_battle_task()
        self.assertTrue(any("push battle_task failed: down" in line for line in self.fight.lines()))

    # Entering the next task's room advances; a room at or behind the tracked task, or two steps ahead, does not.
    def test_advance_if_needed(self):
        self.fight.current_task_id = 1
        self.fight.current_room_num = 2
        self.banner._advance_battle_task_if_needed()
        self.assertEqual(self.fight.current_task_id, 2)
        self.assertEqual(self.fight.audited, [("task", {"from": 1, "to": 2, "desc": "b"})])
        self.fight.current_room_num = 1
        self.banner._advance_battle_task_if_needed()
        self.assertEqual(self.fight.current_task_id, 2)
        self.fight.current_task_id = 1
        self.fight.current_room_num = 3
        self.banner._advance_battle_task_if_needed()
        self.assertEqual(self.fight.current_task_id, 1)

    # With no task tracked nothing advances.
    def test_advance_without_task(self):
        self.fight.current_room_num = 2
        self.banner._advance_battle_task_if_needed()
        self.assertIsNone(self.fight.current_task_id)
        self.assertEqual(self.fight.sent(), [])

    # The event the data names completes the tracked task; another room or story does not.
    def test_event_completion(self):
        self.fight.current_task_id = 1
        self.banner._check_event_task_completion("fight_end", room_logic_num=999)
        self.assertEqual(self.fight.current_task_id, 1)
        self.banner._check_event_task_completion("fight_end", room_logic_num=101)
        self.assertEqual(self.fight.current_task_id, 2)
        self.banner._check_event_task_completion("story_end", story_id=1)
        self.assertEqual(self.fight.current_task_id, 2)
        self.banner._check_event_task_completion("story_end", story_id=55)
        self.assertEqual(self.fight.current_task_id, 3)

    # The game's report completes only the tracked task, and the last task of a floor has no next one.
    def test_complete_report(self):
        self.fight.current_task_id = 2
        self.banner._handle_complete_task_report(1)
        self.assertEqual(self.fight.current_task_id, 2)
        self.banner._handle_complete_task_report(2)
        self.assertEqual(self.fight.current_task_id, 3)
        self.banner._handle_complete_task_report(3)
        self.assertEqual(self.fight.current_task_id, 3)

    # The progress is the wave kill count of the tracked task, and is held back until a task is tracked.
    def test_progress(self):
        self.banner._push_battle_task_progress()
        self.assertEqual(self.fight.sent(), [])
        self.fight.current_task_id = 1
        self.banner._push_battle_task_progress()
        self.assertEqual(self.fight.first("gs2c_battle_task_info"),
                         {"task": {"id": 1, "state": 2, "progress": [{"id": 100006, "progress": 4}], "dur_value": 0}})

    # A room is in the tracked task's phase when the task is bound to it, or to a task of an unbroken run with it.
    def test_room_in_phase(self):
        self.fight.current_task_id = 2
        self.assertTrue(self.banner._room_in_task_phase((10, 2)))
        self.assertFalse(self.banner._room_in_task_phase((10, 1)))
        self.fight.current_task_id = None
        self.assertFalse(self.banner._room_in_task_phase((10, 2)))

    # A task whose room lies before the node's first room is already passed.
    def test_task_room_passed(self):
        passed = fight_tasks.BattleTaskFight._is_task_room_already_passed
        self.assertTrue(passed("101&x", 102))
        self.assertFalse(passed("102", 102))
        self.assertFalse(passed("bad", 102))
        self.assertFalse(passed(None, 102))
        self.assertFalse(passed("101", None))

    # The node of the room the player is in comes from the fight; an unknown room gives none.
    def test_current_node(self):
        self.assertEqual(self.banner._resolve_current_node_id(), 4)
        self.fight.current_room_num = 99
        self.assertIsNone(self.banner._resolve_current_node_id())

    # The game marking a task is answered with the tracked task, or the first tower's when none is tracked.
    def test_mark_task(self):
        request = mock.Mock(proto_id=1, session_id=2, body={"task_id": 77})
        self.fight.current_task_id = 2
        self.banner._on_mark_task(request)
        self.assertEqual(self.fight.first("gs2c_update_mark_task"), {"task_id": 2})
        self.fight.current_task_id = None
        self.banner._on_mark_task(request)
        self.assertEqual([body for kind, body in self.fight.events if kind == "gs2c_update_mark_task"][-1], {"task_id": 101101})

    # The banner answers the mark task message.
    def test_register(self):
        router = mock.Mock()
        self.banner.register(router)
        router.add.assert_called_once_with("c2gs_mark_task", self.banner._on_mark_task)


if __name__ == "__main__":
    unittest.main()
