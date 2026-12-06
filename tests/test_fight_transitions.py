# Tests of the room transitions of one fight (fight_transitions, fight_tp_points, fight_maze), with made-up rooms and mazes.

import types
import unittest
from unittest import mock

import support

# The made-up rooms: floor 10 holds rooms 1 to 3, where room 1 starts the floor, room 2 has two doors and room 3 ends it.
# Floor 11 follows.
ROOMS = {10: {1: {"logic_num": 101, "start_dir": 1, "end_dir": 0, "connections": {2: {"target_room_num": 2}}},
              2: {"logic_num": 102, "start_dir": 0, "end_dir": 0,
                  "connections": {1: {"target_room_num": 1}, 4: {"target_room_num": 3}}},
              3: {"logic_num": 103, "start_dir": 0, "end_dir": 3, "connections": {}}},
         11: {1: {"logic_num": 111, "start_dir": 2, "end_dir": 0, "connections": {}}}}
# The made-up room tables: floors 10 and 11, and room 102's data.
FIGHT_ROOMS = support.stub("features.fight_rooms.data", MAP_CONNECT=ROOMS, ROOM_EVENTS={
    102: {"expected_wave_kills": 3, "per_node_expected_wave_kills": {"30": 5}}})
# The made-up chapter 1 tables: floor 10 is followed by floor 11.
CH1 = support.stub("features.story_data.chapter1", NEXT_STORY_FLOOR={10: 11}, FLOOR_ORDER=[10, 11], TOWER_ID=7)
# The made-up chapter nodes: chapters 2 and 3 have no floors of their own here.
NODES = support.stub("features.chapter_nodes.data", CHAPTER2=mock.Mock(next_floor={}), CHAPTER3=mock.Mock(next_floor={20: 21}))
# The made-up room scripts: scene "S" has an exit variable and a monster area, and scene "G" gates door 4 on its fight end.
INDEX = support.stub("features.room_scripts.index", EXIT_VARIABLES={"S": ("v",)}, ONCE_MONSTER_AREAS={"S": True},
                     FIGHT_END_DOORS={"G": {4}})
# The made-up room script settings: no door is forced open.
SETTINGS = support.stub("features.room_scripts.data", FORCE_ALL_EXITS_OPEN=False)
# The made-up endless mode stage 900 with two floors.
BRUTE = support.stub("features.brute_force.data", STAGES={900: {"floors": [10, 11], "tower_id": 7}})
# The made-up maze tables.
MAZES = support.stub(
    "features.story_mazes.data", SLOT_ROOMS={1011: 99}, SCENES={(1011, 7): {"scene_id": 700, "loop": [2], "on_done": None}},
    slot_doors=lambda floor, room: ["door"], FINISH_DOORS={(1015, 3): 2}, STAGE_ON_FINISH={(1015, 3): 55},
    SELF_LOOP_DOORS={(1015, 3): [4]}, PUNISHMENT_ROOMS={(1015, 3): 8, (1011, 5): 6}, PUNISHMENT_DOORS={(1015, 3): 1},
    REPLAYED_ROOMS={(1015, 8)}, CHAPTER_2_ROOMS={13: {"room_id": 130}}, FLOOR_1015_ROOMS={3: {"room_id": 31, "connect": [(1, 1, 4)]}},
    PROGRESS_BANNERS={(1015, 3): "explore"}, DOORS={}, NATIVE_EXITS={}, CORRECT_DOORS=set(), PICK_ROOM_OF_PUNISHMENT=set())
# The made-up storage, which records the rooms it is told are cleared.
STATE = mock.Mock()
STATE.get_route_status.return_value = {}
# What the real modules are replaced with.
STUBS = {"features.fight_rooms.data": FIGHT_ROOMS, "features.story_data.chapter1": CH1, "features.chapter_nodes.data": NODES,
         "features.room_scripts.index": INDEX, "features.room_scripts.data": SETTINGS, "features.brute_force.data": BRUTE,
         "features.story_mazes.data": MAZES, "state_store": STATE, "core.seri": support.stub("core.seri", pack=lambda *args: args)}
# The modules of the transitions, which are forgotten around the import.
MODULES = ["features.fight_rooms.fight_transitions", "features.fight_rooms.fight_tp_points", "features.story_mazes.fight_maze"]
support.forget(*MODULES, *STUBS)
with mock.patch("builtins.print"):
    transitions = support.import_with("features.fight_rooms.fight_transitions", STUBS)    # the module under test
support.forget(*MODULES)


