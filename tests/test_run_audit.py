# Tests of the run audit of a fight: the log it writes and the state it rebuilds from it (features/run_audit/fight_run_audit).

import types
import unittest
from unittest import mock

import support

# The made-up chapter 2 data: room 10 of chapter 2 finishes early and the map joins room 1 of floor 100 to room 10.
CH2 = support.stub("features.story_data.chapter2", PREMATURE_FINISH_ROOMS={99}, STORY=types.SimpleNamespace(map_connect={100: {1: {"logic_num": 99}}}))
# The made-up chapter 3 data: floor 200 is a multi-node floor, node 5 is on it, node 6 is on the plain floor 201.
CH3 = support.stub(
    "features.story_data.chapter3", MORPH_FLOORS={200}, room_owner=lambda floor, room: None,
    STORY=types.SimpleNamespace(
        node_floors={5: {"scene_map": 200, "first_room_num": 1, "first_room_id": 1, "last_room_id": 3}, 6: {"scene_map": 201}},
        nodes={5: {"chapter_node_story": 77}}, next_main={}))
# The made-up maze tables: room 3 of floor 100 is replayed by its maze.
MAZES = support.stub("features.story_mazes.data", REPLAYED_ROOMS={(100, 3)})
# The made-up room data: room 1 of floor 100 is the room 10, which no node owns, and room 1 of floor 201 is the room 11.
ROOMS = support.stub(
    "features.fight_rooms.data", CH1_OWNERS={}, CH2_OWNERS={}, ROOM_STORIES={}, ROOM_EVENTS={11: {"per_node_expected_wave_kills": {"6": 2}}},
    MAP_CONNECT={100: {1: {"logic_num": 10}, 2: {"logic_num": 12}}, 201: {1: {"logic_num": 11}}})
# The made-up chapter nodes: nodes 1 and 2 come in this order, and room 12 is the last room of node 1.
NODES = support.stub(
    "features.chapter_nodes.data", NODE_CHAIN_INDEX={1: 0, 2: 1}, LAST_ROOM_ID_TO_NODE={12: (1, "x")},
    _ch3_shared_first_room_pred=lambda node: None)
# The made-up chains of room events, which none of the tests use beyond their names.
CHAINS = support.stub("features.room_scripts.chains", PLAYER_EVENTS=set(), event_chain=lambda events, index: (set(), set()))
# The made-up room script settings: event type 3 is matched by the NPC id of an action, event type 4 by the NPC name.
SETTINGS = support.stub("features.room_scripts.data", EVENT_MATCH_FIELDS={3: ("NPCId", "npc_id"), 4: ("NPCName", "npc_name")})
# The made-up room index, with no scene events, behavior rooms or timelines until a test sets them.
INDEX = support.stub(
    "features.room_scripts.index", SCENE_EVENTS={}, CONTINUE_ROOMS=set(), FINISH_VARIABLES={}, ENTRY_OBJECTS={}, BEHAVIOR_ROOMS=set(),
    POST_WAVE_MODULES={}, SETTLE_AREAS={}, ONCE_MONSTER_AREAS={}, REVERSIBLE_TIMELINES={})
# The made-up kinds of room events and actions: only their numbers matter.
KINDS = support.stub(
    "features.room_scripts.kinds", Event=types.SimpleNamespace(FUNC_MODULE=9, ON_HIT_NPC=4, FINISH_INTERACT_NPC=5, ON_FIRST_ENTER=6),
    Action=types.SimpleNamespace(PLAY_REVERSIBLE_TIMELINE=1, SET_SCENE_OBJ_VISIBLE=2, ADD_TREASURE_CHEST=3, OPEN_APPOINT_TP_DIR=4,
                                 SET_CD_NPC_INOFFENSIVE=7, PLAY_STORY=8))
