# Tests of the side-story stage machine of a fight (features/stage_machines/side_story_machine), with a made-up stage.
# They cover its rooms, doors, mazes, fight end, tasks and NPCs.

import types
import unittest
from unittest import mock

import support

# The made-up stage: floor 100 has plain rooms 1 and 2, a maze room 3 with its punishment room 99, and a group maze room 5.
# Floor 200 has the last room, whose end door ends the stage.
STAGE = {
    "tower_id": 7,
    "floors": [
        {"map_id": 100, "floor_idx": 1, "start_room_num": 1, "rooms": {
            "1": {"room_id": 11, "end_dir": 0, "fight_end_gated_dirs": [], "connections": {"1": {"target_room_num": 2, "locked": False}}},
            "2": {"room_id": 12, "end_dir": 3, "fight_end_gated_dirs": [2],
                  "connections": {"2": {"target_room_num": 1, "locked": False}, "4": {"target_room_num": 6, "locked": True}}},
            "3": {"room_id": 13, "end_dir": 0, "fight_end_gated_dirs": [], "connections": {},
                  "maze": {"forward_room_num": 4, "punish_room_num": 99}},
            "4": {"room_id": 14, "end_dir": 0, "fight_end_gated_dirs": [], "connections": {}},
            "5": {"room_id": 15, "end_dir": 0, "fight_end_gated_dirs": [], "connections": {},
                  "maze": {"style": "group", "n": 2, "steps": [{"correct_dir": 2}, {"correct_dir": 3}], "step_keys": [5, 91],
                          "forward_room_num": 4, "punish_room_num": 98}},
            "91": {"room_id": 115, "end_dir": 0, "fight_end_gated_dirs": [], "connections": {}, "maze_step": 1, "maze_origin": 5},
            "98": {"room_id": 118, "end_dir": 0, "fight_end_gated_dirs": [], "connections": {"1": {"target_room_num": 5, "locked": False}},
                   "maze_punishment": True, "maze_origin": 5},
            "99": {"room_id": 19, "end_dir": 0, "fight_end_gated_dirs": [], "connections": {"1": {"target_room_num": 3, "locked": False}},
                   "maze_punishment": True, "maze_origin": 3}}},
        {"map_id": 200, "floor_idx": 2, "start_room_num": 1, "rooms": {
            "1": {"room_id": 21, "end_dir": 3, "fight_end_gated_dirs": [], "connections": {}}}}],
    "task_groups": {"5": [{"id": 51, "conds": [{"id": 1, "value": 2}]}, {"id": 52, "pre": 51, "conds": []}]},
}
# The made-up side-story data: the maze rules of the real ones, stage 10 being a hard stage and stage 11 one with no backtracking.
SIDESTORY = support.stub(
    "sidestory", STAGES={10: STAGE, 11: STAGE}, NO_BACKTRACK_STAGES={11}, HARD_STAGES={10}, MAZE_WAYPOINTS=(1, 2, 3, 4), MAZE_CORRECT_DIR=2,
    MAZE_PICK_LIMIT=3, MAZE_LOOP_DIRS=(1, 2), MAZE_COMPLETE_DIR=3, GOD_NPC_DEFAULT=500, CHOOSE_NPCS={61: "choice.lua"},
    CHOOSE_RETAIN={61: {1: True}}, room_info=lambda room_num, room_id, room: {"room_num": room_num, "room_id": room_id})
# The made-up compendium: NPC 71 drops battle item 700 that has entry 8, NPC 72 drops item 701 that has none.
COMPENDIUM = support.stub("compendium", fixed_drop_item=lambda npc_id: {71: 700, 72: 701}.get(npc_id),
                          collection_for_item=lambda item: {700: 8}.get(item))
# The made-up packer, which hands its arguments back as they are.
SERI = support.stub("core.seri", pack=lambda *args: args, unpack=lambda value: value)
# The made-up storage, which records what is wiped.
STATE = mock.Mock()
# The made-up chapter data: floor 100 is a floor of a chain, which hard stages forbid going back on.
CHAIN = types.SimpleNamespace(floor_is_chain=lambda floor: floor["map_id"] == 100)
# What the real modules are replaced with.
STUBS = {"features.story_data.sidestory": SIDESTORY, "features.archive.compendium": COMPENDIUM, "core.seri": SERI, "state_store": STATE, "features.story_data.storychap": CHAIN}
MODULE = "features.stage_machines.side_story_machine"    # the module under test
support.forget(MODULE)
with mock.patch("builtins.print"):
    side_story_machine = support.import_with(MODULE, STUBS)    # the module under test, with its names stubbed
support.forget(MODULE)


