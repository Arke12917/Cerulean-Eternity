# Tests of the scene ready message of a fight (features/fight_rooms/fight_scene_ready).

import sys
import types
import unittest
from unittest import mock

import support

# The made-up stage kinds: 11 EX, 12 weekly, 13 independent, 14 Trial of Prophecy, 15 character trial, 16 minesweeper battle.
ROUTES = support.stub("features.story_data.routes", EX={11}, WEEKLY={12}, TRIAL={14}, BUDDY_TRYOUT={15},
                      INDEPENDENT={13: {}, 16: {"minesweeper_battle": True}})
# The made-up maze tables: room 2 is replayed and the maze sits in room 5. Finishing room 7 unlocks door 1 to 2.
MAZES = support.stub(
    "features.story_mazes.data", REPLAYED_ROOMS={(100, 2)}, SLOT_ROOMS={100: 5}, UNLOCKS_ON_FINISH={(100, 7): (1, 2)}, ADDED_ROOMS={(100, 9)},
    CORRECT_DOORS={(100, 3): "tp2"}, PROGRESS_LIMITS={(100, 3): 4}, LIBRARY_PICKS=6, PENDANT_ROOM=(100, 4))
# The made-up room data: room 1 of floor 100 is the logic room 10 and is owned by chapter 1, and room 10 has one chest.
ROOMS = support.stub(
    "features.fight_rooms.data", FINISH_ENTER_ROOM=4, CH1_OWNERS={(100, 1)},
    MAP_CONNECT={100: {1: {"logic_num": 10}, 2: {"logic_num": 11}}},
    ROOM_EVENTS={10: {"scene_logic_id": 55, "chests": [{"treasure_chest_id": 31}]}, 11: {}})
# The made-up battle tasks: floor 100 has the task that follows the maze task.
TASKS = support.stub("features.battle_tasks.data", BATTLE_TASKS_BY_FLOOR={100: [{"task_id": 101102, "desc": "next"}]})
# The made-up room script settings: room 3 is a dialogue room and room 20 sends the hero to (1, 2).
# A chain resumes after 5 seconds.
SETTINGS = support.stub("features.room_scripts.data", DIALOG_ROOMS={(100, 3)}, EXIT_START_POSITIONS={20: (1, 2)}, RESUME_CHAIN_SECONDS=5)
# The made-up room index: NPC 8 of scene 55 appears on the first visit and is gated by variable "done".
INDEX = support.stub("features.room_scripts.index", FIRST_ENTRY_NPCS={55: [{"npc_id": 8, "pos_key": "p", "rotation": 0, "name": "n"}]},
                     NPC_EVENTS={55: {8: [{"cv": 1, "fmv": "done"}]}})
# The made-up test rig, which asks for nothing unless a test changes it.
RIG = support.stub("test_rig", combo_energy_max=lambda: False, forced_cast_magics=lambda: [], minesweeper_combo_energy=lambda: 0)
# The made-up storage, which records what is saved.
STORE = mock.Mock()
# The made-up side story data: stage 13 is a side story stage.
SIDESTORY = support.stub("sidestory", STAGES={13})
# The made-up stage lists of the modes: 21 material, 22 Brute Force, 23 Tome, 24 tutorial, 25 boss, 26 version, 27 librarian.
MODES = {
    "features.material_stages.data": {21: {}}, "features.brute_force.data": {22: {}}, "features.tome_of_fate.data": {23: {}},
    "features.character_tutorial.data": {24: {}}, "features.boss_challenge.data": {25: {"joint": True}},
    "features.stellar_resonance.data": {26: {}}, "features.head_librarian.data": {27: {"difficulty": "Nightmare"}},
}
# What the real modules are replaced with.
STUBS = {
    "features.story_data.routes": ROUTES, "features.story_mazes.data": MAZES, "features.fight_rooms.data": ROOMS,
    "features.battle_tasks.data": TASKS, "features.room_scripts.data": SETTINGS, "features.room_scripts.index": INDEX, "test_rig": RIG,
    "state_store": STORE, "features.story_data.sidestory": SIDESTORY, "core.seri": support.stub("core.seri", pack=lambda *args: args),
}
STUBS.update({name: support.stub(name, STAGES=stages) for name, stages in MODES.items()})
# The module of the class, which is forgotten around the import.
MODULES = ["features.fight_rooms.fight_scene_ready"]
support.forget(*MODULES, *STUBS)
with mock.patch("builtins.print"):
    fight_scene_ready = support.import_with("features.fight_rooms.fight_scene_ready", STUBS)    # the module under test
