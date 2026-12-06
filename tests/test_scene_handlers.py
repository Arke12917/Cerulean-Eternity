# Tests of the scene call handlers that save room state, take reports and follow stories (room_scripts/fight_saves and its parts).

import sys
import types
import unittest
from unittest import mock

import support

# The made-up stage lists: stage 30 is a boss stage, 31 a side story stage, 32 a weekly stage and 33 a trial stage.
STAGE_ROUTES = support.stub("features.story_data.routes", EX={34}, WEEKLY={32}, TRIAL={33})
# The made-up side story machine module: its task calls.
SIDESTORY_MACHINE = support.stub("features.stage_machines.side_story_machine", TASK_METHODS={"task_call"})
# The made-up side story data: its stages.
SIDESTORY = support.stub("sidestory", STAGES={31})
# The made-up maze tables: room (1, 9) is a replay room, and room (1, 3) has an escort flag.
MAZES = support.stub("features.story_mazes.data", FRESH_ENTRY_ROOMS={(1, 9)}, ESCORT_FLAGS={(1, 3): ("esc",)})
# The made-up scene index: scene "S" has a reversible timeline.
INDEX = support.stub("features.room_scripts.index", REVERSIBLE_TIMELINES={"S": {"tl": {"path": "P/tl", "plat": "pl", "rewind": 1}}})
# The made-up scene walker, which names a timeline by the last part of its path.
WALK = support.stub("features.room_scripts.walk", timeline_key=lambda path: path.split("/")[-1])
# The made-up kinds of events.
KINDS = support.stub("features.room_scripts.kinds", Event=types.SimpleNamespace(STORY_BEGIN=1, STORY_END=2, PLAY_TIMELINE_END=3))
# The made-up finish condition numbers.
ROOMS = support.stub("features.fight_rooms.data", FINISH_STORY_BEGIN=8, FINISH_STORY_END=5, FINISH_TIMELINE_END=7)
# The made-up chapter 3 data: node 4 is followed by a gap.
CH3 = support.stub("features.story_data.chapter3", STORY=types.SimpleNamespace(gap_after={4: True}))
# The made-up storage, which records what is saved.
STORE = mock.Mock()
# The made-up co-op lobby, which records the relays.
COOP = mock.Mock()
# What the real modules are replaced with.
STUBS = {
    "features.story_data.routes": STAGE_ROUTES, "features.story_data.sidestory": SIDESTORY, "features.stage_machines.side_story_machine": SIDESTORY_MACHINE, "features.story_mazes.data": MAZES,
    "features.room_scripts.index": INDEX, "features.room_scripts.walk": WALK, "features.room_scripts.kinds": KINDS,
    "features.fight_rooms.data": ROOMS, "features.story_data.chapter3": CH3, "state_store": STORE, **support.coop_stubs(COOP),
    "features.material_stages.data": support.stub("features.material_stages.data", STAGES={35}),
    "features.head_librarian.data": support.stub("features.head_librarian.data", STAGES={36}),
    "features.boss_challenge.data": support.stub("features.boss_challenge.data", STAGES={30}),
    "core.seri": support.stub("core.seri", pack=lambda *args: args, unpack=lambda value: value),
}
# The modules of the three classes, which are forgotten around the import.
MODULES = ["features.room_scripts.fight_saves", "features.fight_connection.fight_reports", "features.room_scripts.fight_story_events"]
support.forget(*MODULES, *STUBS)
with mock.patch("builtins.print"):
    fight_saves = support.import_with("features.room_scripts.fight_saves", STUBS)    # the module under test
support.forget(*MODULES)