# A made-up fight session holding the room and the state the machine reads and sets.
class FakeSession(support.RecordingPlayer):
    TP_INFLIGHT_TIMEOUT_SECONDS = 20    # how long a transition may run before the guard clears itself

    # Starts in floor 100, room 1, with nothing created and no gate session problems.
    def __init__(self):
        super().__init__("a")
        self.current_floor_id = 100    # the floor the player is on
        self.current_room_num = 1    # the room the player is in
        self._tp_points_created = {"old"}    # the doors made in the room
        self._tp_points_to_reveal = ["old"]    # the doors waiting to glow
        self.wave_kill_count = 3    # the waves killed in the room
        self.fight_end_seen = False    # whether the room's fight ended
        self._appoint_tp_dirs_opened = {}    # the doors a script opened
        self._tp_transition_in_flight = False    # whether a transition runs
        self._tp_transition_in_flight_since = None    # when it began
        self._indep_fight_start_time = None    # when the fight began
        self._died_hero_uuids = {1}    # the heroes that died
        self._linear_blow_count = 4    # the blows struck
        self._linear_condition_progress = {9: 1}    # the progress of the stage's conditions
        self.gate = mock.Mock()    # the gate session
        self.pushed = []    # what the transitions were asked to do
        # The room transitions, which record what the machine asks of them.
        self.transitions = types.SimpleNamespace(
            _push_create_tp_point=lambda key, d: self.pushed.append(("tp", key, d)),
            _push_hide_tp_point_effect=lambda d: self.pushed.append(("hide", d)),
            _push_room_pass_status=lambda state: self.pushed.append(("pass", state)),
            _arm_tp_transition=lambda: self.pushed.append("arm"))
        self.combat = types.SimpleNamespace(_build_damage_record=lambda: "damage")    # the hero combat

    # The gate session.
    def _gate_session(self):
        return self.gate


# The behaviour shared by the tests: a machine for stage 10 on a fresh session.
class MachineCase(unittest.TestCase):
    # Starts the machine, with the made-up storage and chapter data as they were first.
    def setUp(self):
        self.session = FakeSession()
        self.machine = side_story_machine.SideStoryMachine(self.session, 10)
        STATE.reset_mock(return_value=True, side_effect=True)
        CHAIN.floor_is_chain = lambda floor: floor["map_id"] == 100
        self.state_store = STATE    # the made-up storage
        self.chain = CHAIN    # the made-up chapter data

    # Moves the player to room `room_num` of floor `map_id`.
    def go(self, map_id, room_num):
        self.session.current_floor_id, self.session.current_room_num = map_id, room_num

    # The log lines the machine wrote, without the stage prefix.
    def lines(self):
        return [line.split("] ", 1)[1] for line in self.session.lines()]


