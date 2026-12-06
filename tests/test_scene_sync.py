# Tests of what a fight tells the scene about its room (features/room_scripts/fight_scene_sync, fight_npcs, fight_vars).

import unittest
from unittest import mock

import support

# The made-up room tables: scene "S" has an NPC chain end, an NPC chest, repeatable NPCs, entry objects and settle areas.
INDEX = support.stub(
    "features.room_scripts.index", NPC_CHAIN_ENDS={"S": {5: "end"}}, NPC_CHESTS={"S": {5: {"chest_id": 70, "pos_key": "p", "prop_npc_id": 9}}},
    NPC_AFTER_EVENTS={"S": {5: "after"}}, REPEATABLE_NPCS={"S": (6,)}, ENTRY_OBJECTS={"S": ("Wall_a", "Door_b")},
    SETTLE_AREAS={"S": ("area1",)}, SCENE_EVENTS={"S": [{"Type": 0, "ConditionVariable": ""},
                                                                            {"Type": 1, "ConditionVariable": "v"}]})
# The made-up room script settings: "Wall" marks a wall, and room (10, 2) is a dialog room.
SETTINGS = support.stub("features.room_scripts.data", WALL_NAMES=("Wall",), DIALOG_ROOMS={(10, 2)})
# The made-up room script walker, which lists the actions of an event.
WALK = support.stub("features.room_scripts.walk", actions=lambda event: event.get("actions", []))
# The made-up kinds of events and actions.
KINDS = support.stub("features.room_scripts.kinds", Event=mock.Mock(FUNC_MODULE=3),
                     Action=mock.Mock(SET_SCENE_OBJ_VISIBLE=7, LOAD_PREFAB=8))
# The made-up maze tables: room (10, 9) is entered afresh and room (10, 3) has an escort flag.
MAZES = support.stub("features.story_mazes.data", FRESH_ENTRY_ROOMS={(10, 9)}, ESCORT_FLAGS={(10, 3): ("esc",)}, HINT_NPCS={(10, 2): 11},
                     REPEATABLE_PUZZLE_NPCS={(10, 2): (12,)})
# The made-up room tables of the fight: NPC 77 always drops item 5000.
ROOMS = support.stub("features.fight_rooms.data", FIXED_DROP_NPCS={77: 5000})
# The made-up chapter nodes, in which node 13 is the 13th of the run.
NODES = support.stub("features.chapter_nodes.data", NODE_CHAIN_INDEX={13: 2})
# The made-up storage, which records what is asked of it.
STATE = mock.Mock()
STATE.get_opened_box_ids.return_value = []
STATE.get_story_records.return_value = [{"room_id": 1, "story_id": 2}]
STATE.get_removed_areas.return_value = [{"key": "a", "tag": None}]
STATE.get_finished_node_ids.return_value = [13]
# The made-up account registry, which remembers an NPC left behind.
REGISTRY = support.stub("account_registry", LEAKED_NPCS={"a": {3, 4}})
# What the real modules are replaced with.
STUBS = {"features.room_scripts.index": INDEX, "features.room_scripts.data": SETTINGS, "features.room_scripts.walk": WALK,
         "features.room_scripts.kinds": KINDS, "features.story_mazes.data": MAZES, "features.fight_rooms.data": ROOMS,
         "features.chapter_nodes.data": NODES, "state_store": STATE, "account_registry": REGISTRY,
         "core.seri": support.stub("core.seri", pack=lambda *args: args)}
# The modules of the scene sync, which are forgotten around the import.
MODULES = ["features.room_scripts.fight_scene_sync", "features.room_scripts.fight_npcs", "features.room_scripts.fight_vars"]
support.forget(*MODULES, *STUBS)
with mock.patch("builtins.print"):
    scene_sync = support.import_with("features.room_scripts.fight_scene_sync", STUBS)    # the module under test
support.forget(*MODULES)