# A made-up fight session holding the room and the state the handlers keep.
class FakeFight(support.RecordingPlayer):
    _TRAIN_RESET_VAR = "reset"    # the marker of a respawned dummy
    _TRAIN_FILL_COMBO_VAR = "combo"    # the marker that fills the combo meter
    _TRAIN_FILL_ULT_VAR = "ult"    # the marker that fills the ultimate

    # Starts on floor 1, room 2 of stage 30 with nothing saved.
    def __init__(self):
        super().__init__("a")
        self.current_floor_id = 1    # the floor
        self.current_room_num = 2    # the room
        self.current_point_id = 30    # the stage
        self.audited = []    # the audit events
        self.gate = None    # the gate session
        self.machine = None    # the side story machine
        self.room_sync_vars = {}    # the room variables
        self.tower_sync_vars = {}    # the tower variables
        self._forever_vars = {}    # the forever variables
        self._scene_obj_visible = {}    # the saved object visibility
        self._replay_removed_areas = {}    # the removed areas
        self._hud_stop_use_time = None    # the HUD stop time
        self._indep_fight_start_time = None    # the stage clock start
        self._indep_paused_at = None    # when the clock was paused
        self._weekly_wave_start = None    # the weekly wave start
        self._trial_wave_start = None    # the trial wave start
        self._weekly_ct_start = None    # the weekly clock start
        self._weekly_pause_total = 0.0    # the weekly pauses
        self._weekly_pause_since = None    # when the weekly pause began
        self._weekly_last_kill = None    # the weekly last kill
        self._linear_blow_count = 0    # the hits taken
        self._story_active = False    # whether a story plays
        self._pending_node_exit = None    # the node exit held back
        self._pending_node_exit_defer_started = None    # when it was held
        self._pending_ch3_shared_boundary_room = None    # the chapter 3 room held back
        self._pending_ch3_shared_boundary_defer_started = None    # when it was held
        self._ch3_node_id = None    # the chapter 3 node
        self._cleared_rooms = set()    # the rooms cleared
        self.fight_end_seen = False    # whether the fight ended
        self.scene_state = mock.Mock(_current_scene_logic_id=lambda: "S", _indep_elapsed=lambda: 7)    # the scene state
        self.scene_sync = mock.Mock()    # the scene sync
        self.scene_sync._sceneobj_onenter_managed.return_value = False
        self.node_exits = mock.Mock()    # the node exits
        self.node_exits._node_continue_recovery_vars.return_value = {}
        self.training = mock.Mock()    # the training room
        self.training._is_training_fight.return_value = False
        self.transitions = mock.Mock()    # the room transitions
        self.task_banner = mock.Mock()    # the battle task banner
        self.tome = types.SimpleNamespace(_curse_hp_pushed_early=False, _curse_push_saved_hp_early=mock.Mock())    # the Tome state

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

    # The run audit, which is this made-up session itself, as it records the audit calls.
    @property
    def run_audit(self):
        return self

    # Records an audit event.
    def _audit(self, kind, data=None):
        self.audited.append((kind, data))

    # Records a fired scene event.
    def _audit_event_fired(self, kind, **keywords):
        self.audited.append(("fired", kind, keywords))


# A made-up scene call: its method and the packed arguments, which `seri.unpack` returns as they are.
def call(method, *args):
    return types.SimpleNamespace(method=method, request=types.SimpleNamespace(body={"pack_args": list(args)}))


