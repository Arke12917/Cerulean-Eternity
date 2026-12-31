# Tests of the door judgement, the room change and the fight end calls of a fight (features/fight_rooms/fight_judge_tp).

import sys
import types
import unittest
from unittest import mock

import support
from core.scene_router import STOP

# The made-up chapter 1 data: two floors in order, the tower's number and no node floors.
CH1 = support.stub("features.story_data.chapter1", FLOOR_ORDER=[100, 101], TOWER_ID=7, NODE_TO_FLOOR={})
# The made-up chapter 2 data: no floors, room 40 of floor 100 finishes later than its first fight end.
CH2 = support.stub("features.story_data.chapter2", PREMATURE_FINISH_ROOMS={9}, STORY=types.SimpleNamespace(
    map_connect={100: {1: {"logic_num": 9}, 2: {"logic_num": 10}}}, floor_order=[], node_floors={}))
# The made-up chapter 3 data: node 4 is followed by a gap that leads to the menu.
CH3 = support.stub("features.story_data.chapter3", STORY=types.SimpleNamespace(gap_after={4: True}, floor_order=[]))
# The made-up stage kinds: stage 11 is EX, 12 weekly, 13 independent, 14 a Trial of Prophecy stage and 15 a character trial.
ROUTES = support.stub("features.story_data.routes", EX={11}, WEEKLY={12}, INDEPENDENT={13}, TRIAL={14}, BUDDY_TRYOUT={15})
# The made-up maze tables: room 5 of floor 100 has right door tp1 and an advance to room 6; room 7 is a punishment room.
MAZES = support.stub(
    "features.story_mazes.data", CORRECT_DOORS={(100, 5): "tp1", (100, 8): "tp2"}, FIGHT_PICK_ROOMS=set(), PROGRESS_LIMITS={(100, 8): 3},
    LIBRARY_PICKS=5, PROGRESS_BANNERS={(100, 8)}, NEXT_ON_CORRECT={(100, 5): (6, 2)}, FINISH_DOORS={}, PUNISHMENT_ROOMS=set(),
    SCENES={(100, 8): {}}, WRONG_PICK_STORIES={(100, 5): 77}, NATIVE_EXITS={}, PICK_ROOM_OF_PUNISHMENT={(100, 20): (100, 19)},
    PUNISHMENT_COUNTS={}, STAGE_ON_FINISH={(100, 19): 321}, ADDED_ROOMS={(100, 30)})
# The made-up room data: floor 100 has rooms 1 to 3, room 1 connects to room 2 by door 1.
ROOMS = support.stub(
    "features.fight_rooms.data", FINISH_ENTER_ROOM=4, MAP_CONNECT={
        100: {1: {"logic_num": 9, "connections": {1: {"target_room_num": 2}}}, 2: {"logic_num": 10, "connections": {}}}, 101: {}})
# The made-up chapter node tables: room 2 of floor 100 settles node 3 when its fight ends, and door 1 of room 1 settles node 8.
NODES = support.stub(
    "features.chapter_nodes.data", CHAPTER2=types.SimpleNamespace(exit_on_fight_end={(100, 2): "c2"}),
    CHAPTER3=types.SimpleNamespace(exit_on_fight_end={(101, 1): "c3"}), NODE_EXIT_ON_FIGHT_END={(100, 3): {"node_id": 3}},
    NODE_SETTLE_ON_TP_NODE_IDS=set(), NODE_SETTLE_ON_TP={(100, 1, 1): {"chapter": "ch2", "node_id": 8}})
# The made-up material stage list: stage 21 is a material stage.
MATERIAL = support.stub("features.material_stages.data", STAGES={21})
# The made-up Brute Force data: stage 22 has two floors.
BRUTE = support.stub("features.brute_force.data", STAGES={22: {"floors": [1, 2]}})
# The made-up Tome of Fate data: stage 23 has one floor without cards.
TOME = support.stub("features.tome_of_fate.data", STAGES={23: {"floors": [1], "floor_cards": [[]]}})
# The made-up Tome fight data, which the curse ring clear reads.
TOME_FIGHT = support.stub("features.tome_of_fate.fight_data", CLEAR_LIGHT_DUST=1, CARD_ORNAMENTS={})
# The made-up Tome cards, which name the room of a card.
TOME_CARDS = support.stub("features.tome_of_fate.cards", room_id=lambda *args: 555)
# The made-up character tutorial data: stage 24 has two floors, maps 101 and 102.
TUTORIAL = support.stub("features.character_tutorial.data", STAGES={24: {"floors": [101, 102]}})
# The made-up boss stage list: stage 25 is a boss stage.
BOSS = support.stub("features.boss_challenge.data", STAGES={25})
# The made-up version event stage list: stage 26 is a version event stage.
STELLAR = support.stub("features.stellar_resonance.data", STAGES={26})
# The made-up Head Librarian stage list: stage 27 is a Head Librarian stage.
LIBRARIAN = support.stub("features.head_librarian.data", STAGES={27})
# The made-up storage, which records what is saved.
STORE = mock.Mock()
# The made-up co-op lobby, which says every fight was won unless the report says it was lost.
COOP = types.SimpleNamespace(fight_end_won=lambda body: not (body.get("pack_args") and body["pack_args"][0] is False))
# What the real modules are replaced with.
STUBS = {
    "features.story_data.chapter1": CH1, "features.story_data.chapter2": CH2, "features.story_data.chapter3": CH3,
    "features.story_data.routes": ROUTES, "features.story_mazes.data": MAZES, "features.fight_rooms.data": ROOMS,
    "features.chapter_nodes.data": NODES, "features.material_stages.data": MATERIAL, "features.brute_force.data": BRUTE,
    "features.tome_of_fate.data": TOME, "features.tome_of_fate.fight_data": TOME_FIGHT, "features.tome_of_fate.cards": TOME_CARDS,
    "features.character_tutorial.data": TUTORIAL, "features.boss_challenge.data": BOSS, "features.stellar_resonance.data": STELLAR,
    "features.head_librarian.data": LIBRARIAN, "state_store": STORE,
    "core.seri": support.stub("core.seri", pack=lambda *args: args, unpack=lambda value: value),
}
# The modules of the four classes, which are forgotten around the import.
MODULES = ["features.fight_rooms.fight_judge_tp", "features.fight_rooms.fight_next_room", "features.fight_rooms.fight_end_calls"]
support.forget(*MODULES, *STUBS)
with mock.patch("builtins.print"):
    fight_judge_tp = support.import_with("features.fight_rooms.fight_judge_tp", STUBS)    # the module under test