# A made-up fight session holding where the player is and what was replayed.
class FakeFight(support.RecordingPlayer):
    BATTLE_EPISODE_BOX_STATE_OPEN_INTERACTIVE = 2    # the chest state the real session has

    # Starts on floor 10, room 2, in scene "S", with nothing replayed.
    def __init__(self):
        super().__init__("a")
        self.scene_state = self    # the scene state, which here is the fake itself
        self.current_floor_id = 10    # the floor
        self.current_room_num = 2    # the room
        self.current_point_id = 1    # the stage
        self.scene = "S"    # the scene
        self._log_authoritative = False    # whether a sliced log is replayed
        self._replay_story_records = {5: 6}    # the sliced log's story records
        self._replay_removed_areas = {}    # the sliced log's removed areas
        self._replay_obstacles = {}    # the sliced log's obstacles
        self._replay_plats = {}    # the sliced log's platforms
        self._replay_effect_hidden = {}    # the sliced log's hidden effects
        self._replay_reversible_tl = {}    # the sliced log's reversible timelines
        self._replay_reversible_tl_post = {}    # the same, after the function module
        self._replay_net_flips = []    # the flips since the last room
        self._replay_rerun_func_modules = []    # the function modules to run again
        self._replay_server_save_npc = {}    # the NPCs the sliced log saved
        self._server_save_npc = {}    # the NPCs the server saved
        self._resume_entry_story_id = None    # the story to play on entering
        self._run_is_genuine_continue = False    # whether the run is a continue
        self._run_start_ci = 5    # where the run started in the chain
        self._session_fired_ev = set()    # the events fired
        self._wave_fm_recorded = set()    # the function modules recorded after a wave
        self._forever_vars = {}    # the forever variables
        self.room_sync_vars = {}    # the scene variables by room
        self.tower_sync_vars = {"t": 1}    # the tower-wide variables
        self._scene_obj_visible = {}    # the saved object visibility by room
        self._cleared_rooms = set()    # the rooms cleared
        self._room_func_npcs = {}    # the functional NPCs by room
        self._func_npc_drop_uuids = {}    # the drops of functional NPCs
        self._exhibition_npc_removed = set()    # the exhibition NPCs removed
        self._first_enter_recorded = set()    # unused here; the feature keeps its own
        self.scope = "ch3"    # the kind of run
        self.ss = None    # the side story machine
        self.audited = []    # the audit events
        self.node_exits = mock.Mock()    # the node exits
        self.node_exits._is_shared_boundary_settle_retry.return_value = False
        self.task_banner = mock.Mock()    # the battle task banner
        self.task_banner._room_in_task_phase.return_value = False
        self._ch2_node_id = None    # the chapter 2 node
        self._ch3_node_id = None    # the chapter 3 node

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
    def _audit(self, kind, data=None):
        self.audited.append((kind, data))

    # The stage machine, which is this made-up session itself, as it answers the calls.
    @property
    def stage_machine(self):
        return self

    # The side story machine.
    def _ss_machine(self):
        return self.ss