# The room tracking helpers of the machine.
class TrackingTest(MachineCase):
    # The machine knows its stage by id, or takes the one it is given, and its log lines carry the stage.
    def test_start_and_log(self):
        self.assertIs(self.machine.stage, STAGE)
        self.assertEqual(side_story_machine.SideStoryMachine(self.session, 10, {"floors": []}).stage, {"floors": []})
        self.machine.log("hello")
        self.assertEqual(self.session.lines(), ["[ss 10] hello"])

    # Floors and rooms are found by map and room number, and a missing one is none.
    def test_floor_and_room(self):
        self.assertEqual(self.machine._floor(200)["floor_idx"], 2)
        self.assertIsNone(self.machine._floor(300))
        self.assertEqual(self.machine._room(100, 2)["room_id"], 12)
        self.assertIsNone(self.machine._room(100, 77))
        self.assertIsNone(self.machine._room(300, 1))
        self.assertTrue(self.machine._is_last_floor(STAGE["floors"][1]))
        self.assertFalse(self.machine._is_last_floor(STAGE["floors"][0]))

    # The current room is the floor, the room and the key of where the player stands, and none for a room the stage lacks.
    def test_current_room(self):
        floor, room, key = self.machine._cur()
        self.assertEqual((floor["map_id"], room["room_id"], key), (100, 11, (100, 1)))
        self.go(100, 77)
        self.assertIsNone(self.machine._cur()[1])
        self.go(300, 1)
        self.assertEqual(self.machine._cur()[0:2], (None, None))

    # Moving to a room forgets the doors made, the waves killed and whether the fight ended, unless the room was cleared.
    def test_move_to(self):
        self.machine.cleared.add((100, 2))
        self.machine._move_to(100, 2)
        self.assertEqual((self.session.current_floor_id, self.session.current_room_num), (100, 2))
        self.assertEqual((self.session._tp_points_created, self.session._tp_points_to_reveal, self.session.wave_kill_count), (set(), [], 0))
        self.assertTrue(self.session.fight_end_seen)
        self.machine._move_to(100, 1)
        self.assertFalse(self.session.fight_end_seen)

    # The exit directions are the doors of the room and its end door, which the last floor lacks.
    def test_exit_dirs(self):
        floors = STAGE["floors"]
        self.assertEqual(self.machine._exit_dirs(floors[0], floors[0]["rooms"]["2"]), [2, 4, 3])
        self.assertEqual(self.machine._exit_dirs(floors[1], floors[1]["rooms"]["1"]), [])

    # A maze room is its own origin, and a room of a maze names it.
    # A maze is unsolved until it is done, and never so for its punishment room.
    def test_maze_state(self):
        floor = STAGE["floors"][0]
        self.assertEqual(self.machine._maze_origin((100, 3), floor["rooms"]["3"]), 3)
        self.assertEqual(self.machine._maze_origin((100, 91), floor["rooms"]["91"]), 5)
        self.assertIsNone(self.machine._maze_origin((100, 1), floor["rooms"]["1"]))
        self.assertTrue(self.machine._maze_unsolved(floor, floor["rooms"]["3"], (100, 3)))
        self.assertFalse(self.machine._maze_unsolved(floor, floor["rooms"]["99"], (100, 99)))
        self.assertFalse(self.machine._maze_unsolved(floor, floor["rooms"]["1"], (100, 1)))
        self.machine.maze_done.add((100, 3))
        self.assertFalse(self.machine._maze_unsolved(floor, floor["rooms"]["3"], (100, 3)))

    # Going back to a cleared room is refused only in stages that forbid it: those listed, and hard stages on a chain floor.
    def test_backtrack(self):
        floor = STAGE["floors"][0]
        room = floor["rooms"]["2"]
        self.machine.cleared.add((100, 1))
        self.assertTrue(self.machine._is_backtrack(floor, room, 2))
        self.assertFalse(self.machine._is_backtrack(floor, room, 4))
        self.assertFalse(self.machine._is_backtrack(floor, floor["rooms"]["99"], 1))
        self.chain.floor_is_chain = lambda fl: False
        self.assertFalse(self.machine._is_backtrack(floor, room, 2))
        self.assertTrue(side_story_machine.SideStoryMachine(self.session, 11)._is_backtrack(floor, room, 2) is False)
        other = side_story_machine.SideStoryMachine(self.session, 11)
        other.cleared.add((100, 1))
        self.assertTrue(other._is_backtrack(floor, room, 2))

    # The client room of a maze step is its origin, and any other room is itself.
    def test_client_room(self):
        floor = STAGE["floors"][0]
        self.assertEqual(self.machine._client_room(floor, 91), 5)
        self.assertEqual(self.machine._client_room(floor, 2), 2)
        self.assertEqual(self.machine._client_room(floor, 77), 77)


# The doors and the scene ready of the machine.
class DoorsTest(MachineCase):
    # An unsolved maze shows its four waypoints and nothing else.
    def test_open_exits_maze(self):
        floor = STAGE["floors"][0]
        self.machine._open_exits(floor, floor["rooms"]["3"], (100, 3))
        self.assertEqual(self.session.pushed, [("tp", f"tp{d}", d) for d in (1, 2, 3, 4)])

    # A door the room's own script opens is held back until it does, and then it is made.
    def test_open_exits_gated(self):
        floor = STAGE["floors"][0]
        self.machine._open_exits(floor, floor["rooms"]["2"], (100, 2))
        self.assertEqual(self.session.pushed, [("hide", 2), ("tp", "tp4", 4), ("tp", "tp3", 3)])
        self.assertTrue(any("exit tp2 of room 2 withheld: its own script opens it" in line for line in self.lines()))
        self.session.pushed.clear()
        self.session._appoint_tp_dirs_opened = {(100, 2): {2: "tp2"}}
        self.machine._open_exits(floor, floor["rooms"]["2"], (100, 2))
        self.assertEqual(self.session.pushed, [("tp", "tp2", 2), ("tp", "tp4", 4), ("tp", "tp3", 3)])

    # A door back to a cleared room is not made in a stage that forbids it, and is made in one that does not.
    def test_open_exits_backtrack(self):
        floor = STAGE["floors"][0]
        self.session._appoint_tp_dirs_opened = {(100, 2): {2: "tp2"}}
        self.machine.cleared.add((100, 1))
        self.machine._open_exits(floor, floor["rooms"]["2"], (100, 2))
        self.assertEqual(self.session.pushed, [("tp", "tp4", 4), ("tp", "tp3", 3)])
        self.assertTrue(any("exit tp2 of room 2 not created: it leads back to an already cleared room" in line for line in self.lines()))
        self.session.pushed.clear()
        self.chain.floor_is_chain = lambda fl: False
        self.machine._open_exits(floor, floor["rooms"]["2"], (100, 2))
        self.assertEqual(self.session.pushed, [("tp", "tp2", 2), ("tp", "tp4", 4), ("tp", "tp3", 3)])

    # Scene ready in a room the stage lacks is only logged, and a fresh room is logged.
    # A cleared room gets its passed state and exits back.
    def test_scene_ready(self):
        self.go(100, 77)
        self.machine.on_scene_ready()
        self.assertIn("scene_ready in an unknown room (floor 100, room_num 77)", self.lines()[-1])
        self.go(100, 1)
        self.machine.on_scene_ready()
        self.assertIn("room 1 (id 11, floor 1/2) fresh", self.lines()[-1])
        self.assertEqual(self.session.pushed, [])
        self.machine.cleared.add((100, 1))
        self.machine.on_scene_ready()
        self.assertTrue(self.session.fight_end_seen)
        self.assertEqual(self.session.pushed, [("pass", 1), ("tp", "tp1", 1)])
        self.assertIn("room 1 (id 11) already cleared this run", self.lines()[-1])