support.forget(*MODULES)


# A made-up fight session holding the room, the clocks of each stage mode and the features the door calls reach.
class FakeFight(support.RecordingPlayer):
    TP_INFLIGHT_TIMEOUT_SECONDS = 15.0    # how long a door transition may take before the guard clears

    # Starts on floor 100, room 1 of stage 11 with the room's fight not ended yet and nothing recorded.
    def __init__(self):
        super().__init__("a")
        self.current_floor_id = 100    # the floor
        self.current_room_num = 1    # the room
        self.current_point_id = 11    # the stage
        self.current_task_id = None    # the task of the stage
        self.hero_uuid = 3    # the hero
        self.audited = []    # the audit events
        self.replies = []    # the answers sent
        self.gate = None    # the gate session
        self.machine = None    # the side story machine
        self.fight_end_seen = False    # whether the room's fight ended
        self.wave_kill_count = 4    # the waves cleared
        self._cleared_rooms = set()    # the rooms cleared
        self._died_hero_uuids = {1}    # the heroes that died
        self._story_active = False    # whether a story plays
        self._pending_node_exit = None    # the node exit held back
        self._pending_ch3_shared_boundary_room = None    # the chapter 3 room held back
        self._pending_ch3_shared_boundary_defer_started = None    # when it was held
        self._ch2_node_id = None    # the chapter 2 node
        self._ch3_node_id = None    # the chapter 3 node
        self._ch3_no_backward_tp = None    # the room the way back is blocked in
        self._tp_transition_in_flight = False    # whether a door transition runs
        self._tp_transition_in_flight_since = None    # since when
        self._tp_points_created = {"x"}    # the doors created
        self._tp_points_to_reveal = ["y"]    # the doors to show
        self._tp_settle_hint = None    # the node the last door settles
        self._pending_maze_completion = None    # the maze completion queued
        self._maze_conceptual_room = None    # the maze's conceptual room
        self._maze_evacuate_cnt = 0    # the maze's right picks
        self._maze_explore_cnt = 0    # the maze's wrong picks
        self._maze_punishment_return = None    # the room a punishment returns to
        self._buddy_teach_floor_idx = 1    # the tutorial floor
        self._ex_fight_start_time = 10.0    # the EX stage's clock start
        self._material_fight_start_time = 10.0    # the material stage's clock start
        self._boss_fight_start_time = 10.0    # the boss stage's clock start
        self._version_episode_fight_start_time = 10.0    # the version event's clock start
        self._linear_fight_start_time = 10.0    # the Head Librarian's clock start
        self._linear_magic_hist = {}    # the spells cast
        self._linear_condition_progress = {"c": 1}    # the conditions met
        self._linear_blow_count = 2    # the hits taken
        self._weekly_fight_start_time = 10.0    # the weekly stage's clock start
        self._weekly_wave_start = None    # the weekly first wave
        self._weekly_ct_start = None    # the weekly countdown start
        self._weekly_last_kill = None    # the weekly last kill
        self._weekly_pause_total = 0.0    # the weekly pauses
        self._weekly_pause_since = None    # when the weekly pause began
        self._trial_fight_start_time = 10.0    # the trial's clock start
        self._trial_wave_start = None    # the trial's first wave
        self._indep_fight_start_time = 10.0    # the independent stage's clock start
        self._indep_paused_at = 11.0    # when it was paused
        self._buddy_tryout_fight_start_time = 10.0    # the character trial's clock start
        self._infinite_floor_idx = 2    # the Brute Force floor
        self._infinite_run_settled = False    # whether the run was settled
        self._infinite_time_base = 0    # the run's time before this connection
        self._infinite_run_start_time = None    # when the run started
        self._infinite_fight_start_time = None    # when the floor started
        self._hero_uuid_to_buddy_id = {}    # the heroes by uuid
        self.achievement_notes = mock.Mock()    # the achievement notes
        self.scene_state = mock.Mock(_hud_clear_time=lambda body, start: (30.0, "wall"), _indep_elapsed=lambda: 12.0)    # the scene state
        self.scene_state._finish_event = mock.Mock()
        self.scene_sync = mock.Mock()    # the scene sync
        self.transitions = mock.Mock()    # the room transitions
        self.transitions._room_tp_gate_unmet.return_value = []
        self.transitions._resolve_tp_target.return_value = (100, 2, 10)
        self.transitions._maze_progress_push_kwargs.return_value = {}
        self.transitions._maze_ref_room_num.side_effect = lambda: self.current_room_num
        self.node_exits = mock.Mock()    # the node exits
        self.combat = mock.Mock()    # the hero combat
        self.combat._build_damage_record.return_value = "damage"
        self.combat._weekly_hp_ratio.return_value = 0.5
        self.task_banner = mock.Mock()    # the battle task banner
        self.squad = mock.Mock()    # the squad
        self.tome = types.SimpleNamespace(_curse_ring_live_cards=[], _curse_ring_floor_idx=1)    # the Tome state

    # The gate session, if any.
    def _gate_session(self):
        return self.gate

    # The stage machine, which is this made-up session itself, as it answers the calls.
    @property
    def stage_machine(self):
        return self

    # The side story machine.
    def _ss_machine(self):
        return self.machine

    # Records an answer.
    def send_reply(self, name, session_id, body, proto_id):
        self.replies.append((name, session_id, body, proto_id))

    # The run audit, which is this made-up session itself, as it records the audit calls.
    @property
    def run_audit(self):
        return self

    # Records an audit event.
    def _audit(self, kind, data=None, **keywords):
        self.audited.append((kind, data))


# A made-up scene call: its method and the packed arguments, which `seri.unpack` returns as they are.
def call(method, *args):
    return types.SimpleNamespace(method=method, request=types.SimpleNamespace(body={"pack_args": list(args)}))


# The behaviour shared by the tests: a fresh fight and its door calls.
class DoorCase(unittest.TestCase):
    # Starts the door calls on a fresh fight, with the co-op lobby made up.
    def setUp(self):
        STORE.reset_mock()
        patch = mock.patch.dict(sys.modules, support.coop_stubs(COOP))
        patch.start()
        self.addCleanup(patch.stop)
        self.fight = FakeFight()
        self.doors = fight_judge_tp.DoorCalls(self.fight)
        self.gate = mock.Mock()