# A made-up fight session holding where the player is, with a gate session that records what it is told.
class FakeFight(support.RecordingPlayer):
    # Starts on floor 10, room 2, in a stage that is not endless mode, with nothing created yet.
    def __init__(self):
        super().__init__("a")
        self.scene_state = self    # the scene state, which here is the fake itself
        self.current_floor_id = 10    # the floor the player is on
        self.current_room_num = 2    # the room the player is in
        self.current_point_id = 1    # the stage
        self.fight_end_seen = True    # whether the room's fight ended
        self.wave_kill_count = 4    # the waves killed in the room
        self._tp_points_created = set()    # the doors created
        self._tp_points_to_reveal = []    # the doors waiting to glow
        self._tp_transition_in_flight = False    # whether a transition runs
        self._tp_transition_in_flight_since = None    # when it began
        self._cleared_rooms = set()    # the rooms cleared
        self._pending_maze_completion = None    # the maze room just completed
        self._maze_evacuate_cnt = 3    # the evacuate count
        self._maze_explore_cnt = 3    # the explore count
        self._maze_conceptual_room = None    # the maze room loaded into the slot
        self._maze_punishment_return = None    # where the punishment room returns to
        self._interacted_npc_ids = {(1015, 3, "x"), (1015, 4, "y")}    # the NPCs talked to
        self._room_func_npcs = {(1015, 3): ["n"]}    # the functional NPCs of rooms
        self._forever_vars = {}    # the variables kept across visits
        self.room_sync_vars = {}    # the scene variables by room
        self._replay_wave_kills = {}    # the waves killed by room
        self._ch2_node_id = None    # the chapter 2 node
        self._ch3_node_id = None    # the chapter 3 node
        self._ch3_no_backward_tp = None    # the transition chapter 3 must not take back
        self._appoint_tp_dirs_opened = {}    # the doors a scripted event opened
        self._infinite_floor_idx = 1    # the endless floor
        self._infinite_run_settled = False    # whether the endless run was settled
        self._infinite_run_start_time = None    # when it began
        self._infinite_fight_start_time = None    # when the floor began
        self._infinite_time_base = 0    # the time kept from before
        self.scene = None    # the scene the player is in
        self.scope = "ch1"    # the kind of run
        self.blocked = None    # the doors a side story machine blocks
        self.audited = []    # the audit events
        self.gate = mock.Mock()    # the gate session
        self.task_banner = mock.Mock()    # the battle task banner

    # The stage machine, which is this made-up session itself, as it answers the calls.
    @property
    def stage_machine(self):
        return self

    # The side story machine, which blocks the doors in `blocked` when that is set.
    def _ss_machine(self):
        if self.blocked is None:
            return None
        return types.SimpleNamespace(blocks_exit=lambda tp_dir: tp_dir in self.blocked)

    # The gate session.
    def _gate_session(self):
        return self.gate

    # The scene of a room, or the current one.
    def _current_scene_logic_id(self, floor_id=None, room_num=None):
        return self.scene

    # The run audit, which is this made-up session itself, as it records the audit calls.
    @property
    def run_audit(self):
        return self

    # The kind of run.
    def _audit_scope(self):
        return self.scope

    # Records an audit event.
    def _audit(self, kind, data=None, **fields):
        self.audited.append((kind, data or fields))

    # Sends a reply.
    def send_reply(self, name, session_id, body, proto_id):
        self.events.append(("reply", (name, body)))