# The door crossings the machine judges.
class JudgeTest(MachineCase):
    # A crossing needs a door area name; any other area is not the machine's.
    def test_not_a_door(self):
        self.assertFalse(self.machine.on_judge_tp("area"))
        self.assertFalse(self.machine.on_judge_tp(5))

    # A crossing while a transition runs is ignored, and one that has run too long clears the guard and goes on.
    def test_in_flight(self):
        self.session._tp_transition_in_flight = True
        self.session._tp_transition_in_flight_since = None
        self.assertTrue(self.machine.on_judge_tp("tp1"))
        self.assertIn("judge_tp tp1: ignored, a transition is already in flight", self.lines()[-1])
        self.session._tp_transition_in_flight_since = 0.0
        self.session.fight_end_seen = True
        with mock.patch("time.time", return_value=100.0):
            self.assertTrue(self.machine.on_judge_tp("tp1"))
        self.assertTrue(any("in-flight guard set 100s with no scene_ready -- self-clearing" in line for line in self.lines()))
        self.assertEqual((self.session.current_room_num, self.session._tp_transition_in_flight), (2, False))
        self.assertEqual(self.session.pushed, [("tp", "tp1", 1), "arm"])

    # A crossing in a room the stage lacks, through a door the room has not, or through a locked one, is ignored.
    def test_refused_doors(self):
        self.go(100, 77)
        self.assertTrue(self.machine.on_judge_tp("tp1"))
        self.assertIn("unknown current room (floor 100, room_num 77) -- ignored", self.lines()[-1])
        self.go(100, 1)
        self.session.fight_end_seen = True
        self.assertTrue(self.machine.on_judge_tp("tp3"))
        self.assertIn("room 1 has no exit in direction 3 -- ignored (a decoy trigger area)", self.lines()[-1])
        self.go(100, 2)
        self.assertTrue(self.machine.on_judge_tp("tp4"))
        self.assertIn("connection to room 6 is locked in the client data -- ignored", self.lines()[-1])
        self.machine.cleared.add((100, 1))
        other = side_story_machine.SideStoryMachine(self.session, 11)
        other.cleared.add((100, 1))
        self.assertTrue(other.on_judge_tp("tp2"))
        self.assertIn("leads back to cleared room 1 -- ignored (no backtracking in this stage)", self.lines()[-1])
        self.assertEqual(self.session.pushed, [])

    # A door of a room whose fight has not ended is refused, because the client would reject the entry.
    def test_before_fight_end(self):
        self.assertTrue(self.machine.on_judge_tp("tp1"))
        self.assertIn("room 1 has not reported its fight_end", self.lines()[-1])
        self.gate_pushes = self.session.gate.fight_link.push_tp_room.call_count
        self.assertEqual(self.gate_pushes, 0)

    # A door that is taken tells the gate, arms the transition and moves the player to the room beyond.
    def test_door_taken(self):
        self.session.fight_end_seen = True
        self.assertTrue(self.machine.on_judge_tp("tp1"))
        self.session.gate.fight_link.push_tp_room.assert_called_once_with({"tower_id": 7, "floor_idx": 1, "room_num": 1, "src_tp_dir": 1})
        self.assertEqual(self.session.pushed, [("tp", "tp1", 1), "arm"])
        self.assertEqual((self.session.current_floor_id, self.session.current_room_num), (100, 2))
        self.assertTrue(any("judge_tp tp1: pushed gs2c_tp_room (floor_idx 1, room_num 1, src_tp_dir 1) -> floor 100 room_num 2" in line
                            for line in self.lines()))

    # Without a live gate session the move still happens and the lost push is logged.
    def test_door_taken_without_gate(self):
        self.session.fight_end_seen = True
        self.session.gate = None
        self.assertTrue(self.machine.on_judge_tp("tp1"))
        self.assertIn("WARNING: judge_tp tp1: no live gate session, gs2c_tp_room DROPPED", self.lines()[-1])
        self.assertEqual(self.session.current_room_num, 2)

    # The end door leads to the next floor's start room, and on the last floor there is nothing to enter.
    def test_end_door(self):
        self.go(100, 2)
        self.session.fight_end_seen = True
        self.assertTrue(self.machine.on_judge_tp("tp3"))
        self.assertEqual((self.session.current_floor_id, self.session.current_room_num), (200, 1))
        self.go(200, 1)
        self.assertTrue(self.machine.on_judge_tp("tp3"))
        self.assertIn("the last floor's end exit -- nothing to enter", self.lines()[-1])
        self.assertEqual((self.session.current_floor_id, self.session.current_room_num), (200, 1))

    # An unsolved maze room hands the crossing to its pick.
    def test_maze_crossing(self):
        self.go(100, 3)
        self.session.fight_end_seen = True
        with mock.patch.object(self.machine, "_maze_pick", return_value="picked") as pick:
            self.assertEqual(self.machine.on_judge_tp("tp2"), "picked")
        pick.assert_called_once_with(STAGE["floors"][0], STAGE["floors"][0]["rooms"]["3"], (100, 3), "tp2", 2)

    # The way out of a punishment room of a group maze goes back to the step that failed, and a plain one is sent to its exit.
    def test_punishment_exit(self):
        self.go(100, 98)
        self.session.fight_end_seen = True
        self.machine.maze_failed_idx = 1
        self.machine.cleared.add((100, 91))
        self.assertTrue(self.machine.on_judge_tp("tp1"))
        self.assertEqual((self.session.current_floor_id, self.session.current_room_num), (100, 91))
        self.assertNotIn((100, 91), self.machine.cleared)
        self.assertFalse(self.machine.ambush)
        pushed = self.session.gate.fight_link.push_room_info.call_args.args[0]
        self.assertEqual((pushed["room_num"], pushed["room_id"], pushed["room_tp_open"]), (5, 115, True))
        self.go(100, 99)
        self.session.fight_end_seen = True
        self.session._tp_transition_in_flight = False
        self.assertTrue(self.machine.on_judge_tp("tp1"))
        self.assertEqual(self.session.current_room_num, 3)