# The door judgement of the scene call judge_tp.
class JudgeTest(DoorCase):
    # An open door of an ordinary room changes the room: the tp point and the gate's room push are sent, and the tracking moves.
    def test_walk_through(self):
        self.fight.gate = self.gate
        self.gate.towers.ch1_door_locked_now.return_value = False
        self.fight.fight_end_seen = True
        self.doors._scene_judge_tp(call("judge_tp", "tp1"))
        self.fight.transitions._push_create_tp_point.assert_called_once_with("tp1", 1)
        self.gate.fight_link.push_tp_room.assert_called_once_with({"tower_id": 7, "floor_idx": 1, "room_num": 1, "src_tp_dir": 1})
        self.fight.transitions._arm_tp_transition.assert_called_once_with()
        self.assertEqual((self.fight.current_floor_id, self.fight.current_room_num), (100, 2))
        self.assertEqual((self.fight._tp_points_created, self.fight._tp_points_to_reveal, self.fight.wave_kill_count), (set(), [], 0))
        self.fight.scene_state._finish_event.assert_called_once_with(4, "tp1")
        self.assertEqual(self.fight._tp_settle_hint["tp_dir"], 1)
        self.gate.towers.ch1_door_locked_now.assert_called_once_with(100, 1, 2)
        self.fight.node_exits._handle_ch2_node_exit.assert_called_once_with({"chapter": "ch2", "node_id": 8})

    # A door is ignored while the fight is not over, when its target is unknown, when its edge is locked, or when a gate is unmet.
    def test_walk_through_ignored(self):
        self.fight.gate = self.gate
        self.gate.towers.ch1_door_locked_now.return_value = False
        self.doors._scene_judge_tp(call("judge_tp", "tp1"))
        self.assertIn("hasn't reported its own real fight_end", self.fight.lines()[-1])
        self.fight.fight_end_seen = True
        self.fight.transitions._resolve_tp_target.return_value = None
        self.doors._scene_judge_tp(call("judge_tp", "tp1"))
        self.assertIn("could not resolve a real target", self.fight.lines()[-1])
        self.fight.transitions._resolve_tp_target.return_value = (100, 2, 10)
        self.gate.towers.ch1_door_locked_now.return_value = True
        self.doors._scene_judge_tp(call("judge_tp", "tp1"))
        self.assertIn("CURRENTLY LOCKED", self.fight.lines()[-1])
        self.gate.towers.ch1_door_locked_now.return_value = False
        self.fight.transitions._room_tp_gate_unmet.return_value = ["v"]
        self.doors._scene_judge_tp(call("judge_tp", "tp1"))
        self.assertIn("aren't satisfied", self.fight.lines()[-1])
        self.fight.transitions._push_create_tp_point.assert_not_called()
        self.assertEqual(self.fight.current_room_num, 1)

    # A door taken in a maze room whose fight is not over, and that has a follow-up, is ignored and logged.
    def test_walk_through_premature_maze_door(self):
        self.fight._maze_conceptual_room = 5
        with mock.patch.dict(MAZES.SCENES, {(100, 5): {"on_done": ("swap", 6)}}):
            self.assertIs(self.doors._scene_judge_tp(call("judge_tp", "tp1")), STOP)
        self.assertIn("premature tp 'tp1' in uncleared maze conceptual room 5", self.fight.lines()[-1])
        self.fight.transitions._push_create_tp_point.assert_not_called()

    # A cleared maze room that swaps the scene does so, with the floor's place in the chapter order, and the door goes no further.
    def test_walk_through_maze_swap(self):
        self.fight._maze_conceptual_room = 5
        self.fight.fight_end_seen = True
        with mock.patch.dict(MAZES.SCENES, {(100, 5): {"on_done": ("swap", 6)}}):
            self.assertIs(self.doors._scene_judge_tp(call("judge_tp", "tp1")), STOP)
        self.fight.transitions._maze_enter_conceptual.assert_called_once_with(100, 6, 1)
        self.fight.transitions._push_create_tp_point.assert_not_called()

    # A cleared maze room that names a room goes to it by the named door, without asking the gate about a lock.
    def test_walk_through_maze_named_room(self):
        self.fight.gate = self.gate
        self.fight._maze_conceptual_room = 5
        self.fight.fight_end_seen = True
        with mock.patch.dict(MAZES.SCENES, {(100, 5): {"on_done": ("room", 2, 3)}}):
            self.doors._scene_judge_tp(call("judge_tp", "tp1"))
        self.fight.transitions._push_create_tp_point.assert_called_once_with("tp1", 3)
        self.gate.towers.ch1_door_locked_now.assert_not_called()
        self.assertEqual(self.fight.current_room_num, 2)

    # A named room that the floor does not have is logged, and the door falls back to the room's own exits.
    def test_walk_through_maze_named_room_missing(self):
        self.fight._maze_conceptual_room = 5
        self.fight.fight_end_seen = True
        with mock.patch.dict(MAZES.SCENES, {(100, 5): {"on_done": ("room", 99, 3)}}):
            self.assertEqual(self.doors._maze_exit(100, 1, 1, 1), (3, None))
        self.assertIn("room_num 99 not in CHAPTER1_MAP_CONNECT[100] -- cannot resolve target", self.fight.lines()[-1])

    # A room with a native exit leaves by it once its fight is over, and the punishment room returns to where it came from.
    def test_walk_through_native_exit(self):
        self.fight.fight_end_seen = True
        with mock.patch.dict(MAZES.NATIVE_EXITS, {(100, 1): (2, 10, 4), (102301, 13): (5, 102305, 1)}):
            self.assertEqual(self.doors._maze_exit(100, 1, 1, 1), (4, (100, 2, 10)))
            self.assertIn("native maze exit (100, 1) -> room 2 (src_tp_dir 4)", self.fight.lines()[-1])
            self.assertEqual(self.doors._maze_exit(102301, 13, 1, 9), (1, (102301, 5, 102305)))
            self.fight._maze_punishment_return = 11
            self.assertEqual(self.doors._maze_exit(102301, 13, 1, 9), (1, (102301, 11, 102306)))
            self.fight.fight_end_seen = False
            self.assertEqual(self.doors._maze_exit(100, 1, 1, 7), (7, None))

    # A failing lock check counts as an unlocked edge and is logged; no account, no door or no gate session means unlocked.
    def test_edge_lock_check(self):
        self.fight.gate = self.gate
        self.gate.towers.ch1_door_locked_now.side_effect = RuntimeError("gate down")
        self.assertFalse(self.doors._is_edge_locked(100, 1, (100, 2, 10)))
        self.assertIn("lock check failed (treating edge as unlocked): gate down", self.fight.lines()[-1])
        self.gate.towers.ch1_door_locked_now.side_effect = None
        self.gate.towers.ch1_door_locked_now.return_value = True
        self.assertTrue(self.doors._is_edge_locked(100, 1, (100, 2, 10)))
        self.assertFalse(self.doors._is_edge_locked(100, 1, None))
        self.fight.gate = None
        self.assertFalse(self.doors._is_edge_locked(100, 1, (100, 2, 10)))

    # A door that settles a chapter 3 node hands the exit to chapter 3, and a door of any other chapter to the plain bookkeeping.
    def test_walk_through_node_settle_kinds(self):
        self.fight.gate = self.gate
        self.gate.towers.ch1_door_locked_now.return_value = False
        self.fight.fight_end_seen = True
        with mock.patch.dict(NODES.NODE_SETTLE_ON_TP, {(100, 1, 1): {"chapter": "ch3", "node_id": 8}}):
            self.doors._scene_judge_tp(call("judge_tp", "tp1"))
        self.fight.node_exits._handle_ch3_node_exit.assert_called_once_with({"chapter": "ch3", "node_id": 8})
        self.fight.current_room_num = 1
        self.fight.fight_end_seen = True
        with mock.patch.dict(NODES.NODE_SETTLE_ON_TP, {(100, 1, 1): {"chapter": "ch1", "node_id": 9}}):
            self.doors._scene_judge_tp(call("judge_tp", "tp1"))
        self.fight.node_exits._handle_node_exit_bookkeeping.assert_called_once_with({"chapter": "ch1", "node_id": 9, "via": "judge_tp"})

    # A node exit that fails to settle is logged, and the room still changes.
    def test_walk_through_node_settle_fails(self):
        self.fight.gate = self.gate
        self.gate.towers.ch1_door_locked_now.return_value = False
        self.fight.fight_end_seen = True
        self.fight.node_exits._handle_ch2_node_exit.side_effect = RuntimeError("settle")
        self.doors._scene_judge_tp(call("judge_tp", "tp1"))
        self.assertTrue(any("NODE_SETTLE_ON_TP bookkeeping failed (transition still proceeds): settle" in line
                            for line in self.fight.lines()))
        self.assertEqual(self.fight.current_room_num, 2)

    # Leaving a punishment room without a live gate session still queues the maze completion, and says the node move was dropped.
    def test_punishment_exit_without_gate(self):
        self.fight.fight_end_seen = True
        self.fight.current_room_num = 20
        self.fight.transitions._resolve_tp_target.return_value = (100, 21, 22)
        self.doors._scene_judge_tp(call("judge_tp", "tp1"))
        self.assertTrue(any("punishment-room exit -- no live gate session, node transition to node_id=321 DROPPED" in line
                            for line in self.fight.lines()))
        self.assertEqual(self.fight._pending_maze_completion, (100, 19))

    # Without a live gate session the room still changes, and the lost push is logged.
    def test_walk_through_without_gate(self):
        self.fight.fight_end_seen = True
        self.doors._scene_judge_tp(call("judge_tp", "tp1"))
        self.assertTrue(any("no live gate session" in line for line in self.fight.lines()))
        self.assertEqual(self.fight.current_room_num, 2)

    # An area that is not a tp door is only logged, and other methods are not answered.
    def test_not_a_door(self):
        self.doors._scene_judge_tp(call("judge_tp", "area_x"))
        self.assertIn("doesn't match the expected 'tp<N>' pattern", self.fight.lines()[-1])
        self.doors._scene_judge_tp(call("other", "tp1"))
        self.fight.scene_state._finish_event.assert_called_once()

    # A side story machine that takes the door stops the call; a running transition ignores the door until the guard times out.
    def test_machine_and_in_flight_guard(self):
        self.fight.machine = types.SimpleNamespace(on_judge_tp=lambda key: True)
        self.assertIs(self.doors._scene_judge_tp(call("judge_tp", "tp1")), STOP)
        self.fight.machine = None
        self.fight._tp_transition_in_flight = True
        self.fight._tp_transition_in_flight_since = 100.0
        with mock.patch("time.time", return_value=105.0):
            self.assertIs(self.doors._scene_judge_tp(call("judge_tp", "tp1")), STOP)
        self.assertIn("IGNORED, a transition is already in flight", self.fight.lines()[-1])
        with mock.patch("time.time", return_value=130.0):
            self.doors._scene_judge_tp(call("judge_tp", "tp1"))
        self.assertFalse(self.fight._tp_transition_in_flight)

    # The way back into the previous chapter 3 node is ignored, and a Brute Force stage hands the door to its own floor change.
    def test_backward_exit_and_brute_force(self):
        self.fight._ch3_no_backward_tp = ((100, 1), 100)
        self.fight.transitions._resolve_tp_target.return_value = (100, 2, 10)
        self.assertIs(self.doors._scene_judge_tp(call("judge_tp", "tp1")), STOP)
        self.assertIn("backward exit into the previous node", self.fight.lines()[-1])
        self.fight._ch3_no_backward_tp = None
        self.fight.current_point_id = 22
        self.assertIs(self.doors._scene_judge_tp(call("judge_tp", "tp1")), STOP)
        self.fight.transitions._handle_infinite_floor_tp.assert_called_once_with(1)

    # A right door of a maze room counts the progress and moves along the trail.
    def test_maze_right_pick_advances(self):
        self.fight.current_room_num = 5
        self.doors._scene_judge_tp(call("judge_tp", "tp1"))
        self.assertEqual(self.fight._maze_evacuate_cnt, 1)
        self.assertEqual(self.fight.audited[-1][0], "maze_progress")
        self.fight.transitions._maze_advance_to_room.assert_called_once_with(100, 5, 6, 2, 1)

    # A right door ends the maze when the limit is reached and loads the room again before it.
    def test_maze_right_pick_limit(self):
        self.fight.current_room_num = 8
        for _ in range(3):
            self.doors._scene_judge_tp(call("judge_tp", "tp2"))
        self.assertEqual(self.fight.transitions._maze_reload_self.call_count, 2)
        self.fight.transitions._execute_maze_complete_transition.assert_called_once_with()
        self.assertEqual(self.fight.transitions._push_update_maze_data.call_count, 3)

    # A wrong door resets the progress and sends the hero to the punishment room, after the story that belongs to it.
    def test_maze_wrong_pick(self):
        self.fight.current_room_num = 5
        self.fight._maze_evacuate_cnt = 2
        self.doors._scene_judge_tp(call("judge_tp", "tp3"))
        self.assertEqual((self.fight._maze_evacuate_cnt, self.fight._maze_explore_cnt), (0, 1))
        self.fight.scene_sync._push_play_story.assert_called_once_with(77)
        self.fight.transitions._maze_send_to_punishment_room.assert_called_once_with(100, 5, 1)

    # A wrong door in a room with a charted scene and no punishment room only loads the scene again.
    def test_maze_wrong_pick_reloads(self):
        self.fight.current_room_num = 8
        self.doors._scene_judge_tp(call("judge_tp", "tp1"))
        self.fight.transitions._maze_enter_conceptual.assert_called_once_with(100, 8, 1)
        self.fight.transitions._maze_send_to_punishment_room.assert_not_called()

    # A punishment room's exit completes the maze: the room is cleared, the node moves on and the completion is queued.
    def test_punishment_exit(self):
        self.fight.gate = self.gate
        self.fight.fight_end_seen = True
        self.fight.current_room_num = 20
        self.fight.transitions._resolve_tp_target.return_value = (100, 21, 22)
        self.gate.towers.ch1_door_locked_now.return_value = False
        self.doors._scene_judge_tp(call("judge_tp", "tp1"))
        self.assertIn((100, 19), self.fight._cleared_rooms)
        STORE.mark_room_cleared.assert_called_once_with("a", 100, 19)
        self.gate.moves.move_to.assert_called_once_with(321)
        self.assertEqual(self.fight._pending_maze_completion, (100, 19))