# The scene sync's behaviour.
class SceneSyncTest(unittest.TestCase):
    # Starts a scene sync on a fresh fight and forgets what the storage recorded.
    def setUp(self):
        STATE.reset_mock()
        STATE.get_opened_box_ids.return_value = []
        INDEX.SCENE_EVENTS = {"S": [{"Type": 0, "ConditionVariable": ""}, {"Type": 1, "ConditionVariable": "v"}]}
        self.fight = FakeFight()
        self.sync = scene_sync.SceneSync(self.fight)

    # The method names of the scene calls sent, in order.
    def calls(self):
        return [body["method"] for kind, body in self.fight.events if kind == "gs2c_call_scene"]

    # Story records come from the saved ones, or from the sliced log while one is replayed.
    def test_story_record(self):
        self.sync._push_story_record()
        self.assertEqual(self.fight.first("gs2c_story_record"), {"story_list": [{"room_id": 1, "story_id": 2}]})
        self.fight._log_authoritative = True
        self.sync._push_story_record()
        self.assertEqual([body for kind, body in self.fight.events if kind == "gs2c_story_record"][-1],
                         {"story_list": [{"room_id": 5, "story_id": 6}]})

    # The start position and the plain story calls are sent as they are.
    def test_plain_pushes(self):
        self.sync._push_born_position(1, 2, 3)
        self.assertEqual(self.fight.first("gs2c_born_position"), {"pos_list": [1.0, 2.0, 3.0]})
        self.sync._push_play_story(8)
        self.sync._push_run_func_module("m")
        self.sync._push_set_npc_level(4, 5)
        self.sync._push_remove_npc(4)
        self.assertEqual(self.calls(), ["play_story", "run_func_module", "set_npc_level", "remove_npc"])

    # The node entry story is played once and forgotten.
    def test_node_entry_story(self):
        self.sync._push_node_entry_story()
        self.assertEqual(self.calls(), [])
        self.fight._resume_entry_story_id = 77
        self.sync._push_node_entry_story()
        self.sync._push_node_entry_story()
        self.assertEqual(self.calls(), ["play_story"])
        self.assertIsNone(self.fight._resume_entry_story_id)

    # NPCs a previous connection left are removed once.
    def test_flush_leaked(self):
        self.sync._flush_leaked_npcs("login")
        self.assertEqual(self.calls(), ["remove_npc", "remove_npc"])
        self.sync._flush_leaked_npcs("login")
        self.assertEqual(len(self.calls()), 2)

    # The scene's NPC tables answer for the current scene, and nothing without one.
    def test_npc_tables(self):
        self.assertEqual(self.sync._func_npc_end_module(5), "end")
        self.assertEqual(self.sync._func_npc_post_module("5"), "after")
        self.assertEqual(self.sync._func_npc_terminal_chest(5), {"chest_id": 70, "pos_key": "p", "prop_npc_id": 9})
        self.assertEqual(self.sync._room_guide_chest(), {"npc_id": 5, "chest_id": 70, "pos_key": "p", "prop_npc_id": 9})
        self.fight.scene = None
        self.assertIsNone(self.sync._func_npc_end_module(5))
        self.assertIsNone(self.sync._room_guide_chest())

    # An NPC is repeatable when retained, a hint or puzzle NPC of the room, or listed for the scene.
    def test_repeatable(self):
        self.assertTrue(self.sync._is_repeatable_func_npc(11))
        self.assertTrue(self.sync._is_repeatable_func_npc(12))
        self.assertTrue(self.sync._is_repeatable_func_npc(6))
        self.assertFalse(self.sync._is_repeatable_func_npc(99))
        self.fight._choose_retained = {99}
        self.assertTrue(self.sync._is_repeatable_func_npc(99))

    # A guide chest is spawned unless it was opened, and a missing position is only logged.
    def test_guide_chest(self):
        self.sync._push_guide_chest(70, None)
        self.assertEqual(self.calls(), [])
        STATE.get_opened_box_ids.return_value = [70]
        self.sync._push_guide_chest(70, "p")
        self.assertEqual(self.calls(), [])
        STATE.get_opened_box_ids.return_value = []
        self.sync._push_guide_chest(70, "p")
        self.assertEqual(self.calls(), ["add_episode_box"])

    # A functional NPC is added with a drop list when it has a fixed drop, and its drops are remembered for the room.
    def test_add_functional_npc(self):
        self.sync._push_add_functional_npc(77, "pos", 0, False, {})
        self.assertEqual(self.calls(), ["add_functional_npc"])
        self.assertEqual(self.fight._func_npc_drop_uuids, {(10, 2, 77): {1}})
        self.sync._push_add_functional_npc(5, "pos", 0, False, {})
        self.assertEqual(len(self.fight._func_npc_drop_uuids), 1)

    # Removing a functional NPC is remembered.
    def test_remove_functional_npc(self):
        self.sync._push_remove_functional_npc(5)
        self.assertEqual(self.fight._exhibition_npc_removed, {5})
        self.assertEqual(self.calls(), ["remove_functional_npc"])

    # Tower and room variables are merged without the first-entry mark and the escort flags, and a fresh room sends none.
    def test_tower_vars(self):
        self.fight.room_sync_vars[(10, 2)] = {"first_enter": 1, "r": 2}
        self.sync._push_sync_tower_var()
        self.assertEqual(self.fight.first("gs2c_call_scene")["pack_args"], ({"t": 1, "r": 2},))
        self.fight.current_room_num = 9
        self.fight.events.clear()
        self.sync._push_sync_tower_var()
        self.assertEqual(self.fight.first("gs2c_call_scene")["pack_args"], ({"t": 1},))
        self.fight.current_floor_id, self.fight.current_room_num = 10, 9
        self.fight.tower_sync_vars = {}
        self.fight.events.clear()
        self.sync._push_sync_tower_var()
        self.assertEqual(self.calls(), [])

    # Forever variables are sent numbered, sorted by name, and not for a fresh room.
    def test_forever_vars(self):
        self.fight._forever_vars[(10, 2)] = {"b", "a"}
        self.sync._push_sync_forever_vars()
        self.assertEqual(self.fight.first("gs2c_call_scene")["pack_args"], ({"1": "a", "2": "b"},))

    # Removed areas come from the store, plus the dialog area of a trusted run and the settle areas of a boundary retry.
    def test_removed_areas(self):
        self.fight.scope = "ch1"
        self.sync._push_sync_remove_area()
        self.assertEqual(self.fight.first("gs2c_call_scene")["pack_args"],
                         ([{"key": "a", "tag": None}, {"key": "dialog2", "tag": None}],))
        self.fight.node_exits._is_shared_boundary_settle_retry.return_value = True
        self.sync._push_sync_remove_area()
        sent = [body for kind, body in self.fight.events if kind == "gs2c_call_scene"][-1]["pack_args"][0]
        self.assertIn({"key": "area1", "tag": None}, sent)
        STATE.get_removed_areas.return_value = []
        self.fight.scene = None
        self.fight.current_room_num = 5
        self.fight.node_exits._is_shared_boundary_settle_retry.return_value = False
        self.fight.events.clear()
        self.sync._push_sync_remove_area()
        self.assertEqual(self.calls(), [])

    # The replayed obstacles, platforms and hidden effects are only sent while a sliced log is replayed.
    def test_replayed_state(self):
        self.fight._replay_obstacles = {(10, 2): {"o": {"key": "k", "tag": "t", "active": True}}}
        self.fight._replay_plats = {(10, 2): {"p": {"name": "p", "anim": "a"}}}
        self.fight._replay_effect_hidden = {(10, 2): {"e"}}
        for push in (self.sync._push_sync_obstacles, self.sync._push_sync_plats, self.sync._push_sync_effect_hidden):
            push()
        self.assertEqual(self.calls(), [])
        self.fight._log_authoritative = True
        for push in (self.sync._push_sync_obstacles, self.sync._push_sync_plats, self.sync._push_sync_effect_hidden):
            push()
        self.assertEqual(self.calls(), ["actvie_obstacle", "sync_update_plat_moved", "sync_hide_scene_effect_status_obj"])

    # Reversible timelines are replayed to their last frame, and the net flips are played once and then forgotten.
    def test_reversible_timelines(self):
        self.fight._log_authoritative = True
        self.fight._replay_reversible_tl = {(10, 2): {"t1": {"plat": "x", "rewind": 1}}}
        self.fight._replay_reversible_tl_post = {(10, 2): {"t2": {}}}
        self.sync._push_sync_reversible_timelines()
        self.sync._push_sync_reversible_timelines(post=True)
        self.assertEqual([body["pack_args"] for kind, body in self.fight.events if kind == "gs2c_call_scene"],
                         [("t1", "x", 1, True), ("t2", "", 0, True)])
        self.fight._replay_net_flips = [{"path": "f", "plat": "", "rewind": 0}]
        self.sync._push_net_reversible_flips()
        self.sync._push_net_reversible_flips()
        self.assertEqual(len(self.calls()), 3)
        self.assertEqual(self.fight._replay_net_flips, [])

    # The server saved NPCs are sent merged with the replayed ones, skipping those with no resource and fresh rooms.
    def test_server_save_npc(self):
        self.fight._replay_server_save_npc = {(10, 2): {"a": {"res_id": 1}}}
        self.fight._server_save_npc = {(10, 2): {"b": {"res_id": 2}, "c": {"x": 3}}}
        self.sync._push_sync_server_save_npc()
        self.assertEqual(self.fight.first("gs2c_call_scene")["pack_args"], ({"a": {"res_id": 1}, "b": {"res_id": 2}},))

    # Saved object visibility is sent except for the objects the entry events manage, and a cleared room's walls are hidden.
    def test_object_visibility(self):
        self.fight._scene_obj_visible[(10, 2)] = {"Wall_a": {"visible": True}, "Other": {"visible": True}, "tl_Timeline": {"visible": False}}
        self.sync._push_sync_sceneobj_visible()
        self.assertEqual(self.fight.first("gs2c_call_scene")["pack_args"],
                         ({"Other": {"visible": True, "is_last_frame": False}, "tl_Timeline": {"visible": False, "is_last_frame": True}},))
        self.fight.events.clear()
        self.sync._push_clear_onenter_managed_walls()
        self.assertEqual(self.calls(), [])
        self.fight._cleared_rooms.add((10, 2))
        self.sync._push_clear_onenter_managed_walls()
        self.assertEqual(self.fight.first("gs2c_call_scene")["pack_args"], ({"Wall_a": {"visible": False, "is_last_frame": False}},))

    # A dialog room's puzzle state is restored only once its puzzle NPCs were spawned and the room is not cleared.
    def test_behavior_data(self):
        self.sync._push_behavior_data_restore()
        self.assertEqual(self.calls(), [])
        self.fight._room_func_npcs[(10, 2)] = {101211: 1}
        self.sync._push_behavior_data_restore()
        self.assertEqual(self.calls(), ["behavior_data"])
        self.fight._cleared_rooms.add((10, 2))
        self.sync._push_behavior_data_restore()
        self.assertEqual(len(self.calls()), 1)

    # Function modules recovered after a wave are run once.
    def test_rerun_modules(self):
        self.fight._replay_rerun_func_modules = ["m1", "m2"]
        self.sync._push_rerun_func_modules()
        self.assertEqual(self.calls(), ["run_func_module", "run_func_module"])
        self.assertEqual(self.fight._replay_rerun_func_modules, [])

    # Chapter 3 audits the events of a scene load, the first-entry ones once; the first load of a continue is skipped.
    def test_record_scene_load(self):
        self.sync._record_scene_load_events()
        self.assertEqual(self.fight.audited, [("event", {"ev": 0, "ca": -1})])
        self.fight.audited.clear()
        self.sync._record_scene_load_events()
        self.assertEqual(self.fight.audited, [])
        self.fight.room_sync_vars[(10, 2)] = {"v": True}
        self.sync._record_scene_load_events()
        self.assertEqual(self.fight.audited, [("event", {"ev": 1, "ca": -1})])
        self.fight._run_is_genuine_continue = True
        self.fight.audited.clear()
        self.sync._record_scene_load_events()
        self.assertEqual(self.fight.audited, [])

    # Other chapters record nothing for scene loads or wave clears.
    def test_record_other_chapters(self):
        self.fight.scope = "ch1"
        self.sync._record_scene_load_events()
        self.sync._record_wave_clear_func_modules()
        self.assertEqual(self.fight.audited, [])

    # A first entry seeds the visibility its events set and replays its loaded timelines once, for chapters 1 and 2 only.
    def test_first_entry(self):
        INDEX.SCENE_EVENTS["S"] = [{"Type": 0, "actions": [{"Type": 7, "ObjName": "Obj", "Visible": True},
                                                            {"Type": 8, "TimelineName": "tl", "IsPlay": False}]}]
        self.fight.scope = "ch1"
        self.fight.room_sync_vars[(10, 2)] = {"first_enter": True}
        self.sync._seed_first_enter_sceneobj_visible((10, 2))
        self.assertEqual(self.fight._scene_obj_visible[(10, 2)], {"Obj": {"visible": True}})
        self.sync._push_first_enter_load_prefabs((10, 2))
        self.sync._push_first_enter_load_prefabs((10, 2))
        self.assertEqual(self.fight.first("gs2c_call_scene")["pack_args"], ("tl", False))
        self.assertEqual(self.calls(), ["play_simple_timeline"])
        self.fight.scope = "ch3"
        self.sync._push_first_enter_load_prefabs((10, 2))
        self.assertEqual(len(self.calls()), 1)


if __name__ == "__main__":
    unittest.main()