# The made-up walk over the actions of a room event, whose actions are its "Actions" list.
WALK = support.stub("features.room_scripts.walk", actions=lambda config: (config or {}).get("Actions") or [], timeline_key=lambda path: path)
# The made-up storage, which holds the run log and records what is written.
STORE = mock.Mock()
# What the real modules are replaced with.
STUBS = {
    "features.story_data.chapter2": CH2, "features.story_data.chapter3": CH3, "features.story_mazes.data": MAZES,
    "features.fight_rooms.data": ROOMS, "features.chapter_nodes.data": NODES, "features.room_scripts.chains": CHAINS,
    "features.room_scripts.data": SETTINGS, "features.room_scripts.index": INDEX, "features.room_scripts.kinds": KINDS,
    "features.room_scripts.walk": WALK, "state_store": STORE,
}
# The module of the class, which is forgotten around the import.
MODULES = ["features.run_audit.fight_run_audit"]
support.forget(*MODULES, *STUBS)
with mock.patch("builtins.print"):
    fight_run_audit = support.import_with("features.run_audit.fight_run_audit", STUBS)    # the module under test
support.forget(*MODULES)


# A made-up fight session in room 1 of floor 100 of chapter 1, with the features the audit reaches made up.
class FakeFight(support.RecordingPlayer):
    # Starts with a log in chapter 1 and no replayed state.
    def __init__(self):
        super().__init__("a")
        self.current_floor_id = 100    # the floor
        self.current_room_num = 1    # the room
        self.current_point_id = None    # the stage, none in a chapter
        for name in ("_ch1_node_id", "_ch2_node_id", "_ch3_node_id", "_resume_entry_story_id", "_run_start_ci"):
            setattr(self, name, None)
        self._run_is_genuine_continue = False    # whether the player used Continue
        self._ch3_floor_cumulative = False    # whether the node is on a multi-node floor
        self._ch3_fc_entry = None    # the node that entered the multi-node floor
        self._fresh_node_entry = None    # whether the node was entered just now
        self._fresh_entry_ts = None    # when
        self._session_fired_ev = set()    # the room events fired
        self._wave_fm_recorded = set()    # the wave-clear module events logged
        self._last_audited_room = None    # the room last audited
        self.room_sync_vars = {}    # the room variables
        self.tower_sync_vars = {}    # the tower variables
        self._forever_vars = {}    # the variables that last
        self._room_func_npcs = {}    # the functional NPCs
        self._scene_obj_visible = {}    # the scene objects
        self._cleared_rooms = set()    # the rooms cleared
        self._interacted_npc_ids = set()    # the NPCs talked to
        self._appoint_tp_dirs_opened = {}    # the doors opened
        self.wave_kill_count = 0    # the waves killed
        self._maze_evacuate_cnt = 0    # the maze's evacuations
        self.current_task_id = None    # the battle task
        self.scene_state = mock.Mock()    # the scene state
        self.scene_state._current_scene_logic_id.return_value = None
        self.node_exits = mock.Mock()    # the node exits
        self.node_exits._resolve_effective_node.return_value = None
        self.transitions = mock.Mock()    # the room transitions
        self.transitions._room_tp_gate_unmet.return_value = []


# A row of the run log: what happened, the room and node it happened in, and its payload.
def row(what, f=100, r=1, n=1, **payload):
    return {"k": what, "f": f, "r": r, "n": n, "p": payload}


# The row that marks the start of a node's run.
def enter(node):
    return {"k": "node", "n": node, "p": {"event": "enter"}}