# The handlers that save room state.
class SavesTest(unittest.TestCase):
    # Starts the scene saves on a fresh fight.
    def setUp(self):
        STORE.reset_mock()
        self.fight = FakeFight()
        self.saves = fight_saves.SceneSaves(self.fight)

    # A moved platform and a hidden effect are audited; other kinds, other methods and missing fields are only logged.
    def test_save_scene_data(self):
        self.saves._scene_save_scene_data(call("save_scene_data", "plat", {"name": "p", "anim": "a", "is_move": 1}))
        self.saves._scene_save_scene_data(call("save_scene_data", "effect_status_obj", {"effect_name": "e"}))
        self.saves._scene_save_scene_data(call("save_scene_data", "other", {}))
        self.saves._scene_save_scene_data(call("other"))
        self.assertEqual(self.fight.audited, [("plat", {"name": "p", "anim": "a", "is_move": True}), ("effect_status", {"effect_name": "e"})])
        self.assertIn("unhandled sub_action", self.fight.lines()[-1])

    # A removed area is saved once for the room and remembered for the replay.
    def test_auto_save(self):
        for _ in range(2):
            self.saves._scene_auto_save_scene_data(call("auto_save_scene_data", "remove_area", {"key": "k", "tag": "t"}))
        STORE.mark_area_removed.assert_called_with("a", 1, 2, "k", "t")
        self.assertEqual(self.fight._replay_removed_areas, {(1, 2): [{"key": "k", "tag": "t"}]})
        self.saves._scene_auto_save_scene_data(call("auto_save_scene_data", "remove_area", {"tag": "t"}))
        self.assertIn("no usable key", self.fight.lines()[-1])
        self.saves._scene_auto_save_scene_data(call("auto_save_scene_data", "other", None))
        self.assertIn("unhandled sub_action", self.fight.lines()[-1])

    # Object visibility is saved for a room; a replay room and a wall the entry events manage are left to the client.
    def test_sceneobj_visible(self):
        self.saves._scene_save_sceneobj_visible(call("save_sceneobj_visible", "Obj", True))
        self.assertEqual(self.fight._scene_obj_visible, {(1, 2): {"Obj": {"visible": True}}})
        STORE.persist_scene_obj.assert_called_once_with("a", 1, 2, "Obj", True)
        self.fight.current_room_num = 9
        self.saves._scene_save_sceneobj_visible(call("save_sceneobj_visible", "Obj2", True))
        self.assertNotIn((1, 9), self.fight._scene_obj_visible)
        self.fight.current_room_num = 2
        self.fight.scene_sync._sceneobj_onenter_managed.return_value = True
        self.saves._scene_save_sceneobj_visible(call("save_sceneobj_visible", "Wall", True))
        self.fight.scene_sync._push_clear_onenter_managed_walls.assert_called_once_with()
        self.saves._scene_save_sceneobj_visible(call("save_sceneobj_visible", None, True))
        self.assertIn("unusable pack_args", self.fight.lines()[-1])

    # An obstacle is audited by its key or its tag.
    def test_obstacle(self):
        self.saves._scene_actvie_obstacle(call("actvie_obstacle", "k", "t", 1))
        self.saves._scene_actvie_obstacle(call("actvie_obstacle", None, "t", 0))
        self.saves._scene_actvie_obstacle(call("actvie_obstacle", None, None, 0))
        self.assertEqual(self.fight.audited, [("obstacle", {"key": "k", "tag": "t", "active": True}),
                                              ("obstacle", {"key": None, "tag": "t", "active": False})])

    # A route that opens or closes is saved, audited and pushed to the game when the gate is there.
    def test_route_status(self):
        self.saves._scene_set_route_status(call("set_route_status", 3, 4, 1))
        self.assertIn("NO live gate session", self.fight.lines()[-1])
        self.fight.gate = types.SimpleNamespace(fight_link=mock.Mock())
        self.saves._scene_set_route_status(call("set_route_status", 3, 4, 0))
        STORE.set_route_status.assert_called_with("a", 1, 3, 4, False)
        self.fight.gate.fight_link.push_lock.assert_called_once_with(3, 4, False)
        self.saves._scene_set_route_status(call("set_route_status", 3))
        self.assertIn("unusable", self.fight.lines()[-1])

    # A sync variable is stored for the room, or for the tower, and saved unless it is an escort gate that re-arms.
    def test_sync_save_var(self):
        self.saves._scene_set_sync_save_var(call("set_sync_save_var", "k", 5, False))
        self.saves._scene_set_sync_save_var(call("set_sync_save_var", "t", 6, True))
        self.assertEqual(self.fight.room_sync_vars, {(1, 2): {"k": 5}})
        self.assertEqual(self.fight.tower_sync_vars, {"t": 6})
        self.assertEqual(STORE.persist_scene_var.call_count, 2)
        self.fight.current_room_num = 3
        self.saves._scene_set_sync_save_var(call("set_sync_save_var", "esc", 1, False))
        self.assertEqual(STORE.persist_scene_var.call_count, 2)
        self.assertIn("NOT persisted", self.fight.lines()[-1])
        self.saves._scene_set_sync_save_var(call("set_sync_save_var", 5, 1, False))
        self.assertIn("no usable key", self.fight.lines()[-1])

    # A variable set again to the value it already holds is not logged, saved or audited again (a script that sets one every frame).
    def test_sync_save_var_unchanged(self):
        self.saves._scene_set_sync_save_var(call("set_sync_save_var", "k", True, True))
        self.saves._scene_set_sync_save_var(call("set_sync_save_var", "r", True, False))
        lines, saved = len(self.fight.lines()), STORE.persist_scene_var.call_count
        for _ in range(3):
            self.saves._scene_set_sync_save_var(call("set_sync_save_var", "k", True, True))
            self.saves._scene_set_sync_save_var(call("set_sync_save_var", "r", True, False))
        self.assertEqual((len(self.fight.lines()), STORE.persist_scene_var.call_count), (lines, saved))
        self.saves._scene_set_sync_save_var(call("set_sync_save_var", "k", False, True))
        self.assertEqual(STORE.persist_scene_var.call_count, saved + 1)
        self.saves._scene_set_sync_save_var(call("set_sync_save_var", "r", 1, False))
        self.assertEqual(STORE.persist_scene_var.call_count, saved + 2)

    # The training room's markers act on the training room instead of storing a variable.
    def test_sync_save_var_training(self):
        self.fight.training._is_training_fight.return_value = True
        self.saves._scene_set_sync_save_var(call("set_sync_save_var", "reset", 1, False))
        self.fight.training._train_reset.assert_called_once_with()
        self.saves._scene_set_sync_save_var(call("set_sync_save_var", "combo", 1, False))
        self.fight.training._train_fill.assert_called_once_with("combo")
        self.assertEqual(self.fight.room_sync_vars, {})

    # The variable that fills the training room's meters fills them, and a failing fill is logged.
    # Outside the training room it is a plain variable.
    def test_sync_save_var_training_fill(self):
        self.fight.training._is_training_fight.return_value = True
        self.fight.training._train_fill.side_effect = RuntimeError("fill")
        self.saves._scene_set_sync_save_var(call("set_sync_save_var", "ult", 1, False))
        self.assertTrue(any("training room fill failed: fill" in line for line in self.fight.lines()))
        self.assertEqual(self.fight.room_sync_vars, {})
        STORE.persist_scene_var.assert_not_called()
        self.fight.training._is_training_fight.return_value = False
        self.saves._scene_set_sync_save_var(call("set_sync_save_var", "reset", 1, False))
        self.fight.training._train_reset.assert_not_called()
        self.assertEqual(self.fight.room_sync_vars, {(1, 2): {"reset": 1}})

    # A stored variable is logged with its scope and audited with its kind, and a call that cannot be read is logged.
    def test_sync_save_var_logs_and_audits(self):
        self.saves._scene_set_sync_save_var(call("set_sync_save_var", "k", 5, False))
        self.saves._scene_set_sync_save_var(call("set_sync_save_var", "t", 6, True))
        lines = self.fight.lines()
        self.assertTrue(any("stored room-scoped for room_num=2: k=5" in line for line in lines))
        self.assertTrue(any("stored TOWER-WIDE (ValidInTower=true): t=6" in line for line in lines))
        self.assertEqual([entry for entry in self.fight.audited if entry[0] == "scene_var"],
                         [("scene_var", {"name": "k", "value": 5, "kind": "custom"}),
                          ("scene_var", {"name": "t", "value": 6, "kind": "tower"})])
        broken = types.SimpleNamespace(method="set_sync_save_var", request=types.SimpleNamespace(body={"pack_args": 5}))
        self.saves._scene_set_sync_save_var(broken)
        self.assertIn("set_sync_save_var pack_args decode failed", self.fight.lines()[-1])

    # A node's recovery variable that the client sets again is forced back and pushed.
    def test_sync_save_var_recovery(self):
        self.fight.node_exits._node_continue_recovery_vars.return_value = {"k": 1}
        self.saves._scene_set_sync_save_var(call("set_sync_save_var", "k", 2, False))
        self.assertEqual(self.fight.room_sync_vars, {(1, 2): {"k": 1}})
        self.fight.scene_state._push_set_sync_var.assert_called_once_with("k", 1)
        STORE.persist_scene_var.assert_not_called()

    # A custom variable is stored for the room or tower and saved unless temporary; a replay room keeps none.
    def test_custom_variable(self):
        self.saves._scene_set_custom_variable_etc(call("set_custom_variable", "c", 0, 0))
        self.saves._scene_set_custom_variable_etc(call("set_custom_variable", "tw", 0, 1))
        self.saves._scene_set_custom_variable_etc(call("set_custom_variable", "tmp", 1, 0))
        self.saves._scene_set_custom_variable_etc(call("set_forever_variable", "f"))
        self.assertEqual(self.fight.room_sync_vars, {(1, 2): {"c": True, "tmp": True}})
        self.assertEqual(self.fight.tower_sync_vars, {"tw": True})
        self.assertEqual(self.fight._forever_vars, {(1, 2): {"f"}})
        self.assertEqual([c.args[4:] for c in STORE.persist_scene_var.call_args_list],
                         [(True, "custom"), (True, "tower"), (True, "forever")])
        self.fight.current_room_num = 9
        self.saves._scene_set_custom_variable_etc(call("set_custom_variable", "x", 0, 0))
        self.assertNotIn((1, 9), self.fight.room_sync_vars)
        self.saves._scene_set_custom_variable_etc(call("set_custom_variable", None))
        self.assertIn("no usable variable name", self.fight.lines()[-1])

    # A finished reversible timeline is audited with its configured path, or as echoed when the scene does not know it.
    def test_reversible_timeline(self):
        self.saves._scene_on_reversible_timeline_end(call("on_reversible_timeline_end", "X/tl"))
        self.saves._scene_on_reversible_timeline_end(call("on_reversible_timeline_end", "X/other"))
        self.saves._scene_on_reversible_timeline_end(call("on_reversible_timeline_end", ""))
        self.assertEqual(self.fight.audited, [("reversible_timeline", {"path": "P/tl", "plat": "pl", "rewind": 1}),
                                              ("reversible_timeline", {"path": "X/other"})])