support.forget(*MODULES)


# A made-up fight session in room 1 of floor 100 with every feature it reaches made up.
class FakeFight(support.RecordingPlayer):
    # Starts on floor 100 in room 1 with no stage and nothing waiting.
    def __init__(self):
        super().__init__("a")
        self.current_floor_id = 100    # the floor
        self.current_room_num = 1    # the room
        self.current_point_id = None    # the stage
        self.current_task_id = None    # the battle task
        self.replies = []    # the answers sent
        self.gate = None    # the gate session
        self.machine = None    # the side story machine
        self.scope = None    # the audit scope
        self.audited = []    # the audit events
        self.fight_end_seen = False    # whether the room's fight ended
        self.hero_uuid = None    # the hero
        self.room_sync_vars = {}    # the room variables
        for name in ("_tp_transition_in_flight", "_appoint_char_done", "_attr_sync_locked", "_god_npc_synced", "_rig_combo_pushed",
                     "_run_is_genuine_continue", "_log_authoritative", "_reversible_tl_post_pending"):
            setattr(self, name, False)
        for name in ("_tp_transition_in_flight_since", "_maze_conceptual_room", "_rig_pending_fragment_level", "_rig_combo_due_at",
                     "_pending_hazard_redirect_room_id", "_pending_maze_completion", "_resume_entry_story_id",
                     "_indep_fight_start_time", "_infinite_run_start_time", "_ch2_node_id", "_ch3_node_id", "_resume_chain_ready_at"):
            setattr(self, name, None)
        self._attr_seen = {1}    # the attribute reports of the room left
        self._tp_points_created = {1}    # the doors created
        self._tp_points_to_reveal = [1]    # the doors to show
        self._hero_uuid_to_buddy_id = {}    # the heroes
        self._born_pos_override_applied_slids = set()    # the positions given
        self._appoint_tp_dirs_opened = {}    # the doors opened by the room's script
        self._node_save_pushed_this_session = set()    # the node saves sent
        self._last_audited_room = None    # the room last audited
        self._cleared_rooms = set()    # the rooms cleared
        self._room_func_npcs = {}    # the functional NPCs of the rooms
        self._interacted_npc_ids = set()    # the NPCs talked to
        self._unlocked_boxes = set()    # the boxes unlocked
        self._forever_vars = {}    # the variables that last
        self._known_god_skill_level = 0    # the God skill's level
        self._infinite_floor_idx = 1    # the Brute Force floor
        self._maze_evacuate_cnt = 0    # the maze's evacuations
        self._replay_reversible_tl = {}    # the timelines to replay
        self._replay_reversible_tl_post = {}    # the timelines to replay after
        self._reversible_tl_pending = 0    # the timeline syncs left
        self._rerun_fm_at_hb = 0    # the beats before the modules rerun
        self._net_flip_at_hb = 0    # the beats before the net flips
        for name in ("transitions", "scene_sync", "scene_state", "squad", "combat", "node_exits", "task_banner", "training", "tome"):
            setattr(self, name, mock.Mock())
        self.node_exits._node_continue_recovery_vars.return_value = None
        self.node_exits._node_continue_born_pos_override.return_value = None
        self.transitions._room_tp_gate_unmet.return_value = []
        self.transitions._maze_ref_room_num.return_value = 1
        self.scene_state._current_scene_vars.return_value = {}
        self.scene_sync._room_guide_chest.return_value = None

    # The gate session, if any.
    def _gate_session(self):
        return self.gate

    # The stage machine, which is this made-up session itself, as it answers the calls.
    @property
    def stage_machine(self):
        return self

    # The side story machine, if any.
    def _ss_machine(self):
        return self.machine

    # The run audit, which is this made-up session itself, as it records the audit calls.
    @property
    def run_audit(self):
        return self

    # The audit scope of the run.
    def _audit_scope(self):
        return self.scope

    # Records an audit event.
    def _audit(self, kind, data=None):
        self.audited.append((kind, data))

    # Records an answer.
    def send_reply(self, name, session_id, body, proto_id):
        self.replies.append((name, session_id, body, proto_id))