# The maze picks of the machine.
class MazeTest(MachineCase):
    # Starts in the maze room 3 with its fight ended.
    def setUp(self):
        super().setUp()
        self.go(100, 3)
        self.session.fight_end_seen = True
        self.floor = STAGE["floors"][0]
        self.room = self.floor["rooms"]["3"]

    # The maze counts on the evacuate line, or on the explore line when a limit is given, and a failing push is logged.
    def test_maze_data(self):
        self.machine.maze_cnt = 2
        self.machine._push_maze_data()
        self.machine._push_maze_data(explore_limit=5)
        self.assertEqual(self.session.first("gs2c_update_maze_data"),
                         {"evacuate_cnt": 2, "explore_cnt": 0, "evacuate_cnt_limit": 3, "explore_cnt_limit": 0})
        self.assertEqual([body for kind, body in self.session.events if kind == "gs2c_update_maze_data"][1],
                         {"evacuate_cnt": 0, "explore_cnt": 2, "evacuate_cnt_limit": 0, "explore_cnt_limit": 5})
        self.session.push = mock.Mock(side_effect=RuntimeError("push"))
        self.machine._push_maze_data()
        self.assertIn("update_maze_data push failed: push", self.lines()[-1])

    # A pick in a maze room before its fight ended, or while a transition runs, is ignored.
    def test_pick_refused(self):
        self.session.fight_end_seen = False
        self.assertTrue(self.machine._maze_pick(self.floor, self.room, (100, 3), "tp2", 2))
        self.assertIn("maze room 3 not entered yet (no fight_end) -- ignored", self.lines()[-1])
        self.session.fight_end_seen = True
        self.session._tp_transition_in_flight = True
        self.assertTrue(self.machine._maze_pick(self.floor, self.room, (100, 3), "tp2", 2))
        self.assertEqual(self.machine.maze_cnt, 0)

    # A right pick counts and loops the room, and the last one solves the maze and moves on to the room beyond.
    def test_right_picks(self):
        with mock.patch.object(side_story_machine.random, "choice", return_value=1):
            self.assertTrue(self.machine._maze_pick(self.floor, self.room, (100, 3), "tp2", 2))
        self.assertEqual(self.machine.maze_cnt, 1)
        self.assertTrue(self.session.fight_end_seen)
        self.assertEqual((self.session.current_room_num, self.session.pushed), (3, ["arm"]))
        self.session.gate.fight_link.push_tp_room.assert_called_once_with({"tower_id": 7, "floor_idx": 1, "room_num": 3, "src_tp_dir": 1})
        self.machine.maze_cnt = 2
        self.machine._maze_pick(self.floor, self.room, (100, 3), "tp2", 2)
        self.assertIn((100, 3), self.machine.maze_done)
        self.assertEqual(self.session.current_room_num, 4)
        self.assertTrue(any("maze SOLVED -- through src dir 3 to room 4" in line for line in self.lines()))

    # A wrong pick resets the count, wipes the punishment room's saved state and sends the player to it.
    def test_wrong_pick(self):
        self.machine.maze_cnt = 2
        self.machine.cleared.add((100, 99))
        self.assertTrue(self.machine._maze_pick(self.floor, self.room, (100, 3), "tp1", 1))
        self.assertEqual((self.machine.maze_cnt, self.machine.ambush, self.session.current_room_num), (0, True, 99))
        self.assertNotIn((100, 99), self.machine.cleared)
        self.state_store.forget_room_scene_vars.assert_called_once_with("a", 100, 99)
        self.session.gate.fight_link.push_tp_room.assert_called_once_with({"tower_id": 7, "floor_idx": 1, "room_num": 3, "src_tp_dir": 2})
        self.assertEqual(self.session.gate.fight_link.push_room_info.call_args.args[0]["room_id"], 19)

    # A failing wipe of the punishment room is logged, and the player is still sent there.
    def test_wrong_pick_wipe_fails(self):
        self.state_store.forget_room_scene_vars.side_effect = RuntimeError("wipe")
        self.machine._maze_pick(self.floor, self.room, (100, 3), "tp1", 1)
        self.assertTrue(any("ambush room state wipe failed: wipe" in line for line in self.lines()))
        self.assertEqual(self.session.current_room_num, 99)

    # A group maze checks the pick against its step: a right pick goes on to the next step's room, the last solves the maze.
    def test_group_picks(self):
        self.go(100, 5)
        room = self.floor["rooms"]["5"]
        self.machine.cleared.add((100, 91))
        self.assertTrue(self.machine._maze_pick(self.floor, room, (100, 5), "tp2", 2))
        self.assertEqual((self.machine.maze_cnt, self.session.current_room_num), (1, 91))
        self.assertNotIn((100, 91), self.machine.cleared)
        self.session.gate.fight_link.push_tp_room.assert_called_once_with({"tower_id": 7, "floor_idx": 1, "room_num": 5, "src_tp_dir": 1})
        self.assertEqual([body for kind, body in self.session.events if kind == "gs2c_update_maze_data"],
                         [{"evacuate_cnt": 0, "explore_cnt": 1, "evacuate_cnt_limit": 0, "explore_cnt_limit": 2}])
        self.session._tp_transition_in_flight = False
        self.session.fight_end_seen = True
        self.machine._maze_pick(self.floor, self.floor["rooms"]["91"], (100, 91), "tp3", 3)
        self.assertIn((100, 5), self.machine.maze_done)
        self.assertEqual(self.session.current_room_num, 4)

    # A wrong pick in a group maze remembers the step and sends the player to the punishment room, whose exit returns to the maze.
    def test_group_wrong_pick(self):
        self.go(100, 5)
        self.assertTrue(self.machine._maze_pick(self.floor, self.floor["rooms"]["5"], (100, 5), "tp1", 1))
        self.assertEqual((self.machine.maze_failed_idx, self.machine.ambush, self.session.current_room_num), (0, True, 98))
        self.session.gate.fight_link.push_tp_room.assert_called_once_with({"tower_id": 7, "floor_idx": 1, "room_num": 5, "src_tp_dir": 1})
        self.assertTrue(any("maze (group) WRONG pick tp1 on step 1/2" in line for line in self.lines()))
        self.state_store.forget_room_scene_vars.side_effect = RuntimeError("wipe")
        self.machine._maze_pick_group(self.floor, self.floor["rooms"]["5"], (100, 5), "tp1", 1)
        self.assertTrue(any("punishment room state wipe failed: wipe" in line for line in self.lines()))