# The handlers that take reports.
class ReportsTest(unittest.TestCase):
    # Starts the scene saves on a fresh fight.
    def setUp(self):
        STORE.reset_mock()
        COOP.reset_mock()
        patch = mock.patch.dict(sys.modules, support.coop_stubs(COOP))
        patch.start()
        self.addCleanup(patch.stop)
        self.fight = FakeFight()
        self.saves = fight_saves.SceneSaves(self.fight)

    # Co-op calls go to the lobby and stop the other handlers; other calls pass.
    def test_coop(self):
        stop = self.saves._scene_coop_pos_etc(call("coop_pos", 1, 2))
        self.assertIsNotNone(stop)
        COOP.relay_pos.assert_called_once_with(self.fight, [1, 2])
        self.saves._scene_coop_pos_etc(call("coop_died"))
        COOP.relay_died.assert_called_once_with(self.fight)
        self.saves._scene_coop_pos_etc(call("coop_wave_failed", 3))
        COOP.relay_wave.assert_called_once_with(self.fight, [3], failed=True)
        self.assertIsNone(self.saves._scene_coop_pos_etc(call("other")))
        self.saves._scene_fight_end(call("fight_end"))
        COOP.relay_fight_end.assert_called_once()

    # A side story's task calls go to its machine and stop the other handlers.
    def test_any(self):
        self.assertIsNone(self.saves._scene_any(call("task_call")))
        self.fight.machine = mock.Mock()
        self.assertIsNotNone(self.saves._scene_any(call("task_call", 1)))
        self.fight.machine.on_task_call.assert_called_once()
        self.assertIsNone(self.saves._scene_any(call("other")))
        self.saves._scene_log_call(call("x"))
        self.assertIn("absorbed", self.fight.lines()[-1])
        lines = len(self.fight.lines())
        self.saves._scene_log_call(call("set_sync_save_var"))
        self.assertEqual(len(self.fight.lines()), lines)

    # The first attribute report of a Tome run pushes its saved hit points once; the report goes to the scene state.
    def test_check_attrs(self):
        self.saves._scene_check_attrs(call("check_attrs", 1, 0, {1: 5}))
        self.fight.scene_state._on_attr_report.assert_called_once_with(1, {1: 5})
        self.saves._scene_check_attrs_2(call("check_attrs"))
        self.saves._scene_check_attrs_2(call("check_attrs"))
        self.fight.tome._curse_push_saved_hp_early.assert_called_once_with()

    # The HUD stop time is kept only on stages that read the clear time from it, and only when positive.
    def test_stop_fight_time(self):
        self.saves._scene_stop_fight_time(call("stop_fight_time", 0, 12.5))
        self.assertEqual(self.fight._hud_stop_use_time, 12.5)
        self.fight._hud_stop_use_time = None
        self.saves._scene_stop_fight_time(call("stop_fight_time", 0, 0))
        self.fight.current_point_id = 99
        self.saves._scene_stop_fight_time(call("stop_fight_time", 0, 12.5))
        self.assertIsNone(self.fight._hud_stop_use_time)

    # A side story's stage clock is paused once when the game stops the fight time.
    def test_pause_clock(self):
        self.fight.current_point_id = 31
        self.fight._indep_fight_start_time = 1.0
        with mock.patch("time.time", return_value=50.0):
            self.saves._scene_stop_fight_time_2(call("stop_fight_time"))
            self.fight._indep_paused_at = 50.0
        with mock.patch("time.time", return_value=60.0):
            self.saves._scene_stop_fight_time_2(call("stop_fight_time"))
        self.assertEqual(self.fight._indep_paused_at, 50.0)

    # Starting the fight time sends the game its elapsed time and starts or resumes the clocks of the stages that keep them.
    def test_start_fight_time(self):
        with mock.patch("time.time", return_value=100.0):
            self.saves._scene_start_fight_time(call("start_fight_time"))
        self.assertEqual(self.fight.first("gs2c_call_scene")["pack_args"], (0,))
        self.fight.current_point_id = 31
        self.fight.machine = types.SimpleNamespace(stage_timer_started=False)
        with mock.patch("time.time", return_value=100.0):
            self.saves._scene_start_fight_time(call("start_fight_time"))
        self.assertEqual(self.fight._indep_fight_start_time, 100.0)
        self.fight._indep_paused_at = 105.0
        with mock.patch("time.time", return_value=110.0):
            self.saves._scene_start_fight_time(call("start_fight_time"))
        self.assertEqual((self.fight._indep_fight_start_time, self.fight._indep_paused_at), (105.0, None))
        self.assertEqual([body["pack_args"] for kind, body in self.fight.events if kind == "gs2c_call_scene"][-1], (7,))
        self.fight.current_point_id = 32
        self.fight.machine = None
        with mock.patch("time.time", return_value=120.0):
            self.saves._scene_start_fight_time(call("start_fight_time"))
        self.assertEqual(self.fight._weekly_wave_start, 120.0)

    # The weekly stage's clock starts, pauses, resumes and notes the last kill; other stages keep none.
    def test_weekly_clock(self):
        self.fight.current_point_id = 32
        with mock.patch("time.time", return_value=10.0):
            self.saves._scene_any_2(call("start_ct_timer"))
            self.saves._scene_any_2(call("combine_suspend_fight_time"))
        with mock.patch("time.time", return_value=14.0):
            self.saves._scene_any_2(call("combine_continue_fight_time"))
            self.saves._scene_any_2(call("wave_monster_all_killed"))
        self.assertEqual((self.fight._weekly_ct_start, self.fight._weekly_pause_total, self.fight._weekly_pause_since,
                          self.fight._weekly_last_kill), (10.0, 4.0, None, 14.0))
        self.fight.current_point_id = 30
        self.saves._scene_any_2(call("start_ct_timer"))
        self.assertEqual(self.fight._weekly_ct_start, 10.0)

    # The hits taken are counted by their number, at least one each.
    def test_blow_count(self):
        self.saves._scene_report_player_blow_cnt(call("report_player_blow_cnt", 3))
        self.saves._scene_report_player_blow_cnt(call("report_player_blow_cnt", "x"))
        self.saves._scene_report_player_blow_cnt(call("report_player_blow_cnt", 0))
        self.assertEqual(self.fight._linear_blow_count, 5)

    # A reported position is audited whether it is a list or a table; an unusable one is only logged.
    def test_position(self):
        self.saves._scene_report_position(call("report_position", [1, 2, 3]))
        self.saves._scene_report_position(call("report_position", {1: 4, 2: 5, 3: 6}))
        self.saves._scene_report_position(call("report_position", "bad"))
        self.assertEqual(self.fight.audited, [("hero_pos", {"x": 1, "y": 2, "z": 3}), ("hero_pos", {"x": 4, "y": 5, "z": 6})])
        self.assertIn("unusable payload", self.fight.lines()[-1])