# A made-up request as the router hands it over.
def request(session_id=5):
    return types.SimpleNamespace(name="c2gs_scene_ready", proto_id=7, session_id=session_id, body={})


# The behaviour of the scene ready message.
class SceneReadyTest(unittest.TestCase):
    # Starts the message on a fresh fight, with the co-op lobby made up.
    def setUp(self):
        self.coop = mock.Mock()
        patch = mock.patch.dict(sys.modules, support.coop_stubs(self.coop))
        patch.start()
        self.addCleanup(patch.stop)
        STORE.reset_mock()
        self.fight = FakeFight()
        self.ready = fight_scene_ready.SceneReady(self.fight)

    # Moves the fight to the stage `stage`.
    def stage(self, stage):
        self.fight.current_point_id = stage

    # Runs the whole handler.
    def run_ready(self, session_id=5):
        self.ready._on_scene_ready(request(session_id))

    # The whole handler answers once, tells the co-op lobby, creates the doors and clears the scene's flags.
    def test_plain_room(self):
        self.fight._tp_transition_in_flight = True
        self.run_ready()
        self.coop.on_scene_ready.assert_called_once_with(self.fight)
        self.assertEqual(self.fight.replies, [("c2gs_scene_ready", 5, {"errcode": 0, "in_fight_sec": 0, "is_first_init": True}, 7)])
        self.assertFalse(self.fight._tp_transition_in_flight)
        self.assertEqual(self.fight._attr_seen, set())
        self.fight.transitions._push_create_room_tp_points.assert_called_once_with()
        self.fight.squad._push_battle_skill.assert_called_once_with()
        self.fight.scene_sync._push_sync_server_save_npc.assert_called_once_with()

    # A co-op lobby that fails is logged and the handler goes on; without a session id nothing is answered.
    def test_coop_failure_and_no_answer(self):
        self.coop.on_scene_ready.side_effect = ValueError("x")
        self.run_ready(session_id=None)
        self.assertIn("[coop] on_scene_ready failed: x", self.fight.lines())
        self.assertEqual(self.fight.replies, [])

    # A replayed maze room forgets the doors it created; another room keeps them.
    def test_replayed_room(self):
        self.ready._ready_replayed_room()
        self.assertEqual(self.fight._tp_points_created, {1})
        self.fight.current_room_num = 2
        self.ready._ready_replayed_room()
        self.assertEqual((self.fight._tp_points_created, self.fight._tp_points_to_reveal), (set(), []))

    # The runs are moved on to the room's node; a failure of one is logged and the others still run.
    def test_advance_nodes(self):
        self.fight.node_exits._maybe_advance_node.side_effect = [ValueError("a"), None]
        self.ready._ready_advance_nodes()
        self.assertEqual([call.args for call in self.fight.node_exits._maybe_advance_node.call_args_list], [("ch1",), ("ch2",)])
        self.fight.node_exits._maybe_advance_ch3_node.assert_called_once_with()
        self.assertIn("[fs] _maybe_advance_node(ch1) failed: a", self.fight.lines())

    # A shared chapter 1 room that was cleared is opened once; an unmet gate variable keeps it closed.
    def test_open_cleared_room(self):
        self.fight.fight_end_seen = True
        self.fight.transitions._room_tp_gate_unmet.return_value = ["v"]
        self.ready._ready_open_cleared_room()
        self.fight.transitions._push_room_pass_status.assert_not_called()
        self.fight.transitions._room_tp_gate_unmet.return_value = []
        self.ready._ready_open_cleared_room()
        self.ready._ready_open_cleared_room()
        self.fight.transitions._push_room_pass_status.assert_called_once_with(1)
        self.assertEqual(self.ready._proactive_room_open_pushed, {(100, 1)})

    # The maze's conceptual room is forgotten once the scene is a room other than the maze's own.
    def test_leave_maze(self):
        self.fight._maze_conceptual_room = 9
        self.fight.current_room_num = 5
        self.ready._ready_leave_maze()
        self.assertEqual(self.fight._maze_conceptual_room, 9)
        self.fight.current_room_num = 1
        self.ready._ready_leave_maze()
        self.assertIsNone(self.fight._maze_conceptual_room)

    # The God unit is added once, in the form the stage needs.
    def test_god_unit(self):
        cases = [(None, {"npc_uuid": 9999}), (16, {"npc_uuid": 9999, "npc_id": 3001000}), (25, {"npc_uuid": 9999, "npc_id": 3001039})]
        for stage, expected in cases:
            self.fight._god_npc_synced = False
            self.fight.scene_sync.reset_mock()
            self.stage(stage)
            self.ready._ready_god_unit()
            self.fight.scene_sync._push_sync_scene_comm_info.assert_called_once_with(**expected)
            self.assertTrue(self.fight._god_npc_synced)
            self.ready._ready_god_unit()
            self.fight.scene_sync._push_sync_scene_comm_info.assert_called_once()
        self.fight._god_npc_synced = False
        self.fight.machine = mock.Mock()
        self.fight.machine.god_npc_id.return_value = 77
        self.stage(None)
        self.ready._ready_god_unit()
        self.fight.scene_sync._push_sync_scene_comm_info.assert_called_with(npc_uuid=9999, npc_id=77)

    # An Infinite Multiverse stage gets the God unit with its character named, as the Core Area towers name none.
    def test_god_unit_in_multiverse(self):
        for stage in (12,):
            self.fight._god_npc_synced = False
            self.fight.scene_sync.reset_mock()
            self.stage(stage)
            self.ready._ready_god_unit()
            self.fight.scene_sync._push_sync_scene_comm_info.assert_called_once_with(npc_uuid=9999, npc_id=3001000)
            self.assertTrue(self.fight._god_npc_synced)

    # In a Tome stage the God unit is not added; the school's skill is granted once, to a fight that has none.
    def test_god_unit_in_tome(self):
        self.stage(23)
        self.fight.gate = mock.Mock()
        self.fight.gate.tome_run.state.school = 4
        self.fight.tome._curse_ring_stage_skill = None
        self.ready._ready_god_unit()
        self.fight.squad._grant_stage_skill.assert_called_once_with(4)
        self.assertFalse(self.fight._god_npc_synced)

    # The rig's combo delay is started only where the rig asks for it and the God unit is in the scene.
    def test_rig_combo_timer(self):
        self.stage(23)
        self.fight._god_npc_synced = True
        self.ready._ready_rig_combo_timer()
        self.assertIsNone(self.fight._rig_combo_due_at)
        RIG.combo_energy_max = lambda: True
        self.addCleanup(setattr, RIG, "combo_energy_max", lambda: False)
        with mock.patch("time.time", return_value=100.0):
            self.ready._ready_rig_combo_timer()
        self.assertEqual(self.fight._rig_combo_due_at, 103.0)

    # After a node continue, the recovery variables are set and pushed, and the hero is moved once.
    def test_continue_recovery(self):
        self.fight.node_exits._node_continue_recovery_vars.return_value = {"v": 1}
        self.fight.node_exits._node_continue_born_pos_override.return_value = (1, 2, 3)
        self.fight.scene_state._current_scene_logic_id.return_value = 55
        self.ready._ready_continue_vars()
        self.ready._ready_continue_position()
        self.assertEqual(self.fight.room_sync_vars, {(100, 1): {"v": 1}})
        self.fight.scene_state._push_set_sync_var.assert_called_once_with("v", 1)
        self.fight.scene_sync._push_born_position.assert_called_once_with(1, 2, 3)
        self.assertEqual(self.fight._born_pos_override_applied_slids, {55})

    # A resume that was bounced back from a room moves the hero to that room's exit position, or says there is none.
    def test_hazard_redirect(self):
        self.fight._pending_hazard_redirect_room_id = 20
        self.ready._ready_hazard_redirect()
        self.fight.scene_sync._push_born_position.assert_called_once_with(1, 2)
        self.fight._pending_hazard_redirect_room_id = 21
        self.ready._ready_hazard_redirect()
        self.assertEqual(self.fight.scene_sync._push_born_position.call_count, 1)
        self.assertIsNone(self.fight._pending_hazard_redirect_room_id)

    # A run that continues in chapter 3 brings its sub hero back; a failure is logged.
    def test_sub_hero(self):
        self.fight._run_is_genuine_continue = True
        self.fight._ch3_node_id = 4
        self.fight.squad._push_ch3_sub_hero_join.side_effect = ValueError("z")
        self.ready._ready_sub_hero()
        self.assertTrue(any("sub-hero join push failed: z" in line for line in self.fight.lines()))

    # Doors the room's script opened before are opened again, and the room is marked as passed.
    def test_reopen_doors(self):
        self.fight._appoint_tp_dirs_opened = {(100, 1): {2: "pk"}}
        self.ready._ready_reopen_doors()
        self.assertTrue(self.fight.fight_end_seen)
        self.fight.transitions._push_room_pass_status.assert_called_once_with(1)
        self.fight.transitions._push_create_tp_point.assert_called_once_with("pk", 2)

    # A resumed run queues the timelines and modules to replay on later heartbeats.
    def test_replay_timelines(self):
        self.fight._log_authoritative = True
        self.fight._replay_reversible_tl = {(100, 1): True}
        self.fight._replay_reversible_tl_post = {(100, 1): True}
        self.fight._replay_rerun_func_modules = True
        self.fight._replay_net_flips = True
        self.ready._reversible_tl_repushes = 4
        with mock.patch("time.time", return_value=10.0):
            self.ready._ready_replay_timelines()
        self.assertEqual((self.fight._reversible_tl_pending, self.fight._reversible_tl_post_pending), (4, True))
        self.assertEqual((self.fight._resume_chain_ready_at, self.fight._rerun_fm_at_hb, self.fight._net_flip_at_hb), (15.0, 3, 2))

    # The answer tells a side story fight's running time; other fights say zero.
    def test_answer_time(self):
        self.stage(13)
        self.fight.machine = mock.Mock()
        self.fight._indep_fight_start_time = 1.0
        self.fight.scene_state._indep_elapsed.return_value = 42
        self.ready._ready_answer(7, 5)
        self.assertEqual(self.fight.replies[0][2]["in_fight_sec"], 42)

    # The battle task is pushed when the run has none, or in a dialogue room; a failure is logged.
    def test_battle_task(self):
        self.fight.current_task_id = 5
        self.ready._ready_battle_task()
        self.fight.task_banner._push_battle_task.assert_not_called()
        self.fight.current_room_num = 3
        self.ready._ready_battle_task()
        self.fight.task_banner._push_battle_task.assert_called_once_with()
        self.fight.task_banner._push_battle_task.side_effect = ValueError("t")
        self.ready._ready_battle_task()
        self.assertTrue(any("battle_task push failed: t" in line for line in self.fight.lines()))

    # A pending chapter 1 settle is pushed once, a pending chapter 2 one runs its bookkeeping once.
    def test_flush_settle(self):
        STORE.get_pending_settle.return_value = {"node_id": 3, "tag": "t"}
        self.fight.scope = "ch1"
        self.ready._ready_flush_settle_ch1()
        self.ready._ready_flush_settle_ch1()
        self.fight.node_exits._do_node_exit_settle_push.assert_called_once_with({"node_id": 3, "tag": "t", "via": "resume-flush"})
        self.fight._node_save_pushed_this_session.clear()
        self.fight.scope = "ch2"
        self.ready._ready_flush_settle_ch2()
        self.fight.node_exits._do_ch2_node_exit_bookkeeping.assert_called_once_with({"node_id": 3, "tag": "t"})

    # A room is audited when the hero enters it, once.
    def test_audit_room(self):
        self.ready._ready_audit_room()
        self.ready._ready_audit_room()
        self.assertEqual(self.fight.audited, [("enter_room", {"logic_num": 10})])

    # Each stage mode starts its own clock and shows its tower marks, and a failure of the marks is logged.
    def test_mode_clocks(self):
        cases = [(11, "_ex_fight_start_time", "_ready_ex"), (21, "_material_fight_start_time", "_ready_material"),
                 (25, "_boss_fight_start_time", "_ready_boss"), (26, "_version_episode_fight_start_time", "_ready_stellar"),
                 (15, "_buddy_tryout_fight_start_time", "_ready_buddy_tryout"), (14, "_trial_fight_start_time", "_ready_trial"),
                 (12, "_weekly_fight_start_time", "_ready_weekly")]
        for stage, clock, method in cases:
            self.fight.fight_end_seen = True
            self.stage(stage)
            with mock.patch("time.time", return_value=50.0):
                getattr(self.ready, method)()
            self.assertEqual(getattr(self.fight, clock), 50.0, method)
        self.fight.scene_state._push_tower_mark_statuses.assert_called_with(False)
        self.fight.combat._weekly_push_stage_buffs.assert_called_once_with()
        self.assertFalse(self.fight.fight_end_seen)
        self.stage(11)
        self.fight.scene_state._push_tower_mark_statuses.side_effect = ValueError("m")
        self.ready._ready_ex()
        self.assertTrue(any("EX tower_mark_statuses push failed" in line for line in self.fight.lines()))

    # A Brute Force fight starts its clock, and the run's clock on the first floor only.
    def test_brute_force(self):
        self.stage(22)
        with mock.patch("time.time", return_value=50.0):
            self.ready._ready_brute_force()
        self.assertEqual((self.fight._infinite_fight_start_time, self.fight._infinite_run_start_time), (50.0, 50.0))
        self.fight._infinite_floor_idx = 2
        with mock.patch("time.time", return_value=60.0):
            self.ready._ready_brute_force()
        self.assertEqual((self.fight._infinite_fight_start_time, self.fight._infinite_run_start_time), (60.0, 50.0))

    # A Tome fight restores its run, seeds a quick fight and sets the timers of the ultimate refresh and the re-cast.
    def test_tome(self):
        self.stage(23)
        tome = self.fight.tome
        tome._curse_restore_done = True
        tome._curse_restored = False
        tome._curse_quick_seeded = True
        tome._ult_refresh_pending = True
        tome._ult_refresh_due_at = None
        tome._curse_recast_pending = True
        with mock.patch("time.time", return_value=100.0):
            self.ready._ready_tome()
        tome._curse_restore_snapshot.assert_called_once_with()
        tome._curse_seed_quick_build.assert_called_once_with()
        self.assertEqual((tome._curse_quick_fight_start, tome._ult_refresh_due_at, tome._curse_recast_due_at), (100.0, 102.0, 102.5))
        self.assertFalse(tome._curse_recast_pending)
        tome._push_curse_data.assert_called_once_with()

    # A Head Librarian stage clears its tallies and sets the God skill by its difficulty.
    def test_librarian(self):
        self.stage(27)
        self.ready._ready_librarian()
        self.fight.squad._push_scene_skill.assert_called_once_with(3001039, 8)
        self.fight.squad._push_enable_god_skill.assert_called_once_with(True)
        self.assertEqual(self.fight._linear_blow_count, 0)

    # An independent stage starts its clock, unless a side story machine already runs it, and tells the machine.
    def test_independent(self):
        self.stage(13)
        self.fight.machine = mock.Mock()
        self.fight._indep_fight_start_time = 9.0
        self.ready._ready_independent()
        self.assertEqual(self.fight._indep_fight_start_time, 9.0)
        self.fight.machine.on_scene_ready.assert_called_once_with()
        self.fight.machine = None
        with mock.patch("time.time", return_value=70.0):
            self.ready._ready_independent()
        self.assertEqual(self.fight._indep_fight_start_time, 70.0)

    # The tallies of the fight start anew, and Brute Force and minesweeper fights get their buffs.
    def test_tallies_and_buffs(self):
        self.fight._damage_tally = {1: 2}
        self.ready._ready_reset_tallies()
        self.assertEqual(self.fight._damage_tally, {})
        self.assertEqual(self.fight._died_hero_uuids, set())
        self.fight.training._train_new.assert_called_once_with(True)
        self.stage(22)
        self.ready._ready_infinite_buffs()
        self.fight.combat._apply_infinite_entry_buffs.assert_called_once_with()
        self.stage(16)
        self.ready._ready_minesweeper_buffs()
        self.fight.combat._apply_minesweeper_buffs.assert_called_once_with()

    # An unlocked chest of the room that was not yet opened is unlocked again; the solved quiz chest is shown and its NPC removed.
    def test_room_chests(self):
        STORE.get_unlocked_box_ids.return_value = [31, 32]
        STORE.get_opened_box_ids.return_value = []
        self.fight.scene_sync._room_guide_chest.return_value = {"chest_id": 5, "prop_npc_id": 6}
        self.fight._forever_vars = {(100, 1): {"5"}}
        self.ready._ready_room_chests()
        self.fight.scene_state._push_episode_box_state.assert_called_once_with(31, True)
        self.fight.scene_sync._push_remove_functional_npc.assert_called_once_with(6)
        self.fight.scene_sync._push_guide_chest.assert_called_once_with(5, "NPC1")

    # Backtracking into a cleared room puts back the NPCs not talked to, and the first visit's NPC unless its marker is set.
    def test_restore_npcs(self):
        self.fight.scope = "ch1"
        self.fight.room_sync_vars = {(100, 1): {"first_enter": True}}
        self.fight._room_func_npcs = {(100, 1): {9: {"pos_key": "q", "rotation": 1, "name": None}}}
        self.ready._ready_restore_npcs()
        self.assertEqual([call.args[0] for call in self.fight.scene_sync._push_add_functional_npc.call_args_list], [8, 9])
        self.fight.scene_sync.reset_mock()
        self.fight._interacted_npc_ids = {(100, 1, 9)}
        self.fight.scene_state._current_scene_vars.return_value = {"done": True}
        self.ready._ready_restore_npcs()
        self.fight.scene_sync._push_add_functional_npc.assert_not_called()

    # A room that is not cleared, or a replayed one, restores nothing outside the chapter runs.
    def test_restore_npcs_not_cleared(self):
        self.fight._room_func_npcs = {(100, 1): {9: {"pos_key": "q", "rotation": 1}}}
        self.ready._ready_restore_npcs()
        self.fight._cleared_rooms = {(100, 1)}
        self.fight.current_room_num = 2
        self.ready._ready_restore_npcs()
        self.fight.scene_sync._push_add_functional_npc.assert_not_called()

    # The maze that was left by a punishment room is finished on landing: its route is unlocked and saved, and the task advances.
    def test_maze_completion(self):
        self.fight._pending_maze_completion = (100, 7)
        self.fight.current_task_id = 101101
        self.ready._ready_maze_completion()
        self.fight.transitions._push_update_lock_info.assert_called_once_with(1, 2, True)
        STORE.set_route_status.assert_called_once_with("a", 100, 1, 2, True)
        self.assertEqual(self.fight.first("gs2c_battle_task_list")["mark_task"], 101102)
        self.assertEqual((self.fight.current_task_id, self.fight._pending_maze_completion), (101102, None))
        self.assertEqual([kind for kind, _ in self.fight.audited], ["route_status", "task"])

    # The God skill is sent to a chapter run that has it, or to a first chapter run whose pendant room is cleared, else skipped.
    def test_god_skill(self):
        self.fight._known_god_skill_level = 3
        self.fight._ch2_node_id = 4
        self.ready._ready_god_skill()
        self.fight.squad._push_scene_skill.assert_called_once_with(3001039, 3)
        self.fight._ch2_node_id = None
        self.ready._ready_god_skill()
        self.assertEqual(self.fight.squad._push_scene_skill.call_count, 1)
        self.fight._cleared_rooms = {(100, 4)}
        self.ready._ready_god_skill()
        self.assertEqual(self.fight.squad._push_scene_skill.call_count, 2)

    # A maze's progress and its right door are pushed in a room that has a right door.
    def test_maze_progress(self):
        self.fight.current_room_num = 3
        self.fight.transitions._maze_ref_room_num.return_value = 3
        self.fight.transitions._maze_progress_push_kwargs.return_value = {}
        self.ready._ready_maze_progress()
        self.fight.transitions._push_update_maze_data.assert_called_once_with()
        self.fight.transitions._push_navigator_effect.assert_called_once_with("tp2", is_open=True)

    # A room that ended its fight opens, in a maze room that was added through its own push.
    def test_room_open_after_fight(self):
        self.fight.fight_end_seen = True
        self.run_ready()
        self.fight.transitions._push_room_pass_status.assert_called_with(1)
        self.fight.transitions._push_maze_room_open.assert_not_called()
        self.fight.current_room_num = 9
        self.run_ready()
        self.fight.transitions._push_maze_room_open.assert_called_once_with(100, 9)


if __name__ == "__main__":
    unittest.main()