# The moves the game reports and the fight end.
class ReportsTest(MachineCase):
    # A move to a room of the stage is followed, with the room kept for a maze step, and one the stage lacks is logged.
    def test_tp_next_room(self):
        self.machine.on_tp_next_room({"floor_idx": 1, "room_num": 2})
        self.assertEqual(self.session.current_room_num, 2)
        self.assertNotIn((100, 2), self.machine.cleared)
        self.machine.on_tp_next_room({"floor_idx": 1, "room_num": 1}, by_map=True)
        self.assertIn((100, 1), self.machine.cleared)
        self.assertTrue(self.session.fight_end_seen)
        self.assertIn("(map panel): now in floor 1 room_num 1 (id 11), cleared before: True", self.lines()[-1])
        self.machine.on_tp_next_room({"floor_idx": 9, "room_num": 1})
        self.assertIn("floor_idx=9 room_num=1: not on this stage's data -- tracking unchanged", self.lines()[-1])
        self.go(100, 91)
        self.machine.on_tp_next_room({"floor_idx": 1, "room_num": 5})
        self.assertEqual(self.session.current_room_num, 91)

    # A lost fight is answered as lost, with no clear recorded.
    def test_fight_end_loss(self):
        self.session._indep_fight_start_time = 5.0
        self.machine.on_fight_end({"pack_args": [False]})
        self.assertEqual(self.session.first("gs2c_fight_end"), {"is_win": False})
        self.assertIsNone(self.session._indep_fight_start_time)
        self.assertEqual(self.machine.cleared, set())
        self.session.push = mock.Mock(side_effect=RuntimeError("push"))
        self.machine.on_fight_end({"pack_args": [False]})
        self.assertIn("loss push failed: push", self.lines()[-1])

    # A won fight clears the room and opens its exits, and one in a room the stage lacks is only answered.
    def test_fight_end_room(self):
        self.machine.on_fight_end({"pack_args": [True]})
        self.assertEqual((self.machine.cleared, self.session.fight_end_seen), ({(100, 1)}, True))
        self.assertEqual(self.session.first("gs2c_fight_end"), {"is_win": True})
        self.assertEqual(self.session.pushed, [("tp", "tp1", 1)])
        self.assertIn("fight_end in room 1 (id 11): room cleared", self.lines()[-1])
        self.go(100, 77)
        self.machine.on_fight_end({"pack_args": None})
        self.assertIn("fight_end in an unknown room (floor 100, room_num 77) -- answering gs2c_fight_end only", self.lines()[-1])

    # The end room of the last floor records the stage as cleared once, with its damage, blows and progress.
    def test_fight_end_stage_cleared(self):
        self.go(200, 1)
        self.session._indep_fight_start_time = 100.0
        with mock.patch("time.time", return_value=130.0):
            self.machine.on_fight_end({"pack_args": [True]})
        self.session.gate.stage_results.own_stage_ended.assert_called_once_with(
            10, True, elapsed_seconds=30.0, damage_record="damage", died_hero_count=1, blow_count=4, condition_progress={9: 1})
        self.assertTrue(self.machine.stage_done)
        self.assertIsNone(self.session._indep_fight_start_time)
        self.assertIn("STAGE CLEARED (elapsed 30.0)", self.lines()[-1])
        self.machine.on_fight_end({"pack_args": [True]})
        self.session.gate.stage_results.own_stage_ended.assert_called_once()
        self.assertIn("room cleared (stage already recorded)", self.lines()[-1])

    # A failing stage record is logged and the fight end goes on.
    def test_fight_end_stage_record_fails(self):
        self.go(200, 1)
        self.session.gate.stage_results.own_stage_ended.side_effect = RuntimeError("record")
        self.machine.on_fight_end({"pack_args": [True]})
        self.assertTrue(any("stage-clear bookkeeping failed (fight_end handling still proceeds): record" in line for line in self.lines()))
        self.assertEqual(self.session.first("gs2c_fight_end"), {"is_win": True})