# The story event handler.
class StoryTest(unittest.TestCase):
    # Starts the scene saves on a fresh fight.
    def setUp(self):
        self.fight = FakeFight()
        self.saves = fight_saves.SceneSaves(self.fight)

    # A story begin marks the story active, meets the finish condition and audits the event.
    def test_story_begin(self):
        self.fight.machine = mock.Mock()
        self.saves._scene_on_timeline_start_etc(call("on_story_begin", 41))
        self.assertTrue(self.fight._story_active)
        self.fight.machine.on_story_begin.assert_called_once_with(41)
        self.fight.scene_state._finish_event.assert_called_once_with(8, 41)
        self.assertEqual(self.fight.audited, [("fired", 1, {"story_id": 41})])

    # A timeline end meets its finish condition and is audited.
    def test_timeline_end(self):
        self.saves._scene_on_timeline_start_etc(call("on_timeline_end", "tl"))
        self.fight.scene_state._finish_event.assert_called_once_with(7, "tl")
        self.assertEqual(self.fight.audited, [("fired", 3, {"timeline": "tl"})])

    # A story end releases the node exit that waited for it, according to the kind of node.
    def test_story_end_releases_exit(self):
        self.fight._story_active = True
        self.fight.machine = mock.Mock()
        self.fight._pending_node_exit = {"node_id": 3, "tag": "t", "sc": True}
        self.saves._scene_on_timeline_start_etc(call("on_story_end", 41, 2))
        self.assertFalse(self.fight._story_active)
        self.fight.machine.do_node_exit.assert_called_once()
        for kind, method in (("ch2", "_do_ch2_node_exit_bookkeeping"), ("ch3", "_do_ch3_node_exit_bookkeeping")):
            self.fight._pending_node_exit = {"node_id": 3, "tag": "t", kind: True}
            self.saves._scene_on_timeline_start_etc(call("on_story_end", 41, 2))
            getattr(self.fight.node_exits, method).assert_called_once()
        self.fight._pending_node_exit = {"node_id": 3, "tag": "t"}
        self.saves._scene_on_timeline_start_etc(call("on_story_end", 41, 2))
        self.fight.node_exits._do_node_exit_settle_push.assert_called_once()
        self.assertIsNone(self.fight._pending_node_exit)
        self.fight.task_banner._check_event_task_completion.assert_called_with("story_end", story_id=41)

    # The same story end arriving twice re-pushes the settle once.
    def test_story_end_duplicate(self):
        self.fight._pending_node_exit = {"node_id": 3, "tag": "t"}
        self.saves._scene_on_timeline_start_etc(call("on_story_end", 41, 2))
        self.saves._scene_on_timeline_start_etc(call("on_story_end", 41, 2))
        self.saves._scene_on_timeline_start_etc(call("on_story_end", 41, 2))
        self.assertEqual(self.fight.node_exits._do_node_exit_settle_push.call_count, 2)

    # A chapter 3 room held at a shared boundary is released on the story end, with its doors unless the node ends there.
    def test_story_end_boundary_room(self):
        self.fight._pending_ch3_shared_boundary_room = (1, 5)
        self.saves._scene_on_timeline_start_etc(call("on_story_end", 41, 2))
        self.assertTrue(self.fight.fight_end_seen)
        self.assertIn((1, 5), self.fight._cleared_rooms)
        self.fight.transitions._push_room_pass_status.assert_called_once_with(1)
        self.fight.transitions._push_create_room_tp_points.assert_called_once_with()
        self.fight._pending_ch3_shared_boundary_room = (1, 6)
        self.fight._ch3_node_id = 4
        self.saves._scene_on_timeline_start_etc(call("on_story_end", 41, 2))
        self.fight.transitions._push_create_room_tp_points.assert_called_once_with()

    # Other methods and undecodable arguments change nothing.
    def test_ignored(self):
        self.saves._scene_on_timeline_start_etc(call("other"))
        self.saves._scene_on_timeline_start_etc(call("on_timeline_start"))
        self.assertEqual(self.fight.audited, [])


if __name__ == "__main__":
    unittest.main()