# The room change request.
class NextRoomTest(DoorCase):
    # Builds the request of a room change.
    def request(self, name="c2gs_tp_next_room", **body):
        return types.SimpleNamespace(name=name, proto_id=9, session_id=2, body=dict({"room_num": 2, "tp_dir": 1}, **body))

    # The answer carries the hero and a seed that is the same for the same account, room and direction.
    def test_answer(self):
        self.doors._on_tp_next_room(self.request())
        self.doors._on_tp_next_room(self.request())
        first, second = self.fight.replies
        self.assertEqual(first, second)
        self.assertEqual((first[2]["errcode"], first[2]["hero_uuid"]), (0, 3))
        self.assertTrue(0 <= first[2]["random_seed"] <= 0x7FFFFFFF)

    # A side story's machine takes the request and the squad adopts the team the game picked again.
    def test_machine(self):
        self.fight.machine = mock.Mock()
        self.doors._on_tp_next_room(self.request(floor_idx=1))
        self.fight.machine.on_tp_next_room.assert_called_once()
        self.fight.squad._adopt_repicked_team.assert_called_once()

    # A map panel warp moves the tracked room to the one asked for, and marks it cleared when it was.
    def test_map_warp(self):
        self.fight._cleared_rooms = {(100, 2)}
        self.doors._on_tp_next_room(self.request("c2gs_tp_next_room_by_map", floor_idx=1))
        self.assertEqual((self.fight.current_floor_id, self.fight.current_room_num), (100, 2))
        self.assertTrue(self.fight.fight_end_seen)
        self.assertEqual((self.fight._tp_points_created, self.fight.wave_kill_count), (set(), 0))

    # A map panel warp without a floor stays on the floor the hero is on, and goes to the room asked for.
    def test_map_warp_same_floor(self):
        self.doors._on_tp_next_room(self.request("c2gs_tp_next_room_by_map", room_num=2))
        self.assertEqual((self.fight.current_floor_id, self.fight.current_room_num), (100, 2))
        self.assertIn("map-panel warp to floor 100 room_num=2", self.fight.lines()[-1])

    # A tutorial floor that does not exist is not followed.
    def test_tutorial_floor_out_of_range(self):
        self.fight.current_point_id = 24
        self.doors._on_tp_next_room(self.request(floor_idx=9))
        self.assertEqual((self.fight.current_floor_id, self.fight.current_room_num), (100, 1))

    # Choosing a Tome of Fate card makes it the room and its floor the room's floor; a room of 0 stays and finds no card.
    def test_curse_ring_card(self):
        self.fight.current_point_id = 23
        self.fight.tome._curse_ring_card_id = lambda room_num: room_num + 1
        with mock.patch.dict(TOME.STAGES, {23: {"floors": [1], "floor_cards": [[{"id": 5}]]}}):
            self.doors._on_tp_next_room(self.request(room_num=4))
            self.assertEqual((self.fight.current_room_num, self.fight.current_floor_id), (5, 555))
            self.assertIn("CURSE_RING card select -> room_num=5 (floor_idx=1, room_id=555)", self.fight.lines()[-1])
            self.fight.current_floor_id = 100
            self.doors._on_tp_next_room(self.request(room_num=0))
        self.assertEqual((self.fight.current_room_num, self.fight.current_floor_id), (0, 100))

    # The main story ignores a request for the floor the hero is on, and goes on when the task push fails.
    def test_main_story_same_floor_and_failing_push(self):
        self.fight.current_point_id = None
        self.doors._on_tp_next_room(self.request(floor_idx=1, room_num=1))
        self.fight.task_banner._push_battle_task.assert_not_called()
        self.fight.task_banner._push_battle_task.side_effect = RuntimeError("no task")
        self.doors._on_tp_next_room(self.request(floor_idx=2, room_num=1))
        self.assertEqual(self.fight.current_floor_id, 101)
        self.assertTrue(any("cross-floor battle_task push failed (advance still proceeds): no task" in line
                            for line in self.fight.lines()))

    # In a character tutorial the request moves on to the floor asked for.
    def test_tutorial_floor(self):
        self.fight.current_point_id = 24
        self.doors._on_tp_next_room(self.request(floor_idx=2))
        self.assertEqual((self.fight.current_floor_id, self.fight.current_room_num, self.fight._buddy_teach_floor_idx), (102, 1, 2))

    # With no stage, a request for another floor moves the tracking, resets the battle task and pushes it again.
    def test_main_story_floor(self):
        self.fight.current_point_id = None
        self.fight.battle_task_pending = True
        self.doors._on_tp_next_room(self.request(floor_idx=2, room_num=1))
        self.assertEqual(self.fight.current_floor_id, 101)
        self.fight.task_banner._push_battle_task.assert_called_once_with()
        self.assertFalse(self.fight.battle_task_pending)