# The behaviour of the run audit.
class RunAuditTest(unittest.TestCase):
    # Starts an audit on a fresh fight with an empty storage and index.
    def setUp(self):
        STORE.reset_mock(return_value=True, side_effect=True)
        STORE.read_run_audit.return_value = []
        STORE.get_finished_node_ids.return_value = []
        STORE.get_cleared_room_keys.return_value = set()
        STORE.get_opened_box_ids.return_value = []
        for table in (INDEX.SCENE_EVENTS, INDEX.FINISH_VARIABLES, INDEX.POST_WAVE_MODULES, INDEX.REVERSIBLE_TIMELINES):
            table.clear()
        INDEX.BEHAVIOR_ROOMS.clear()
        CH2.PREMATURE_FINISH_ROOMS.clear()
        self.restart()

    # Starts again with a fresh fight, as a new connection would.
    def restart(self):
        self.fight = FakeFight()
        self.audit = fight_run_audit.RunAudit(self.fight)

    # Sets the log that the storage holds.
    def log(self, *rows):
        STORE.read_run_audit.return_value = list(rows)

    # Replays the log.
    def replay(self, *rows):
        self.log(*rows)
        self.audit._replay_run_audit()

    # The scope is chapter 2 or 3 by their node, chapter 1 outside any stage, and none in a stage.
    def test_scope(self):
        self.assertEqual(self.audit._audit_scope(), "ch1")
        self.fight._ch3_node_id = 4
        self.assertEqual(self.audit._audit_scope(), "ch3")
        self.fight._ch2_node_id = 3
        self.assertEqual(self.audit._audit_scope(), "ch2")
        self.fight._ch2_node_id = self.fight._ch3_node_id = None
        self.fight.current_point_id = 8
        self.assertIsNone(self.audit._audit_scope())

    # An event is stamped with the current room and node of its chapter unless the caller names them.
    def test_audit_stamps(self):
        self.fight._ch1_node_id = 7
        self.audit._audit("k", {"x": 1})
        STORE.append_run_audit.assert_called_with("a", "k", 100, 1, {"x": 1}, scope="ch1", node_id=7)
        self.audit._audit("k", None, floor_id=5, room_num=None, node_id=None)
        STORE.append_run_audit.assert_called_with("a", "k", 5, None, None, scope="ch1", node_id=None)
        self.fight._ch3_node_id = 4
        self.audit._audit("k")
        STORE.append_run_audit.assert_called_with("a", "k", 100, 1, None, scope="ch3", node_id=4)

    # Nothing is written without an account or outside a chapter, and a failed write is only logged.
    def test_audit_skipped_or_failed(self):
        self.fight.account_id = ""
        self.audit._audit("k")
        self.fight.account_id = "a"
        self.fight.current_point_id = 8
        self.audit._audit("k")
        STORE.append_run_audit.assert_not_called()
        self.fight.current_point_id = None
        STORE.append_run_audit.side_effect = ValueError("w")
        self.audit._audit("k")
        self.assertIn("[fs] _audit('k') failed: w", self.fight.lines())

    # An action of the player logs the actions of the events that match, and a function module event only once.
    def test_event_fired(self):
        self.fight.scene_state._current_scene_logic_id.return_value = "S"
        INDEX.SCENE_EVENTS["S"] = [{"Type": 3, "ConditionActions": [{"NPCId": 5}, {"NPCId": 6}]}, {"Type": 9, "EventName": "m"},
                                   {"Type": 4, "ConditionActions": [{"NPCName": "a", "HitType": 1}, {"NPCName": "a", "HitType": 2}]}]
        self.audit._audit_event_fired(3, npc_id=6)
        self.audit._audit_event_fired(9, event_name="m")
        self.audit._audit_event_fired(9, event_name="m")
        self.audit._audit_event_fired(4, npc_name="a", hit_type=2)
        payloads = [call.args[4] for call in STORE.append_run_audit.call_args_list]
        self.assertEqual(payloads, [{"ev": 0, "ca": 1}, {"ev": 1, "ca": -1}, {"ev": 2, "ca": 1}])
        self.assertEqual(self.fight._session_fired_ev, {("S", 0), ("S", 1), ("S", 2)})

    # A scene without events, or outside a chapter, logs nothing.
    def test_event_fired_nothing(self):
        self.audit._audit_event_fired(3, npc_id=6)
        self.fight.current_point_id = 8
        self.audit._audit_event_fired(3, npc_id=6)
        STORE.append_run_audit.assert_not_called()

    # A log is authoritative when it has a node entry or an event that names a node; an empty or unreadable one is not.
    def test_authoritative_log(self):
        self.assertFalse(self.audit._has_authoritative_log())
        self.log(enter(1))
        self.assertTrue(self.audit._has_authoritative_log())
        self.log({"k": "enter_room", "n": None}, {"k": "scene_var", "n": 2})
        self.assertTrue(self.audit._has_authoritative_log())
        self.log({"k": "node", "n": 1, "p": {"event": "finish"}}, {"k": "enter_room", "n": None})
        self.assertFalse(self.audit._has_authoritative_log())
        STORE.read_run_audit.side_effect = ValueError("r")
        self.assertFalse(self.audit._has_authoritative_log())
        self.fight.current_point_id = 8
        self.assertFalse(self.audit._has_authoritative_log())

    # A fight outside a chapter, or a chapter without a log, replays nothing.
    def test_replay_nothing(self):
        self.audit._replay_run_audit()
        self.assertEqual((self.fight._cleared_rooms, self.fight._last_audited_room), (set(), None))
        self.fight.current_point_id = 8
        self.audit._replay_run_audit()
        self.assertEqual(STORE.read_run_audit.call_count, 1)

    # The state of the run comes back from its rows: rooms, variables, NPCs, objects, areas, doors, waves and the task.
    def test_replay_state(self):
        self.replay(
            enter(1), row("enter_room"), row("scene_var", name="v", value=3, kind="room"), row("scene_var", name="fv", kind="forever"),
            row("scene_var", name="tv", value=7, kind="tower"), row("room_cleared"),
            row("npc_spawn", npc_id=9, pos_key="q", rotation=1, name="n", kind="k"), row("npc_interact", npc_id=9),
            row("scene_obj", path="o", visible=True), row("area_removed", key="a", tag="t"), row("story_record", room_id=4, story_id=2),
            row("obstacle", key="ob", active=True), row("plat", name="pl", anim="an"), row("effect_status", effect_name="ef"),
            row("wave_kill", count=4), row("maze_progress", cnt=2), row("server_save_npc", name="sv", data={"a": 1}),
            row("appoint_tp", dir=1), row("task", to=9))
        fight = self.fight
        self.assertEqual(fight._cleared_rooms, {(100, 1)})
        self.assertEqual((fight.room_sync_vars, fight.tower_sync_vars), ({(100, 1): {"v": 3}}, {"tv": 7}))
        self.assertEqual(fight._forever_vars, {(100, 1): {"fv"}})
        self.assertEqual(fight._room_func_npcs, {(100, 1): {9: {"pos_key": "q", "rotation": 1, "name": "n", "kind": "k"}}})
        self.assertEqual((fight._interacted_npc_ids, fight._scene_obj_visible), ({(100, 1, 9)}, {(100, 1): {"o": {"visible": True}}}))
        self.assertEqual((fight._replay_removed_areas, fight._replay_story_records), ({(100, 1): [{"key": "a", "tag": "t"}]}, {4: 2}))
        self.assertEqual(fight._replay_obstacles, {(100, 1): {"ob": {"key": "ob", "tag": None, "active": True}}})
        self.assertEqual((fight._replay_plats, fight._replay_effect_hidden), ({(100, 1): {"pl": {"name": "pl", "anim": "an"}}}, {(100, 1): {"ef"}}))
        self.assertEqual((fight.wave_kill_count, fight._replay_wave_kills, fight._maze_evacuate_cnt), (4, {(100, 1): 4}, 2))
        self.assertEqual(fight._replay_server_save_npc, {(100, 1): {"sv": {"a": 1}}})
        self.assertEqual((fight._appoint_tp_dirs_opened, fight.current_task_id, fight._last_audited_room), ({(100, 1): {1: "tp1"}}, 9, (100, 1)))
        self.assertTrue(any("run-audit slice-replay (scope=ch1" in line for line in fight.lines()))

    # Rows of the node the run started in that came before its entry are dropped, rows of earlier nodes stay as history.
    def test_replay_history(self):
        self.replay(enter(1), row("room_cleared", r=1, n=1), enter(2), row("room_cleared", r=2, n=2))
        self.assertEqual(self.fight._cleared_rooms, {(100, 1), (100, 2)})
        self.restart()
        self.replay(row("room_cleared", r=2, n=2), enter(2), row("room_cleared", r=1, n=2))
        self.assertEqual(self.fight._cleared_rooms, {(100, 1)})

    # The entry of the last room is dropped as half-finished, unless the room was entered before or the player used Continue.
    def test_replay_reverts_last_entry(self):
        rows = [enter(1), row("enter_room"), row("scene_obj", path="o", visible=True), row("scene_var", name="fv", kind="forever")]
        self.replay(*rows)
        self.assertEqual((self.fight._scene_obj_visible, self.fight._forever_vars), ({}, {(100, 1): {"fv"}}))
        self.assertTrue(any("revert-this-entry" in line for line in self.fight.lines()))
        self.restart()
        self.fight._run_is_genuine_continue = True
        self.replay(*rows)
        self.assertEqual(self.fight._scene_obj_visible, {(100, 1): {"o": {"visible": True}}})
        self.restart()
        self.replay(enter(1), row("enter_room"), row("enter_room", r=2, n=1), row("enter_room"), row("scene_obj", path="o", visible=True))
        self.assertEqual(self.fight._scene_obj_visible, {(100, 1): {"o": {"visible": True}}})

    # A room that finishes early counts as cleared only once its node finished.
    def test_replay_premature_room(self):
        CH2.PREMATURE_FINISH_ROOMS.add(99)
        self.replay(enter(1), row("room_cleared"))
        self.assertEqual(self.fight._cleared_rooms, set())
        self.replay(enter(1), row("node_finished"), row("room_cleared"))
        self.assertEqual(self.fight._cleared_rooms, {(100, 1)})

    # A room that is cleared for a finished node, whose log has no cleared row, is backfilled with its first visit.
    def test_replay_backfill(self):
        STORE.get_finished_node_ids.return_value = [1]
        self.replay(enter(2), row("enter_room", r=2, n=2))
        self.assertEqual(self.fight._cleared_rooms, {(100, 2)})
        self.assertEqual(self.fight.room_sync_vars, {(100, 2): {"first_enter": True}})
        self.assertTrue(any("backfilled" in line for line in self.fight.lines()))

    # Talks to NPCs in a behavior room that never cleared are rolled back, unless an earlier node made them.
    def test_replay_behavior_rooms(self):
        INDEX.BEHAVIOR_ROOMS.add(10)
        self.replay(enter(1), row("npc_interact", npc_id=9), row("enter_room", r=2))
        self.assertEqual(self.fight._interacted_npc_ids, set())
        self.assertTrue(any("behavior_loader" in line for line in self.fight.lines()))
        INDEX.BEHAVIOR_ROOMS.clear()
        self.replay(enter(1), row("npc_interact", npc_id=9), row("enter_room", r=2))
        self.assertEqual(self.fight._interacted_npc_ids, {(100, 1, 9)})

    # A room of a maze that replays itself is never replayed as cleared.
    def test_replay_maze_room(self):
        self.replay(enter(1), row("room_cleared", r=3), row("enter_room", r=2))
        self.assertEqual(self.fight._cleared_rooms, set())

    # A genuine Continue drops the rows of a room from the interrupted trigger chain on, so the client runs the chain again.
    def test_replay_chain_rollback(self):
        self.fight._run_is_genuine_continue = True
        self.fight.scene_state._current_scene_logic_id.return_value = "S"
        INDEX.SCENE_EVENTS["S"] = [{"Type": 1, "ConditionActions": [{"Actions": [{"Type": 1, "Path": "tlA"}]}]}]
        with mock.patch.object(CHAINS, "PLAYER_EVENTS", {1}), mock.patch.object(CHAINS, "event_chain", lambda events, index: ({0}, {0})):
            self.replay(enter(1), row("enter_room"), row("scene_obj", path="o0", visible=True), row("event", ev=0, ca=0),
                        row("scene_obj", path="o1", visible=True))
        self.assertEqual(self.fight._scene_obj_visible, {(100, 1): {"o0": {"visible": True}}})
        self.assertTrue(any("scoped rollback" in line for line in self.fight.lines()))

    # A chapter 3 node on a multi-node floor re-walks the floor and plays its entry story on Continue.
    def test_replay_multi_node_floor(self):
        self.fight._ch3_node_id = 5
        self.fight._run_is_genuine_continue = True
        self.replay(enter(5), row("enter_room", f=200, n=5))
        self.assertTrue(self.fight._ch3_floor_cumulative)
        self.assertEqual((self.fight._ch3_fc_entry, self.fight._resume_entry_story_id), (5, 77))
        self.assertEqual((self.fight._replay_reversible_tl, self.fight._replay_net_flips), ({}, []))

    # A plain timeline of a chapter 3 room that played an odd number of times is flipped back by the net flips.
    def test_replay_net_flips(self):
        self.fight._ch3_node_id = 6
        self.fight._run_is_genuine_continue = True
        self.replay(enter(6), row("enter_room", f=201, n=6), row("reversible_timeline", f=201, n=6, path="tl", plat="p", rewind=0))
        self.assertEqual(self.fight._replay_net_flips, [{"path": "tl", "plat": "", "rewind": 0}])

    # The replayed state of a chapter 3 run with the event rows `events` and the leaf timeline counts `leaf`.
    # `last_pos` is where the run ended.
    def net_state(self, events=None, leaf=None, last_pos=None, scope="ch3"):
        return types.SimpleNamespace(scope=scope, r_events=events or {}, r_rtl_leaf=leaf or {}, last_pos=last_pos)

    # A timeline that an event played once is flipped back, with the settings of the scene that has it.
    def test_net_flips_of_an_event_timeline(self):
        self.fight._ch3_node_id = 6
        self.fight.scene_state._current_scene_logic_id.return_value = "S"
        INDEX.SCENE_EVENTS["S"] = [{"Actions": [{"Type": 1, "Path": "tlA"}]}]
        INDEX.REVERSIBLE_TIMELINES["S"] = {"tlA": {"path": "P/tlA", "plat": "pl"}}
        self.audit._replay_net_flips(self.net_state(events={(201, 1): [(0, None)]}))
        self.assertEqual(self.fight._replay_net_flips, [{"path": "P/tlA", "plat": "pl", "rewind": 0}])

    # A timeline that the room's own start event plays again on entering is not counted as a flip of the replayed run.
    def test_net_flips_ignore_the_rooms_own_start_events(self):
        self.fight._ch3_node_id = 6
        self.fight.scene_state._current_scene_logic_id.return_value = "S"
        INDEX.SCENE_EVENTS["S"] = [{"Type": 1, "Actions": [{"Type": 1, "Path": "tlA"}]}]
        self.audit._replay_net_flips(self.net_state(events={(201, 1): [(0, None)]}, last_pos=(201, 1)))
        self.assertEqual(self.fight._replay_net_flips, [])

    # A leaf timeline flips when it was played an odd number of times, and not when it was played an even number of times.
    def test_net_flips_count_parity(self):
        self.audit._replay_net_flips(self.net_state(leaf={"tlB": 3, "tlC": 2}))
        self.assertEqual(self.fight._replay_net_flips, [{"path": "tlB", "plat": "", "rewind": 0}])

    # An event row that the scene lacks, or a condition that is out of range, plays nothing.
    def test_net_flips_skip_unknown_rows(self):
        self.fight.scene_state._current_scene_logic_id.return_value = "S"
        INDEX.SCENE_EVENTS["S"] = [{"ConditionActions": [{"Actions": [{"Type": 1, "Path": "tlA"}]}]}]
        self.audit._replay_net_flips(self.net_state(events={(201, 1): [(5, None), (0, 3), (0, 0)]}))
        self.assertEqual(self.fight._replay_net_flips, [{"path": "tlA", "plat": "", "rewind": 0}])
        self.fight.scene_state._current_scene_logic_id.return_value = None
        self.audit._replay_net_flips(self.net_state(events={(201, 1): [(0, 0)]}))
        self.assertEqual(self.fight._replay_net_flips, [])

    # The flips are worked out only for a chapter 3 run that is not on a multi-node floor.
    def test_net_flips_scope(self):
        self.audit._replay_net_flips(self.net_state(leaf={"tlB": 1}, scope="ch1"))
        self.assertEqual(self.fight._replay_net_flips, [])
        self.fight._ch3_floor_cumulative = True
        self.audit._replay_net_flips(self.net_state(leaf={"tlB": 1}))
        self.assertEqual(self.fight._replay_net_flips, [])

    # A post-wave module whose wave is dead but whose exit never opened is queued to run again.
    def test_replay_post_wave(self):
        self.fight._ch3_node_id = 6
        INDEX.POST_WAVE_MODULES["S"] = ["m1"]
        self.fight.scene_state._current_scene_logic_id.return_value = "S"
        self.replay(enter(6), row("enter_room", f=201, n=6), row("wave_kill", f=201, n=6, count=2))
        self.assertEqual(self.fight._replay_rerun_func_modules, ["m1"])
        self.replay(enter(6), row("enter_room", f=201, n=6), row("wave_kill", f=201, n=6, count=2), row("appoint_tp", f=201, n=6, dir=1))
        self.assertEqual(self.fight._replay_rerun_func_modules, [])


if __name__ == "__main__":
    unittest.main()