# The battle tasks of the machine.
class TasksTest(MachineCase):
    # The group of a task is found with its tasks, and an unknown task has none.
    def test_group_of(self):
        gid, tasks, cfg = self.machine._group_of(52)
        self.assertEqual((gid, len(tasks), cfg["id"]), ("5", 2, 52))
        self.assertEqual(self.machine._group_of(99), (None, None, None))

    # Accepting a group receives its first task, marks it for the player, and a second accept or an unknown group does nothing.
    def test_accept_group(self):
        self.machine.on_task_call("accept_task_group", {"pack_args": ["5"]})
        self.assertEqual(self.machine.tasks[51], {"state": 2, "progress": {1: 0}, "marked": True})
        self.assertEqual(self.machine.track_task_id, 51)
        self.assertEqual(self.session.sent(), ["gs2c_battle_task_info", "gs2c_update_mark_task"])
        self.assertEqual(self.session.first("gs2c_update_mark_task"), {"task_id": 51})
        self.assertEqual(self.session.first("gs2c_battle_task_info")["task"],
                         {"id": 51, "state": 2, "dur_value": 0, "progress": [{"id": 1, "progress": 0}]})
        self.machine.on_task_call("accept_task_group", {"pack_args": ["5"]})
        self.assertIn("accept_task_group(5): already accepted this run", self.lines()[-1])
        self.machine.on_task_call("accept_task_group", {"pack_args": ["77"]})
        self.assertIn("accept_task_group(77): not a group of this stage's scripts -- ignored", self.lines()[-1])

    # A condition update counts for the tasks that name it.
    # A task that reaches its value completes, and the task after it is received.
    def test_condition_updates(self):
        self.machine.on_task_call("accept_task_group", {"pack_args": ["5"]})
        self.machine.on_task_call("battle_condition_update", {"pack_args": [1, 1]})
        self.assertEqual(self.machine.tasks[51]["progress"][1], 1)
        self.assertIn("battle_condition_update(1, +1): task 51 progress 1/2", self.lines()[-1])
        self.machine.on_task_call("battle_condition_update", {"pack_args": [1, None]})
        self.assertEqual((self.machine.tasks[51]["state"], self.machine.tasks[52]["state"]), (3, 2))
        self.assertTrue(any("battle task 51 COMPLETE" in line for line in self.lines()))
        self.machine.on_task_call("battle_condition_update", {"pack_args": [9, 1]})
        self.assertIn("no active task names this condition (counted for a task received later)", self.lines()[-1])
        self.machine.on_task_call("battle_condition_update", {"pack_args": [None, 1]})
        self.assertIn("battle_condition_update: unusable args", self.lines()[-1])

    # A counted condition is credited to a task received later, and the script may complete a task that was never received.
    def test_counted_and_completed_by_script(self):
        self.machine.on_task_call("battle_condition_update", {"pack_args": [1, 2]})
        self.machine.on_task_call("accept_task_group", {"pack_args": ["5"]})
        self.assertEqual((self.machine.tasks[51]["state"], self.machine.tasks[52]["state"]), (3, 2))
        other = side_story_machine.SideStoryMachine(self.session, 10)
        other.on_task_call("complete_task", {"pack_args": [51]})
        self.assertTrue(any("the script completes a task that was never received -- completing it anyway" in line for line in self.lines()))
        self.assertEqual(other.tasks[51]["state"], 3)
        other.on_task_call("complete_task", {"pack_args": [51]})
        other.on_task_call("complete_task", {"pack_args": [99]})
        self.assertIn("complete_task(99): not a task of this stage's groups -- ignored", self.lines()[-1])

    # The task list is sent again with each task's progress and the one tracked, and a task the stage lacks is left out.
    def test_task_list(self):
        self.machine.on_task_call("accept_task_group", {"pack_args": ["5"]})
        self.machine.tasks[99] = {"state": 2, "progress": {}}
        self.machine.push_task_list()
        self.assertEqual(self.session.events[-2][1], {"task_list": [{"id": 51, "state": 2, "dur_value": 0, "progress": [{"id": 1, "progress": 0}]}],
                                                      "mark_task": 51})
        self.assertIn("battle task list re-synced to the client: [(51, 2)], tracking 51", self.lines()[-1])

    # A task with no conditions is never done by progress.
    def test_task_done(self):
        self.machine.tasks[52] = {"state": 2, "progress": {}}
        self.assertFalse(self.machine._task_done(52, {"conds": []}))