# The transitions' behaviour.
class TransitionsTest(unittest.TestCase):
    # Starts transitions on a fresh fight and forgets what the storage recorded.
    def setUp(self):
        STATE.reset_mock()
        self.fight = FakeFight()
        self.moves = transitions.RoomTransitions(self.fight)

    # A door leads to the room it connects to, a floor's end door to the next floor's first room, and others to nothing.
    def test_resolve_target(self):
        self.assertEqual(self.moves._resolve_tp_target(4), (10, 3, 103))
        self.fight.current_room_num = 3
        self.assertEqual(self.moves._resolve_tp_target(3), (11, 1, 111))
        self.assertIsNone(self.moves._resolve_tp_target(1))
        self.fight.current_floor_id = 11
        self.fight.current_room_num = 1
        self.assertIsNone(self.moves._resolve_tp_target(1))
        self.fight.current_floor_id = None
        self.assertIsNone(self.moves._resolve_tp_target(1))

    # The end door of a chapter 3 floor leads to the floor chapter 3 gives.
    def test_resolve_target_chapter3(self):
        ROOMS[20] = {1: {"logic_num": 201, "start_dir": 0, "end_dir": 2, "connections": {}}}
        ROOMS[21] = {1: {"logic_num": 211, "start_dir": 1, "end_dir": 0, "connections": {}}}
        self.fight.current_floor_id, self.fight.current_room_num = 20, 1
        self.assertEqual(self.moves._resolve_tp_target(2), (21, 1, 211))

    # Arming a transition marks it in flight.
    def test_arm(self):
        self.moves._arm_tp_transition()
        self.assertTrue(self.fight._tp_transition_in_flight)
        self.assertIsNotNone(self.fight._tp_transition_in_flight_since)

    # A room with no exit variables has nothing unmet, and one with them lists those not set, or all while a real wave is missing.
    def test_gate_unmet(self):
        self.assertEqual(self.moves._room_tp_gate_unmet(10, 2), [])
        self.assertEqual(self.moves._room_tp_gate_unmet(None, 2), [])
        self.fight.scene = "S"
        self.assertEqual(self.moves._room_tp_gate_unmet(10, 2), ["v"])
        self.fight.room_sync_vars[(10, 2)] = {"v": True}
        self.assertEqual(self.moves._room_tp_gate_unmet(10, 2), ["v"])
        self.fight._replay_wave_kills[(10, 2)] = 3
        self.assertEqual(self.moves._room_tp_gate_unmet(10, 2), [])

    # The wave count comes from the room's data, from its chapter node when it has one, and is 1 without data.
    def test_expected_wave_kills(self):
        self.assertEqual(self.moves._room_expected_wave_kills(), 3)
        self.assertEqual(self.moves._room_expected_wave_kills(10, 1), 1)
        self.fight._ch3_node_id = 30
        self.assertEqual(self.moves._room_expected_wave_kills(), 5)
        self.fight._ch3_node_id = 31
        self.assertEqual(self.moves._room_expected_wave_kills(), 3)

    # The scene calls that report lock and pass status are sent as calls to the scene.
    def test_status_pushes(self):
        self.moves._push_room_pass_status(1)
        self.assertEqual(self.fight.first("gs2c_call_scene"), {"method": "room_pass_status", "pack_args": (1,)})
        self.moves._push_update_lock_info(1, 2, 0)
        self.assertEqual([body for kind, body in self.fight.events if kind == "gs2c_update_lock_info"],
                         [{"room_num": 1, "target_room_num": 2, "lock_status": 0}])

    # Unlocking the next room is answered with the same room, and the reply is skipped without a session id.
    def test_unlock_next_room(self):
        self.moves._on_unlock_next_room(mock.Mock(proto_id=1, session_id=2, body={"target_room_num": 6}))
        self.assertEqual(self.fight.first("reply"), ("c2gs_unlock_next_room", {"errcode": 0, "target_room_num": 6}))
        self.moves._on_unlock_next_room(mock.Mock(proto_id=1, session_id=None, body=None))
        self.assertEqual(len([kind for kind, _ in self.fight.events if kind == "reply"]), 1)

    # Doors are created once, each with a queued glow, and a side story machine can block one.
    def test_create_tp_point(self):
        self.moves._push_create_tp_point("tp2", 2)
        self.moves._push_create_tp_point("tp2", 2)
        self.assertEqual(self.fight.sent(), ["gs2c_call_scene"])
        self.assertEqual(self.fight._tp_points_to_reveal, [2])
        self.fight.blocked = {4}
        self.moves._push_create_tp_point("tp4", 4)
        self.assertNotIn("tp4", self.fight._tp_points_created)
        self.moves._push_create_tp_point("tp4", 4, scripted=True)
        self.assertIn("tp4", self.fight._tp_points_created)

    # Showing and hiding a glow are scene calls.
    def test_effects(self):
        self.moves._push_show_tp_point_effect(2)
        self.moves._push_hide_tp_point_effect(3)
        self.moves._push_navigator_effect("n", True, False)
        self.assertEqual([body["method"] for kind, body in self.fight.events if kind == "gs2c_call_scene"],
                         ["show_tp_point_effect", "hide_tp_point_effect", "create_navigator_effect"])

    # A room's doors are created from its connections once its fight is done, and not before.
    def test_create_room_doors(self):
        self.fight.fight_end_seen = False
        self.moves._push_create_room_tp_points()
        self.assertEqual(self.fight._tp_points_created, set())
        self.fight.fight_end_seen = True
        self.moves._push_create_room_tp_points()
        self.assertEqual(self.fight._tp_points_created, {"tp1", "tp4"})

    # Chapter 3 hides the door back to before the node's first room, and endless mode creates only its end door.
    def test_create_room_doors_special(self):
        self.fight._ch3_no_backward_tp = ((10, 2), 102)
        self.moves._push_create_room_tp_points()
        self.assertEqual(self.fight._tp_points_created, {"tp4"})
        self.fight._tp_points_created = set()
        self.fight._ch3_no_backward_tp = None
        self.fight.current_point_id = 900
        self.moves._push_create_room_tp_points()
        self.assertEqual(self.fight._tp_points_created, {"tp1"})

    # A door the room's scripted event has not opened is withheld, and opened once the event fired.
    def test_create_room_doors_gated(self):
        self.fight.scene = "G"
        INDEX.FIGHT_END_DOORS = {"G": {4}}
        self.moves._push_create_room_tp_points()
        self.assertEqual(self.fight._tp_points_created, {"tp1"})
        self.fight._appoint_tp_dirs_opened = {(10, 2): {4: True}}
        self.moves._push_create_room_tp_points()
        self.assertEqual(self.fight._tp_points_created, {"tp1", "tp4"})

    # The doors that were shown or hidden: the `tp_dir` of each scene call of the method `method`.
    def scene_dirs(self, method):
        return [body["pack_args"][0] for kind, body in self.fight.events if kind == "gs2c_call_scene" and body["method"] == method]

    # A maze room loaded into the slot offers its exit once its fight is done, and only that exit.
    def test_create_room_doors_conceptual_maze(self):
        self.fight.current_floor_id, self.fight.current_room_num = 1011, 99
        self.fight._maze_conceptual_room = 7
        self.fight.fight_end_seen = False
        scenes = {(1011, 7): {"scene_id": 700, "loop": [2], "on_done": ("room", 5, 3)}}
        with mock.patch.dict(MAZES.SCENES, scenes):
            self.moves._push_create_room_tp_points()
            self.assertIn("maze conceptual room 7 (floor=1011) fight not done yet", self.fight.lines()[-1])
            self.assertEqual(self.fight._tp_points_created, set())
            self.fight.fight_end_seen = True
            self.moves._push_create_room_tp_points()
        self.assertEqual(self.fight._tp_points_created, {"tp3"})
        self.assertEqual(self.scene_dirs("hide_tp_point_effect"), [1, 2, 4])
        scenes = {(1011, 7): {"scene_id": 700, "loop": [2], "on_done": ("swap", 6)}}
        with mock.patch.dict(MAZES.SCENES, scenes):
            self.moves._push_create_room_tp_points()
        self.assertEqual(self.fight._tp_points_created, {"tp3", "tp2"})

    # A native maze room offers its own exit once its fight is done, and hides the other doors.
    def test_create_room_doors_native_maze(self):
        self.fight.fight_end_seen = False
        with mock.patch.dict(MAZES.NATIVE_EXITS, {(10, 2): (3, 103, 4)}):
            self.moves._push_create_room_tp_points()
            self.assertIn("native maze room (10, 2) fight not done -- deferring exit-tp to fight_end", self.fight.lines()[-1])
            self.fight.fight_end_seen = True
            self.moves._push_create_room_tp_points()
        self.assertEqual(self.fight._tp_points_created, {"tp4"})
        self.assertEqual(self.scene_dirs("hide_tp_point_effect"), [1, 2, 3])

    # A maze room with waypoints creates the doors of the waypoints without waiting for its fight.
    def test_create_room_doors_waypoints(self):
        self.fight.fight_end_seen = False
        with mock.patch.dict(MAZES.DOORS, {(10, 2): [1, 3]}):
            self.moves._push_create_room_tp_points()
        self.assertEqual(self.fight._tp_points_created, {"tp1", "tp3"})

    # A room whose fight has not ended creates no doors and says so, unless every exit is forced open.
    # A missing floor or room does nothing.
    def test_create_room_doors_waits_for_the_fight(self):
        self.fight.fight_end_seen = False
        self.moves._push_create_room_tp_points()
        self.assertIn("hasn't reported its own real fight_end yet", self.fight.lines()[-1])
        self.assertEqual(self.fight._tp_points_created, set())
        with mock.patch.object(SETTINGS, "FORCE_ALL_EXITS_OPEN", True):
            self.moves._push_create_room_tp_points()
        self.assertEqual(self.fight._tp_points_created, {"tp1", "tp4"})
        self.fight._tp_points_created = set()
        self.fight.current_room_num = None
        self.moves._push_create_room_tp_points()
        self.fight.current_floor_id, self.fight.current_room_num = 12, 1
        self.moves._push_create_room_tp_points()
        self.assertEqual(self.fight._tp_points_created, set())

    # A door that the scene gates on its fight end is also opened when the account's route status says it was earned.
    def test_create_room_doors_gated_by_route_status(self):
        self.fight.scene = "G"
        STATE.get_route_status.return_value = {"10:2-3": True}
        self.addCleanup(setattr, STATE.get_route_status, "return_value", {})
        with mock.patch.dict(INDEX.FIGHT_END_DOORS, {"G": {4}}):
            self.moves._push_create_room_tp_points()
        self.assertEqual(self.fight._tp_points_created, {"tp1", "tp4"})
        self.assertEqual(self.scene_dirs("hide_tp_point_effect"), [])

    # A withheld door and a backward door are hidden and logged, and the punishment pick room hides the doors it does not have.
    def test_create_room_doors_hidden(self):
        self.fight.scene = "G"
        with mock.patch.dict(INDEX.FIGHT_END_DOORS, {"G": {4}}):
            self.moves._push_create_room_tp_points()
        self.assertEqual(self.scene_dirs("hide_tp_point_effect"), [4])
        self.assertIn("withholding FIGHT_END-gated exit dir 4 for room 2", "\n".join(self.fight.lines()))
        self.fight.scene = None
        self.fight._tp_points_created = set()
        self.fight._ch3_no_backward_tp = ((10, 2), 102)
        with mock.patch.dict(MAZES.PICK_ROOM_OF_PUNISHMENT, {(10, 2): (10, 1)}):
            self.moves._push_create_room_tp_points()
        self.assertIn("skipping BACKWARD exit dir 1 (-> room 1/logic 101 < node-first 102) for 2", "\n".join(self.fight.lines()))
        self.assertEqual(self.scene_dirs("hide_tp_point_effect"), [4, 1, 2, 3])

    # Endless mode advances only on its end door after the fight, reports the floor and moves the session to the next floor.
    def test_infinite_floor(self):
        self.fight.current_point_id = 900
        self.moves._handle_infinite_floor_tp(2)
        self.assertEqual(self.fight._infinite_floor_idx, 1)
        self.fight.fight_end_seen = False
        self.moves._handle_infinite_floor_tp(1)
        self.assertEqual(self.fight._infinite_floor_idx, 1)
        self.fight.fight_end_seen = True
        self.moves._handle_infinite_floor_tp(1)
        self.fight.gate.fight_link.push_tp_room.assert_called_once_with({"tower_id": 7, "floor_idx": 1, "room_num": 1, "src_tp_dir": 1})
        self.assertEqual((self.fight._infinite_floor_idx, self.fight.current_floor_id, self.fight.current_room_num), (2, 11, 1))
        self.assertFalse(self.fight.fight_end_seen)
        self.assertEqual(self.fight.wave_kill_count, 0)

    # On the last floor the run ends once, with its final progress.
    def test_infinite_last_floor(self):
        self.fight.current_point_id = 900
        self.fight._infinite_floor_idx = 2
        self.moves._handle_infinite_floor_tp(1)
        self.assertTrue(self.fight._infinite_run_settled)
        self.assertTrue(self.fight.gate.brute_force.floor_progress.call_args.kwargs["run_end"])
        self.moves._handle_infinite_floor_tp(1)
        self.fight.gate.brute_force.floor_progress.assert_called_once()

    # A stage that is not an endless mode stage, and a crossing while a transition already runs, are ignored.
    def test_infinite_floor_ignored(self):
        self.moves._handle_infinite_floor_tp(1)
        self.assertEqual(self.fight.lines(), [])
        self.fight.current_point_id = 900
        self.fight._tp_transition_in_flight = True
        self.moves._handle_infinite_floor_tp(1)
        self.assertIn("transition already in flight, ignoring dup", self.fight.lines()[-1])
        self.assertEqual(self.fight._infinite_floor_idx, 1)
        self.fight.gate.fight_link.push_tp_room.assert_not_called()

    # The floor's progress is reported with the run time, the kills and the seconds of the floor.
    def test_infinite_floor_progress(self):
        self.fight.current_point_id = 900
        self.fight._infinite_time_base = 10
        self.fight._infinite_run_start_time = 100
        self.fight._infinite_fight_start_time = 120
        with mock.patch("time.time", return_value=150):
            self.moves._handle_infinite_floor_tp(1)
        self.fight.gate.brute_force.floor_progress.assert_called_once_with(floor_idx=1, fight_time=60, floor_kills=4, floor_seconds=30)
        self.assertEqual(self.fight._infinite_fight_start_time, 150)

    # A floor change without a live gate session still happens and says the push was dropped; a failing report is logged.
    def test_infinite_floor_gate_problems(self):
        self.fight.current_point_id = 900
        self.fight.gate = None
        self.moves._handle_infinite_floor_tp(1)
        self.assertIn("WARNING: INFINITE floor advance -- no live gate session, gs2c_tp_room DROPPED", self.fight.lines()[-1])
        self.assertEqual(self.fight._infinite_floor_idx, 2)
        self.fight.gate = mock.Mock()
        self.fight.gate.brute_force.floor_progress.side_effect = RuntimeError("down")
        self.fight._infinite_floor_idx = 1
        self.fight.fight_end_seen = True
        self.fight._tp_transition_in_flight = False
        self.moves._handle_infinite_floor_tp(1)
        self.assertIn("INFINITE push_infinite_progress failed: down", self.fight.lines()[-1])
        self.assertEqual(self.fight._infinite_floor_idx, 2)

    # The last floor's final report that fails is logged and leaves the run unsettled; a run already settled is only logged.
    def test_infinite_last_floor_problems(self):
        self.fight.current_point_id = 900
        self.fight._infinite_floor_idx = 2
        self.fight.gate.brute_force.floor_progress.side_effect = RuntimeError("down")
        self.moves._handle_infinite_floor_tp(1)
        self.assertIn("INFINITE final push_infinite_progress failed: down", self.fight.lines()[-1])
        self.assertFalse(self.fight._infinite_run_settled)
        self.fight._infinite_run_settled = True
        self.moves._handle_infinite_floor_tp(1)
        self.assertIn("INFINITE judge_tp on FINAL floor 2/2 -- already settled by fight_end, ignoring", self.fight.lines()[-1])

    # The maze banner counts on the evacuate or explore line the room shows.
    def test_maze_banner(self):
        counts = transitions.RoomTransitions._maze_progress_push_kwargs
        self.assertEqual(counts(1015, 3, 2, 5), {"evacuate_cnt": 0, "evacuate_cnt_limit": 0, "explore_cnt": 2, "explore_cnt_limit": 5})
        self.assertEqual(counts(1015, 4, 2, 5), {"evacuate_cnt": 2, "evacuate_cnt_limit": 5, "explore_cnt": 0, "explore_cnt_limit": 0})
        self.moves._push_update_maze_data(1, 2, 3, 4)
        self.assertEqual(self.fight.first("gs2c_update_maze_data"),
                         {"evacuate_cnt": 1, "explore_cnt": 2, "evacuate_cnt_limit": 3, "explore_cnt_limit": 4})

    # The maze room the player is in is the one loaded into the slot room, or the current room.
    def test_maze_ref_room(self):
        self.assertEqual(self.moves._maze_ref_room_num(), 2)
        self.fight.current_floor_id, self.fight.current_room_num = 1011, 99
        self.fight._maze_conceptual_room = 7
        self.assertEqual(self.moves._maze_ref_room_num(), 7)

    # The punishment room's doors return to the maze room, or to room 5 when none is remembered.
    def test_punishment_doors(self):
        self.assertEqual(self.moves._f3_punishment_connect()[2]["target_room_num"], 5)
        self.fight._maze_punishment_return = 9
        self.assertEqual(self.moves._f3_punishment_connect()[2]["target_room_num"], 9)

    # A native maze room is sent with its exits open and its doors from the table; a missing one is only logged.
    def test_maze_room_open(self):
        self.moves._push_maze_room_open(1015, 3)
        room_info = self.fight.gate.fight_link.push_room_info.call_args.args[0]
        self.assertEqual((room_info["room_id"], room_info["room_tp_open"], room_info["maze_room_connect"]),
                         (31, True, [{"src_dir": 1, "target_dir": 1, "target_room_num": 4}]))
        self.moves._push_maze_room_open(1015, 99)
        self.fight.gate.fight_link.push_room_info.assert_called_once()

    # A conceptual room is loaded into the slot room and the player is sent there.
    def test_maze_enter_conceptual(self):
        self.moves._maze_enter_conceptual(1011, 7, 1)
        self.assertEqual((self.fight.current_floor_id, self.fight.current_room_num, self.fight._maze_conceptual_room), (1011, 99, 7))
        self.assertEqual(self.fight.gate.fight_link.push_room_info.call_args.args[0]["room_id"], 700)
        self.assertEqual(self.fight.gate.fight_link.push_tp_room.call_args.args[0]["src_tp_dir"], 2)
        self.assertTrue(self.fight._tp_transition_in_flight)

    # A self loop reloads the same room through one of its doors.
    def test_maze_reload(self):
        self.moves._maze_reload_self(1015, 3, 2)
        self.assertEqual(self.fight.gate.fight_link.push_tp_room.call_args.args[0],
                         {"tower_id": 7, "floor_idx": 2, "room_num": 3, "src_tp_dir": 4})

    # Advancing in a native maze moves the player and clears the room left; on floor 1011 the room is loaded into the slot.
    def test_maze_advance(self):
        self.moves._maze_advance_to_room(1015, 3, 4, 2, 1)
        self.assertEqual((self.fight.current_floor_id, self.fight.current_room_num), (1015, 4))
        self.assertIn((1015, 3), self.fight._cleared_rooms)
        STATE.mark_room_cleared.assert_called_once_with("a", 1015, 3)
        self.assertEqual(self.fight._maze_evacuate_cnt, 3)
        self.moves._maze_advance_to_room(1011, 3, 7, 2, 1)
        self.assertEqual(self.fight.current_room_num, 99)
        self.assertEqual(self.fight._maze_evacuate_cnt, 0)

    # A wrong pick sends the player to the punishment room and remembers where to return; a room with none configured only logs.
    def test_maze_punishment(self):
        self.moves._maze_send_to_punishment_room(1015, 3, 1)
        self.assertEqual((self.fight.current_floor_id, self.fight.current_room_num, self.fight._maze_punishment_return), (1015, 8, 3))
        self.assertEqual(self.fight._interacted_npc_ids, {(1015, 4, "y")})
        self.assertEqual(self.fight._room_func_npcs, {})
        self.moves._maze_send_to_punishment_room(1015, 99, 1)
        self.assertEqual(self.fight.current_room_num, 8)

    # A punishment room that is played again has its saved state wiped and a clean room pushed, so its ambush starts again.
    def test_punishment_room_replayed(self):
        STATE.forget_room_scene_vars.reset_mock()
        STATE.unmark_rooms_cleared.reset_mock()
        self.fight.room_sync_vars[(1015, 13)] = {"v": True}
        self.fight._forever_vars[(1015, 13)] = {"w": True}
        self.fight._cleared_rooms.add((1015, 13))
        with mock.patch.dict(MAZES.PUNISHMENT_ROOMS, {(1015, 5): 13}), mock.patch.dict(MAZES.PUNISHMENT_DOORS, {(1015, 5): 2}), \
                mock.patch.object(MAZES, "REPLAYED_ROOMS", {(1015, 13)}):
            self.moves._maze_send_to_punishment_room(1015, 5, 1)
        self.assertEqual((self.fight.room_sync_vars, self.fight._forever_vars), ({}, {}))
        self.assertNotIn((1015, 13), self.fight._cleared_rooms)
        self.assertFalse(self.fight.fight_end_seen)
        STATE.forget_room_scene_vars.assert_called_once_with("a", 1015, 13)
        STATE.unmark_rooms_cleared.assert_called_once_with("a", [(1015, 13)])
        room_info = self.fight.gate.fight_link.push_room_info.call_args.args[0]
        self.assertEqual((room_info["room_num"], room_info["room_id"], room_info["status"]), (13, 130, 0))
        self.assertEqual(self.fight.gate.fight_link.push_tp_room.call_args.args[0],
                         {"tower_id": 7, "floor_idx": 1, "room_num": 13, "src_tp_dir": 2})
        self.assertTrue(any("punishment room (1015, 13) -- wiped replay state + re-pushed clean RoomInfo" in line
                            for line in self.fight.lines()))

    # A store that fails to wipe the room is logged, and the player is still sent there.
    def test_punishment_room_wipe_fails(self):
        STATE.unmark_rooms_cleared.reset_mock()
        STATE.forget_room_scene_vars.side_effect = RuntimeError("wipe")
        self.addCleanup(setattr, STATE.forget_room_scene_vars, "side_effect", None)
        self.moves._maze_send_to_punishment_room(1015, 3, 1)
        self.assertTrue(any("punishment-room state wipe failed: wipe" in line for line in self.fight.lines()))
        STATE.unmark_rooms_cleared.assert_not_called()
        self.assertEqual(self.fight.current_room_num, 8)

    # A maze room with no punishment door only logs, and a conceptual floor loads its own punishment room.
    def test_punishment_without_door_and_conceptual(self):
        with mock.patch.dict(MAZES.PUNISHMENT_ROOMS, {(1015, 5): 13}):
            self.moves._maze_send_to_punishment_room(1015, 5, 1)
        self.assertTrue(any("no MAZE_PUNISHMENT_SRC_DIR for (floor_id=1015, room_num=5)" in line for line in self.fight.lines()))
        self.assertEqual((self.fight.current_floor_id, self.fight._maze_punishment_return), (10, None))
        with mock.patch.object(self.moves, "_maze_enter_conceptual") as enter:
            self.moves._maze_send_to_punishment_room(1011, 5, 1)
        enter.assert_called_once_with(1011, 6, 1)

    # Without a live gate session the player is still moved, and the lost push is logged.
    def test_punishment_without_gate(self):
        self.fight.gate = None
        self.moves._maze_send_to_punishment_room(1015, 3, 1)
        self.assertEqual(self.fight.current_room_num, 8)
        self.assertTrue(any("no live gate session, gs2c_tp_room to punishment room DROPPED (room_num=8)" in line
                            for line in self.fight.lines()))

    # Completing a maze room pushes the transition, enters the room beyond, clears the room left and moves the node on.
    def test_maze_complete(self):
        self.fight.current_floor_id, self.fight.current_room_num = 10, 3
        ROOMS[10][3]["connections"] = {2: {"target_room_num": 1}}
        MAZES.FINISH_DOORS[(10, 3)] = 2
        MAZES.STAGE_ON_FINISH[(10, 3)] = 55
        self.moves._execute_maze_complete_transition()
        self.fight.gate.fight_link.push_tp_room.assert_called_once_with({"tower_id": 7, "floor_idx": 1, "room_num": 3, "src_tp_dir": 2})
        self.assertEqual((self.fight.current_floor_id, self.fight.current_room_num), (10, 1))
        self.assertIn((10, 3), self.fight._cleared_rooms)
        self.assertEqual(self.fight._pending_maze_completion, (10, 3))
        self.fight.gate.moves.move_to.assert_called_once_with(55)
        self.fight.task_banner._advance_battle_task_if_needed.assert_called_once()
        ROOMS[10][3]["connections"] = {}


    # Without a live gate session the maze room is still left, and both lost pushes are logged.
    def test_maze_complete_without_gate(self):
        self.fight.current_floor_id, self.fight.current_room_num = 10, 3
        ROOMS[10][3]["connections"] = {2: {"target_room_num": 1}}
        with mock.patch.dict(MAZES.FINISH_DOORS, {(10, 3): 2}), mock.patch.dict(MAZES.STAGE_ON_FINISH, {(10, 3): 55}):
            self.fight.gate = None
            self.moves._execute_maze_complete_transition()
        ROOMS[10][3]["connections"] = {}
        lines = self.fight.lines()
        self.assertTrue(any("WARNING: maze-complete -- no live gate session, gs2c_tp_room DROPPED (floor_idx=1, room_num=3, src_tp_dir=2)"
                            in line for line in lines))
        self.assertTrue(any("WARNING: maze-complete -- no live gate session, node transition to node_id=55 DROPPED" in line
                            for line in lines))
        self.assertEqual((self.fight.current_floor_id, self.fight.current_room_num), (10, 1))
        self.assertEqual(self.fight._pending_maze_completion, (10, 3))

    # A door that leads nowhere is logged, and the room left is not marked cleared.
    def test_maze_complete_unresolved(self):
        self.fight.current_floor_id, self.fight.current_room_num = 10, 3
        with mock.patch.dict(MAZES.FINISH_DOORS, {(10, 3): 1}):
            self.moves._execute_maze_complete_transition()
        self.assertTrue(any("maze-complete -- _resolve_tp_target(1) unexpectedly failed to resolve from floor=10 room_num=3" in line
                            for line in self.fight.lines()))
        self.assertEqual((self.fight.current_floor_id, self.fight.current_room_num), (10, 3))
        self.assertNotIn((10, 3), self.fight._cleared_rooms)
        self.assertIsNone(self.fight._pending_maze_completion)
        self.fight.gate.fight_link.push_tp_room.assert_called_once()

if __name__ == "__main__":
    unittest.main()