# The calls that end the fight.
class FightEndTest(DoorCase):
    # Builds the scene call that reports the end of the fight, won unless `won` is false.
    def end(self, won=True):
        return call("fight_end", won)

    # The achievements are noted on every report, and the side story's machine takes its own fight end and stops the call.
    def test_first_handlers(self):
        self.doors._scene_fight_end_2(self.end())
        self.fight.achievement_notes._note_fight_end_achievements.assert_called_once()
        scene_call = self.end()
        self.doors._scene_fight_end_3(scene_call)
        self.assertEqual(scene_call.method, "fight_end")
        self.fight.machine = mock.Mock()
        self.doors._scene_fight_end_3(scene_call)
        self.fight.machine.on_fight_end.assert_called_once()
        self.assertIsNone(scene_call.method)

    # A lost independent, Trial of Prophecy or weekly stage is pushed as lost, its clock is cleared, and the call stops.
    def test_lost_stage_modes(self):
        self.fight.gate = self.gate
        for handler, point, clock in ((self.doors._scene_fight_end_4, 13, "_indep_fight_start_time"),
                                      (self.doors._scene_fight_end_5, 14, "_trial_fight_start_time"),
                                      (self.doors._scene_fight_end_6, 12, "_weekly_fight_start_time")):
            self.fight.current_point_id = point
            won = self.end()
            handler(won)
            self.assertEqual(won.method, "fight_end")
            lost = self.end(False)
            handler(lost)
            self.assertIsNone(lost.method)
            self.assertIsNone(getattr(self.fight, clock))
            self.assertEqual(self.fight.first("gs2c_fight_end"), {"is_win": False})
        self.gate.trial_of_prophecy.finish.assert_called_once_with(14, False)
        self.gate.multiverse.stage_finished.assert_called_once_with(12, False)

    # A fight end of a stage with nothing special clears the room, tells the game and the exit doors are made.
    def test_end_plain_room(self):
        self.fight.current_point_id = 99
        self.fight.current_room_num = 2
        self.doors._scene_fight_end_7(self.end())
        self.assertTrue(self.fight.fight_end_seen)
        self.assertEqual(self.fight._cleared_rooms, {(100, 2)})
        STORE.mark_room_cleared.assert_called_once_with("a", 100, 2)
        self.fight.transitions._push_room_pass_status.assert_called_once_with(1)
        self.assertEqual(self.fight.first("gs2c_fight_end"), {"is_win": True})
        self.fight.transitions._push_create_room_tp_points.assert_called_once_with()
        self.fight.task_banner._push_battle_task_progress.assert_called_once_with()
        self.fight.task_banner._check_event_task_completion.assert_called_once_with("fight_end", room_logic_num=10)

    # A chapter 2 room that finishes later is not cleared by its first report.
    def test_end_premature_room(self):
        self.doors._end_room_cleared()
        self.assertEqual(self.fight._cleared_rooms, set())
        self.assertIn("NOT marking room_cleared", self.fight.lines()[-1])

    # A chapter 3 room whose story plays holds its pass status back until the story ends.
    def test_end_room_defers_for_story(self):
        self.fight.current_room_num = 2
        self.fight._ch3_node_id = 3
        self.fight._story_active = True
        self.fight.NODE_EXIT_STORY_MAX_WAIT_SECONDS = 60
        with mock.patch("time.time", return_value=70.0):
            self.doors._end_room_cleared()
        self.assertEqual(self.fight._pending_ch3_shared_boundary_room, (100, 2))
        self.assertEqual(self.fight._pending_ch3_shared_boundary_defer_started, 70.0)
        self.fight.transitions._push_room_pass_status.assert_not_called()

    # A room added to a maze opens through the maze's own push and the game is not told the fight ended.
    def test_end_maze_sub_room(self):
        self.fight.current_floor_id, self.fight.current_room_num = 100, 30
        self.doors._end_room_cleared()
        self.fight.transitions._push_maze_room_open.assert_called_once_with(100, 30)
        self.doors._end_push_fight_end()
        self.assertNotIn("gs2c_fight_end", [kind for kind, detail in self.fight.events])
        self.fight.transitions._push_create_room_tp_points.assert_called_once_with()

    # An EX stage's clear time is saved and the gate refreshes its list and shows the result.
    def test_end_ex(self):
        self.fight.gate = self.gate
        self.doors._end_ex_point({})
        STORE.mark_ex_point_progress.assert_called_once_with("a", 11, 30.0)
        self.gate.chapter_lists.refresh.assert_called_once_with()
        self.gate.progress.push_ex_result.assert_called_once_with(11, 30.0)

    # A material stage is settled by the gate with its damage record and deaths, as won unless the report says lost.
    def test_end_material(self):
        self.fight.gate = self.gate
        self.fight.current_point_id = 21
        self.doors._end_material({"pack_args": [False]})
        self.gate.materials.finish.assert_called_once_with(21, 30.0, damage_record="damage", died_hero_count=1, won=False)
        self.assertIsNone(self.fight._material_fight_start_time)

    # The last floor of a Brute Force run sends the run's progress once.
    def test_end_brute_force(self):
        self.fight.gate = self.gate
        self.fight.current_point_id = 22
        with mock.patch("time.time", return_value=50.0):
            self.doors._end_brute_force()
            self.doors._end_brute_force()
        self.gate.brute_force.floor_progress.assert_called_once()
        self.assertEqual(self.gate.brute_force.floor_progress.call_args.kwargs["floor_idx"], 2)
        self.assertTrue(self.fight._infinite_run_settled)

    # A tutorial floor is told to the gate once, and the floor moves on up to the last.
    def test_end_buddy_teach(self):
        self.fight.gate = self.gate
        self.fight.current_point_id = 24
        self.doors._end_buddy_teach()
        self.assertEqual(self.fight._buddy_teach_floor_idx, 2)
        self.fight._buddy_teach_floor_idx = 1
        self.doors._end_buddy_teach()
        self.gate.tutorial.floor_cleared.assert_called_once_with(24, 1)

    # Boss, version event, Head Librarian, independent and character trial stages each give the gate a result and end their clock.
    def test_end_gate_results(self):
        self.fight.gate = self.gate
        self.fight.current_point_id = 25
        self.doors._end_boss({"pack_args": [True]})
        self.gate.bosses.finish.assert_called_once_with(25, 30.0, damage_record="damage", won=True)
        self.assertIsNone(self.fight._boss_fight_start_time)
        self.fight.current_point_id = 26
        self.doors._end_stellar()
        self.assertEqual(self.gate.stellar.stage_won.call_args.args[0], 26)
        self.fight.current_point_id = 27
        self.doors._end_librarian({})
        self.assertEqual(self.gate.librarian.finish.call_args.kwargs["blow_count"], 2)
        self.fight.current_point_id = 13
        self.doors._end_independent()
        self.assertEqual(self.gate.stage_results.own_stage_ended.call_args.kwargs["elapsed_seconds"], 12.0)
        self.assertEqual((self.fight._indep_fight_start_time, self.fight._indep_paused_at), (None, None))
        self.fight.current_point_id = 15
        self.doors._end_buddy_tryout()
        self.assertEqual(self.gate.stage_results.tryout_passed.call_args.args[0], 15)

    # The packed values of a report come back as a list, none is an empty list, and a missing or bad clock is None.
    def test_unreadable_report(self):
        module = types.SimpleNamespace(**self.doors._end_weekly.__globals__)    # the names of the fight end module
        self.assertEqual(module._pack_args({"pack_args": [False]}), [False])
        self.assertEqual(module._pack_args({}), [])
        self.assertEqual(module._client_clock({"pack_args": [True, 0, 41]}), 41.0)
        self.assertIsNone(module._client_clock({"pack_args": [True]}))
        self.assertIsNone(module._client_clock({"pack_args": [True, 0, "x"]}))

    # The weekly clear time is the HUD counter when the client reports it, else the countdown estimate, else the wall clock.
    def test_end_weekly_clear_time(self):
        self.fight.gate = self.gate
        self.fight.current_point_id = 12
        with mock.patch("time.time", return_value=100.0):
            self.doors._end_weekly({"pack_args": [0, 0, 41.7]})
        self.assertEqual(self.gate.multiverse.stage_finished.call_args.kwargs["elapsed_seconds"], 90.0)
        self.fight._weekly_fight_start_time = 10.0
        self.fight._weekly_ct_start = 20.0
        self.fight._weekly_last_kill = 60.0
        with mock.patch("time.time", return_value=100.0):
            self.doors._end_weekly({"pack_args": []})
        self.assertEqual(self.gate.multiverse.stage_finished.call_args.kwargs["elapsed_seconds"], 40.0)
        self.assertIsNone(self.fight._weekly_fight_start_time)

    # The Trial of Prophecy's clear time is the client's fight clock when reported, else the wall clock.
    def test_end_trial_clear_time(self):
        self.fight.gate = self.gate
        self.fight.current_point_id = 14
        with mock.patch("time.time", return_value=100.0):
            self.doors._end_trial({"pack_args": [True, 0, 55.5]})
        self.assertEqual(self.gate.trial_of_prophecy.finish.call_args.args[2].elapsed_seconds, 55.0)
        self.fight._trial_fight_start_time = 10.0
        with mock.patch("time.time", return_value=100.0):
            self.doors._end_trial({"pack_args": []})
        self.assertEqual(self.gate.trial_of_prophecy.finish.call_args.args[2].elapsed_seconds, 90.0)

    # The node a room's fight end exits is settled by the table of its chapter.
    def test_end_node_exits(self):
        self.fight.current_room_num = 2
        self.fight._ch2_node_id = 1
        self.doors._end_node_exits()
        self.fight.node_exits._handle_ch2_node_exit.assert_called_once_with("c2")
        self.fight._ch2_node_id = None
        self.fight._ch3_node_id = 2
        self.fight.current_floor_id, self.fight.current_room_num = 101, 1
        self.doors._end_node_exits()
        self.fight.node_exits._handle_ch3_node_exit.assert_called_once_with("c3")
        self.fight._ch3_node_id = None
        self.fight.current_floor_id, self.fight.current_room_num = 100, 3
        self.doors._end_node_exits()
        self.fight.node_exits._handle_node_exit_bookkeeping.assert_called_once_with({"node_id": 3, "via": "fight_end_table"})

    # Starts a Tome of Fate run in stage 23 with a battle card (room 2) and a boss card (room 3), whose floors are `floors`.
    # The Tome is a made-up object that answers what the card end asks it, and the gate is the made-up one of the test.
    def start_tome_run(self, floors=(1,)):
        self.fight.gate = self.gate
        self.fight.current_point_id = 23
        self.fight.fight_team = {"main_pos": 3}
        self.fight._hero_hp = {7: 90, 8: 50}
        self.fight._hero_uuid_to_buddy_id = {7: 1001}
        tome = mock.Mock()
        tome._curse_ring_live_cards = [2, 3]
        tome._curse_ring_floor_idx = 1
        tome._curse_ring_partner_of.return_value = (None, None)
        tome._curse_ring_debuffs = [4]
        tome._curse_ring_value = 3
        tome._light_dust.return_value = 120
        tome._curse_ring_fight_round = 0
        tome._curse_ring_fight_damaged = False
        tome._owned_buff_slots.return_value = []
        tome._curse_ring_leaders_cleared = set()
        tome._curse_ring_run_settled = False
        tome._curse_ring_owned_abilities = {5: 2}
        tome._curse_ring_ornament_slots = [None, 31]
        tome._curse_quick_fight_start = None
        tome._curse_quick_seeded = False
        self.fight.tome = tome
        cards = [{"id": 2, "type": 1, "curse_value": 4, "ability": 9}, {"id": 3, "type": 4, "curse_value": 2}]
        patch = mock.patch.dict(TOME.STAGES, {23: {"floors": list(floors), "floor_cards": [cards] * len(floors)}})
        patch.start()
        self.addCleanup(patch.stop)
        patch = mock.patch.object(TOME_FIGHT, "CLEAR_LIGHT_DUST", {1: 5})
        patch.start()
        self.addCleanup(patch.stop)
        return tome

    # Clearing a battle card counts its curse, queues its removal, gives its rewards and counts the week, without ending the run.
    def test_end_curse_battle_card(self):
        tome = self.start_tome_run()
        tome._owned_buff_slots.return_value = [(0, [2]), (1, [0]), (2, None)]
        self.fight.current_room_num = 2
        self.fight.wave_kill_count = 6
        self.doors._end_curse_ring()
        self.assertEqual((tome._curse_ring_value, tome._curse_ring_fight_round, tome._curse_ring_push_debuffs), (7, 1, [4]))
        self.assertEqual(tome._curse_ring_pending_removal, {
            "card": 2, "pos": 1, "partner_id": None, "body": {"remove_pos": 1, "boss_index": 0, "round_cnt": 0}})
        self.assertEqual([c.args for c in tome._curse_task_count.call_args_list],
                         [("room_pass",), ("room_pass_no_damage",), ("monster_died", 6)])
        tome._drop_light_dust.assert_called_once_with(5)
        tome._blue_goblet_revive.assert_called_once_with()
        tome._offer_card_ability.assert_called_once_with(2, 9)
        self.assertEqual(tome._push_buff_ability_drop.call_count, 2)
        tome._spend_ornament_use.assert_called_once_with(0)
        tome._curse_ring_finish_removal.assert_called_once_with(2)
        self.assertTrue(tome._curse_ring_value_pending)
        self.gate.tome_course.count_week.assert_called_once_with("battle_card_complete")
        self.gate.tome_run.finish.assert_not_called()
        self.assertIn("CURSE_RING card cleared: id=2 remove_pos=1 curse_value=7 fight_round=1 is_boss=False", self.fight.lines()[-2])

    # A damaged run does not count the no-damage pass, and a card with a partner removes both.
    def test_end_curse_damaged_and_partner(self):
        tome = self.start_tome_run()
        tome._curse_ring_fight_damaged = True
        tome._curse_ring_partner_of.return_value = (3, 2)
        self.fight.current_room_num = 2
        self.doors._end_curse_ring()
        self.assertEqual([c.args[0] for c in tome._curse_task_count.call_args_list], ["room_pass", "monster_died"])
        self.assertEqual(tome._curse_ring_pending_removal["body"]["additional_remove_pos"], 2)
        self.assertEqual(tome._curse_ring_pending_removal["partner_id"], 3)

    # The boss card of the last floor sends the run's result once, counts the achievements and clears the saved run.
    def test_end_curse_boss_card_last_floor(self):
        tome = self.start_tome_run()
        self.gate.tome_run.state.school = 2
        self.fight.current_room_num = 3
        self.doors._end_curse_ring()
        self.assertEqual(tome._curse_ring_pending_removal["body"], {"remove_pos": 2, "boss_index": 2, "round_cnt": 0})
        self.assertEqual(tome._curse_ring_leaders_cleared, {1})
        tome._curse_ring_check_stage_upgrade.assert_called_once_with(1)
        self.assertTrue(tome._curse_ring_run_settled)
        args, kwargs = self.gate.tome_run.finish.call_args
        self.assertEqual(args, (23, 1, 3))
        self.assertEqual((kwargs["ability_count"], kwargs["ornament_count"], kwargs["elapsed_seconds"], kwargs["damage_record"]),
                         (1, 1, None, None))
        self.assertEqual(kwargs["build"], {"ornaments": [31], "abilities": [{"id": 5, "level": 2}], "sect": 2, "lost_value": 5,
                                           "debuffs": [4], "light_dust": 120, "hero_hp": {"1001": 90}})
        tome._curse_note_run_clear_achievements.assert_called_once_with()
        STORE.clear_curse_ring_active_run.assert_called_once_with("a")
        self.assertTrue(any("CURSE_RING run complete: point_id=23 fight_round=1" in line for line in self.fight.lines()))
        self.doors._end_curse_ring()
        self.gate.tome_run.finish.assert_called_once()

    # A quick-started run sends its damage record and elapsed time and counts no achievements.
    def test_end_curse_boss_card_quick_run(self):
        tome = self.start_tome_run()
        tome._curse_quick_seeded = True
        tome._curse_quick_fight_start = 100.0
        self.fight.combat = mock.Mock()
        self.fight.combat._build_damage_record.return_value = {"damage": 1}
        self.fight.current_room_num = 3
        with mock.patch("time.time", return_value=130.0):
            self.doors._end_curse_ring()
        kwargs = self.gate.tome_run.finish.call_args.kwargs
        self.assertEqual((kwargs["elapsed_seconds"], kwargs["damage_record"]), (30.0, {"damage": 1}))
        tome._curse_note_run_clear_achievements.assert_not_called()

    # A boss card of a floor that is not the last only counts the floor, and a run already settled is not sent again.
    def test_end_curse_boss_card_not_the_end(self):
        tome = self.start_tome_run(floors=(1, 2))
        self.fight.current_room_num = 3
        self.doors._end_curse_ring()
        self.assertEqual(tome._curse_ring_leaders_cleared, {1})
        self.gate.tome_run.finish.assert_not_called()
        tome._curse_ring_floor_idx = 2
        tome._curse_ring_run_settled = True
        self.doors._end_curse_ring()
        self.gate.tome_run.finish.assert_not_called()

    # Failures of the week count, the result and the saved run are logged and do not stop the rest; other rooms do nothing.
    def test_end_curse_failures_and_other_rooms(self):
        tome = self.start_tome_run()
        self.gate.tome_course.count_week.side_effect = RuntimeError("week")
        self.gate.tome_run.finish.side_effect = RuntimeError("result")
        STORE.clear_curse_ring_active_run.side_effect = RuntimeError("saved")
        self.addCleanup(setattr, STORE.clear_curse_ring_active_run, "side_effect", None)
        self.fight.current_room_num = 2
        self.doors._end_curse_ring()
        self.fight.current_room_num = 3
        self.doors._end_curse_ring()
        lines = "\n".join(self.fight.lines())
        for text in ("week progress push failed: week", "push_curse_result failed: result", "clear_curse_ring_active_run failed: saved"):
            self.assertIn(text, lines)
        tome._curse_ring_partner_of.side_effect = RuntimeError("partner")
        self.fight.current_room_num = 2
        self.doors._end_curse_ring()
        self.assertIn("CURSE_RING card-clear bookkeeping failed (fight_end handling still proceeds): partner", self.fight.lines()[-1])
        before = len(self.fight.events)
        self.fight.current_room_num = 9
        self.doors._end_curse_ring()
        self.fight.current_point_id = 11
        self.fight.current_room_num = 2
        self.doors._end_curse_ring()
        self.assertEqual(len(self.fight.events), before)

    # The exit doors are made unless a node exit or a chapter 3 gap holds them back; the navigator lights for the one task.
    def test_end_exit_doors_and_navigator(self):
        self.doors._end_open_exit_doors()
        self.fight.transitions._push_create_room_tp_points.assert_called_once_with()
        self.fight._ch3_node_id = 4
        self.doors._end_open_exit_doors()
        self.assertEqual(self.fight.transitions._push_create_room_tp_points.call_count, 1)
        self.doors._end_navigator_effect()
        self.fight.transitions._push_navigator_effect.assert_not_called()
        self.fight.current_task_id, self.fight.current_floor_id, self.fight.current_room_num = 101102, 1011, 2
        self.doors._end_navigator_effect()
        self.fight.transitions._push_navigator_effect.assert_called_once_with("tp4", is_open=True)


if __name__ == "__main__":
    unittest.main()