# The NPCs of the machine.
class NpcTest(MachineCase):
    # The God NPC is the default one, unless the stage has a tower character, and a drop is the compendium's fixed one.
    def test_god_and_drop(self):
        self.assertEqual(self.machine.god_npc_id(), 500)
        self.assertEqual(self.machine.drop_item_for(71), 700)
        other = side_story_machine.SideStoryMachine(self.session, 10, dict(STAGE, tower_char_id=5))
        self.assertIsNone(other.god_npc_id())

    # A choice NPC runs the option picked and keeps or ends the choice as the option says, and no option runs nothing.
    def test_choice_npc(self):
        self.machine.on_npc_interact(61, [{"option_index": 1}])
        self.assertEqual(self.session.first("gs2c_call_scene"), {"method": "on_npc_choose", "pack_args": (1, "choice.lua")})
        self.assertEqual(self.session._choose_retained, {61})
        self.assertTrue(any("option 1 keeps the NPC choosable" in line for line in self.lines()))
        self.machine.on_npc_interact(61, [{"option_index": 2}])
        self.assertEqual(self.session._choose_retained, set())
        self.assertTrue(any("option 2 ends the choice" in line for line in self.lines()))
        self.machine.on_npc_interact(61, [{}])
        self.assertTrue(any("interact without an option_index" in line for line in self.lines()))

    # A collectible NPC grants its compendium entry once, tells whether it was new, and drops with no entry grant nothing.
    def test_collectible_npc(self):
        self.session.gate.archive.grant_collection.return_value = True
        self.machine.on_npc_interact(71, [{"action": 2}])
        self.session.gate.archive.grant_collection.assert_called_once_with(8)
        self.assertTrue(any("collectible NPC 71 -> battle item 700 -> compendium entry 8 (new)" in line for line in self.lines()))
        self.machine.on_npc_interact(71, [{"action": 2}])
        self.session.gate.archive.grant_collection.assert_called_once()
        self.machine.on_npc_interact(72, [{"action": 2}])
        self.assertTrue(any("collectible NPC 72 drops battle item 701, which has no compendium entry -- nothing granted" in line
                            for line in self.lines()))
        self.machine.on_npc_interact(73, [{"action": 2}])

    # An interaction that only starts (action 1) grants nothing, and without a gate session the grant is dropped and logged.
    def test_collectible_start_and_no_gate(self):
        self.machine.on_npc_interact(71, [{"action": 1}])
        self.session.gate.archive.grant_collection.assert_not_called()
        self.session.gate = None
        self.machine.on_npc_interact(71, None)
        self.assertTrue(any("WARNING: collectible NPC 71 (compendium entry 8): no live gate session, grant DROPPED" in line
                            for line in self.lines()))


if __name__ == "__main__":
    unittest.main()
