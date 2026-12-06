# Tests of the story chapter machine of a fight (features/stage_machines/story_chapter_machine), with a made-up chapter.

import types
import unittest
from unittest import mock

import support

# The made-up first floor: map 1000 with room 1 and room 2, whose end door leads to the second floor.
# Room 2 is the last room of node 601, has a settle story, starts God magics and a scene skill level, and ends from its script.
FLOOR_ONE = {"map_id": 1000, "floor_idx": 1, "start_room_num": 1, "rooms": {
    "1": {"room_id": 11, "end_dir": 0, "fight_end_gated_dirs": [], "connections": {"1": {"target_room_num": 2, "locked": False}}},
    "2": {"room_id": 12, "end_dir": 3, "fight_end_gated_dirs": [], "connections": {"2": {"target_room_num": 1, "locked": False}},
          "settle_stories": [77], "god_magics": [5, 6], "god_skill_levels": [2], "finish_end_action": True}}}
# The made-up second floor: map 2000 with the single room 1, which starts one God magic.
FLOOR_TWO = {"map_id": 2000, "floor_idx": 2, "start_room_num": 1, "rooms": {
    "1": {"room_id": 21, "end_dir": 0, "fight_end_gated_dirs": [], "connections": {}, "god_magics": [7], "god_skill_enable": True}}}
# The made-up banner chain of floor 1000: the first task is shown in room 11, the second in room 12.
CHAIN = [{"id": 801, "group": 81, "conds": [{"id": 1, "value": 1}], "room_contace": ["11&x"]},
         {"id": 802, "group": 81, "conds": [], "room_contace": ["12"]}]
# The made-up node 601 on floor 1, which ends on its own in room 2 because it has no door of its own.
NODE_ONE = {"node_id": 601, "type": 1, "point_id": 500, "floor_idx": 1, "tp_dir": 0, "tag": "N1"}
# The made-up node 602 on floor 2, which settles through the door 3.
NODE_TWO = {"node_id": 602, "type": 1, "point_id": 500, "floor_idx": 2, "tp_dir": 3, "tag": "N2"}
# The made-up chapter 500: the two floors, the two nodes, a scene skill 40 and the banner chain of floor 1000.
CHAPTER = {"point_id": 500, "floors": [FLOOR_ONE, FLOOR_TWO], "task_groups": {"5": [{"id": 51, "conds": []}]}, "tower_id": 9,
           "tower_char_id": 0, "scene_skill_id": 40, "node_tasks": {"601": {"1000": CHAIN}}, "nodes": {"601": NODE_ONE, "602": NODE_TWO}}
# The room numbers of each node and the node of each room, as the real chapter data gives them.
ROOMS_OF_NODE = {601: {1, 2}, 602: {1}}
# The last room number of each node.
LAST_ROOM = {601: 2, 602: 1}
# The made-up chapter data module, with the chapter's helpers working on the tables above.
STORYCHAP = support.stub(
    "storychap", CHAPTERS={500: CHAPTER}, FIRST_NODES={500: [602, 601]}, NODES={601: NODE_ONE, 602: NODE_TWO},
    floor_team_cfg=lambda point_id, floor_idx: {(500, 1): {"slot": (2, 9)}, (500, 2): {"slot": (3, 8)}, (500, 3): {"slot": None}}.get((point_id, floor_idx)),
    floor_is_chain=lambda floor: floor["map_id"] == 1000,
    floor_of_node=lambda node: {1: FLOOR_ONE, 2: FLOOR_TWO}[node["floor_idx"]],
    node_rooms=lambda node: ROOMS_OF_NODE[node["node_id"]],
    node_of_room=lambda point_id, floor_idx, room_num: {(1, 1): 601, (1, 2): 601, (2, 1): 602}.get((floor_idx, room_num)),
    last_room_num=lambda node: LAST_ROOM[node["node_id"]],
    room_num_of_id=lambda floor, room_id: next((int(rn) for rn, r in floor["rooms"].items() if r["room_id"] == room_id), None),
    unlocks_after=lambda node_id: {601: [602]}.get(node_id, []), story_follows=lambda node_id: node_id == 602,
    reset_persisted=mock.Mock())
# The made-up storage: node 600 is already finished.
STATE = support.stub("state_store", get_finished_node_ids=lambda account_id: [600], mark_node_finished=mock.Mock(return_value=True))
# The made-up side-story data, with no stage of its own because the chapter brings its stage.
SIDESTORY = support.stub("sidestory", STAGES={}, NO_BACKTRACK_STAGES=set(), HARD_STAGES=set(), MAZE_WAYPOINTS=(1, 2, 3, 4))
# The made-up compendium, which has no drops; the side-story machine module needs it to be imported.
COMPENDIUM = support.stub("compendium", fixed_drop_item=lambda npc_id: None, collection_for_item=lambda item: None)
# The made-up packer, which hands its arguments back as they are.
SERI = support.stub("core.seri", pack=lambda *args: args, unpack=lambda value: value)
# The made-up sub hero rule: the made-up squad rules above name their answer, which the real rule works out from the banned and standby places.
STORY_HEROES = support.stub("features.battle_team.story_heroes", sub_hero_slot=lambda cfg: (cfg or {}).get("slot"))
# What the real modules are replaced with.
STUBS = {"features.battle_team.story_heroes": STORY_HEROES, "features.story_data.storychap": STORYCHAP, "state_store": STATE, "features.story_data.sidestory": SIDESTORY, "features.archive.compendium": COMPENDIUM, "core.seri": SERI}
SIDE_MODULE = "features.stage_machines.side_story_machine"    # the module the chapter machine builds on
MODULE = "features.stage_machines.story_chapter_machine"    # the module under test
support.forget(MODULE, SIDE_MODULE)
with mock.patch("builtins.print"):
    story_chapter_machine = support.import_with(MODULE, STUBS)    # the module under test, with its names stubbed
    side_story_machine = story_chapter_machine.side_story_machine    # the module it builds on, imported with the same stubs
support.forget(MODULE, SIDE_MODULE)


# A made-up fight session at floor 1000, room 1, with the pieces the chapter machine uses.
class FakeSession(support.RecordingPlayer):
    TP_INFLIGHT_TIMEOUT_SECONDS = 20    # how long a transition may run before the guard clears itself

    # Starts in floor 1000, room 1, logged in as "a", with a gate session that takes everything.
    def __init__(self):
        super().__init__("a")
        self.current_floor_id = 1000    # the floor the player is on
        self.current_room_num = 1    # the room the player is in
        self.fight_end_seen = False    # whether the room's fight ended
        self._tp_points_created = set()    # the doors made in the room
        self._tp_points_to_reveal = []    # the doors waiting to glow
        self.wave_kill_count = 0    # the waves killed in the room
        self._appoint_tp_dirs_opened = {}    # the doors a script opened
        self._tp_transition_in_flight = False    # whether a transition runs
        self._tp_transition_in_flight_since = None    # when it began
        self._story_active = False    # whether a story is running
        self._pending_node_exit = None    # the node exit waiting for a story to end
        self._pending_node_exit_defer_started = None    # when the exit began to wait
        self._story_point_id = None    # the chapter of the story
        self._story_floor_num = None    # the floor of the story
        self.gate = mock.Mock()    # the gate session
        self.pushed = []    # what the transitions and the squad were asked to do
        # The room transitions, which record what the machine asks of them.
        self.transitions = types.SimpleNamespace(
            _push_create_tp_point=lambda key, d: self.pushed.append(("tp", key, d)),
            _push_hide_tp_point_effect=lambda d: self.pushed.append(("hide", d)),
            _push_room_pass_status=lambda state: self.pushed.append(("pass", state)),
            _arm_tp_transition=lambda: self.pushed.append("arm"))
        # The squad, which records the God magics removed and the scene skill pushed.
        self.squad = types.SimpleNamespace(
            _push_abort_god_magics=lambda ids: self.pushed.append(("abort", ids)),
            _push_scene_skill=lambda skill, level: self.pushed.append(("skill", skill, level)))

    # The gate session.
    def _gate_session(self):
        return self.gate


# The behaviour shared by the tests: a machine of chapter 500 at node 601 on a fresh session.
class ChapterCase(unittest.TestCase):
    # Starts the machine with the made-up storage and chapter data as they were first.
    def setUp(self):
        self.session = FakeSession()
        STATE.mark_node_finished.reset_mock()
        STORYCHAP.reset_persisted.reset_mock(side_effect=True)
        STORYCHAP.NODES[601]["tp_dir"] = 0
        self.machine = story_chapter_machine.StoryChapterMachine(self.session, 500, 601)

    # Moves the player to room `room_num` of floor `map_id` without the machine's bookkeeping.
    def go(self, map_id, room_num):
        self.session.current_floor_id, self.session.current_room_num = map_id, room_num

    # The log lines the machine wrote, without the chapter prefix.
    def lines(self):
        return [line.split("] ", 1)[1] for line in self.session.lines()]


# Making the machine and finding its floor and hero.
class SetupTest(ChapterCase):
    # The machine starts at the node it is given, or at the chapter's first node, and logs with the chapter and node.
    def test_start(self):
        self.assertEqual((self.machine.cur_node, self.machine.cur_floor_idx, self.machine.point_id), (601, 1, 500))
        self.assertEqual(story_chapter_machine.StoryChapterMachine(self.session, 500, None).cur_node, 601)
        self.machine.log("hello")
        self.assertEqual(self.session.lines(), ["[sc 500 n601] hello"])

    # The banner chain of a floor map is kept, and its tasks become a task group of the stage.
    def test_chains(self):
        self.assertEqual(self.machine.chains, {1000: CHAIN})
        self.assertEqual(self.machine.stage["task_groups"]["81"], CHAIN)
        self.assertEqual(self.machine.stage["task_groups"]["5"], [{"id": 51, "conds": []}])
        self.assertNotIn("81", CHAPTER["task_groups"])

    # Where several floors share a map, the floor at or after the node's floor is taken, else the last one.
    def test_floor_on_shared_map(self):
        near = {"map_id": 3000, "floor_idx": 3, "rooms": {}}
        far = {"map_id": 3000, "floor_idx": 5, "rooms": {}}
        self.machine.stage["floors"] = [FLOOR_ONE, near, far]
        self.machine.cur_floor_idx = 4
        self.assertIs(self.machine._floor(3000), far)
        self.machine.cur_floor_idx = 1
        self.assertIs(self.machine._floor(3000), near)
        self.machine.cur_floor_idx = 9
        self.assertIs(self.machine._floor(3000), far)
        self.assertIs(self.machine._floor(1000), FLOOR_ONE)
        self.assertIsNone(self.machine._floor(4000))

    # A cleared room behind a door is a way back only on the floors of a chain.
    def test_backtrack(self):
        self.machine.cleared.add((1000, 1))
        self.assertTrue(self.machine._is_backtrack(FLOOR_ONE, FLOOR_ONE["rooms"]["2"], 2))
        self.assertFalse(self.machine._is_backtrack(FLOOR_ONE, FLOOR_ONE["rooms"]["2"], 3))
        self.assertFalse(self.machine._is_backtrack(FLOOR_TWO, FLOOR_TWO["rooms"]["1"], 2))
        self.assertFalse(self.machine._is_backtrack(FLOOR_ONE, {"maze_punishment": True, "connections": {}}, 2))

    # The hero the squad rule of the floor keeps a place free for joins at that place, and none joins on a floor without such a rule.
    def test_sub_hero(self):
        self.assertEqual(self.machine.sub_hero(), (2, 9, 500, 1))
        self.machine.cur_floor_idx = 2
        self.assertEqual(self.machine.sub_hero(), (3, 8, 500, 2))
        self.machine.cur_floor_idx = 3
        self.assertIsNone(self.machine.sub_hero())
        self.machine.cur_floor_idx = 4
        self.assertIsNone(self.machine.sub_hero())


# The scene skill and the scene ready.
class SkillTest(ChapterCase):
    # The scene skill is the chapter's, or none.
    def test_god_skill_id(self):
        self.assertEqual(self.machine.god_skill_id(), 40)
        self.machine.chapter = dict(CHAPTER, scene_skill_id=0)
        self.assertIsNone(self.machine.god_skill_id())

    # The skill level is that of a finished node's rooms, and nothing is granted before a node finished or without an account.
    def test_granted_level(self):
        self.assertEqual(self.machine._granted_god_skill_level(), 0)
        self.machine.settled.add(601)
        self.assertEqual(self.machine._granted_god_skill_level(), 2)
        self.session.account_id = ""
        self.assertEqual(self.machine._granted_god_skill_level(), 0)

    # A chapter whose rooms list no skill levels enables the skill at level one through a finished or current node's room.
    def test_enabled_without_grant(self):
        saved = FLOOR_ONE["rooms"]["2"].pop("god_skill_levels")
        try:
            self.assertEqual(self.machine._enabled_without_grant_level(40, set()), 0)
            self.machine.cur_node = 602
            self.assertEqual(self.machine._enabled_without_grant_level(40, set()), 1)
            self.assertEqual(self.machine._enabled_without_grant_level(40, {601}), 1)
            self.assertEqual(self.machine._enabled_without_grant_level(99, set()), 0)
        finally:
            FLOOR_ONE["rooms"]["2"]["god_skill_levels"] = saved
        self.assertEqual(self.machine._enabled_without_grant_level(40, {602}), 0)

    # Scene ready removes the magics of the node just left once, and pushes the skill level that the finished nodes grant.
    def test_scene_ready(self):
        self.machine.settled.add(601)
        self.machine._pending_god_abort = {6, 5}
        self.machine.on_scene_ready()
        self.assertEqual(self.session.pushed, [("abort", [5, 6]), ("skill", 40, 2)])
        self.assertEqual(self.machine._pending_god_abort, set())
        self.assertTrue(any("scene skill 40 level 2 pushed" in line for line in self.lines()))
        self.session.pushed.clear()
        self.machine.on_scene_ready()
        self.assertEqual(self.session.pushed, [("skill", 40, 2)])


# The doors and exits of a node that ends on its own.
class ExitTest(ChapterCase):
    # The door out of the last room of a node that ends on its own, into another node, is blocked.
    def test_blocked_dirs(self):
        self.assertEqual(self.machine._auto_end_blocked_dirs(FLOOR_ONE, FLOOR_ONE["rooms"]["2"], 2), {3: 602})
        self.assertEqual(self.machine._auto_end_blocked_dirs(FLOOR_ONE, FLOOR_ONE["rooms"]["1"], 1), {})
        self.assertEqual(self.machine._auto_end_blocked_dirs(FLOOR_TWO, FLOOR_TWO["rooms"]["1"], 1), {})
        self.assertEqual(self.machine._auto_end_blocked_dirs(FLOOR_ONE, FLOOR_ONE["rooms"]["2"], 9), {})

    # The target node of a door is that of its connection, of the next floor for the end door, and none otherwise.
    def test_exit_target_node(self):
        self.assertEqual(self.machine._exit_target_node(FLOOR_ONE, FLOOR_ONE["rooms"]["2"], 2), 601)
        self.assertEqual(self.machine._exit_target_node(FLOOR_ONE, FLOOR_ONE["rooms"]["2"], 3), 602)
        self.assertIsNone(self.machine._exit_target_node(FLOOR_TWO, FLOOR_TWO["rooms"]["1"], 3))
        self.assertIsNone(self.machine._exit_target_node(FLOOR_ONE, FLOOR_ONE["rooms"]["2"], 4))

    # The machine says which door is not made and whether the room ends from its script until it is cleared.
    def test_blocks_exit_and_script_end(self):
        self.go(1000, 2)
        self.assertTrue(self.machine.blocks_exit(3))
        self.assertFalse(self.machine.blocks_exit(2))
        self.assertTrue(self.machine.room_ends_from_script())
        self.machine.cleared.add((1000, 2))
        self.assertFalse(self.machine.room_ends_from_script())
        self.go(1000, 77)
        self.assertFalse(self.machine.blocks_exit(3))
        self.assertFalse(self.machine.room_ends_from_script())

    # The door list leaves out the blocked door, and says so.
    def test_exit_dirs(self):
        self.assertEqual(self.machine._exit_dirs(FLOOR_ONE, FLOOR_ONE["rooms"]["2"]), [2])
        self.assertTrue(any("exit tp3 of room 2 not created: the last room of a node that ends on its own (no TpDir); "
                            "it leads into node 602" in line for line in self.lines()))
        self.assertEqual(self.machine._exit_dirs(FLOOR_ONE, FLOOR_ONE["rooms"]["1"]), [1])

    # Crossing the blocked door is ignored, and any other crossing is the side-story machine's.
    def test_judge_tp(self):
        self.go(1000, 2)
        self.session.fight_end_seen = True
        self.assertTrue(self.machine.on_judge_tp("tp3"))
        self.assertIn("judge_tp tp3: ignored -- the exit out of a node that ends on its own (no TpDir) is not offered", self.lines()[-1])
        self.assertEqual(self.session.pushed, [])
        self.assertTrue(self.machine.on_judge_tp("tp2"))
        self.assertEqual(self.session.current_room_num, 1)
        self.assertFalse(self.machine.on_judge_tp("area"))


# Entering nodes.
class NodeTest(ChapterCase):
    # Moving into a room of another node enters it: the old node's magics are removed and its tasks start over.
    def test_enter_node(self):
        self.machine.tasks = {1: {}}
        self.machine.track_task_id = 4
        self.machine._move_to(2000, 1)
        self.assertEqual((self.machine.cur_node, self.machine.cur_floor_idx), (602, 2))
        self.assertEqual((self.machine.tasks, self.machine.track_task_id, self.machine.chain_idx), ({}, 0, {}))
        self.assertEqual(self.session.pushed, [("abort", [5, 6])])
        self.assertEqual((self.session._story_point_id, self.session._story_floor_num), (500, 2))
        STORYCHAP.reset_persisted.assert_called_once_with("a", 602)
        self.session.gate.story_nodes.enter_side_stage.assert_called_once_with(602)
        self.assertTrue(any("current node 601 -> 602 (N2)" in line for line in self.lines()))

    # Moving within the node does not enter it again, and a room of no floor leaves the floor as it was.
    def test_same_node_and_unknown_floor(self):
        self.machine._move_to(1000, 2)
        self.assertEqual(self.machine.cur_node, 601)
        self.machine._move_to(4000, 1)
        self.assertEqual(self.machine.cur_floor_idx, 1)

    # A failing wipe of the floor or a failing gate message is logged, and entering goes on.
    def test_enter_node_failures(self):
        STORYCHAP.reset_persisted.side_effect = RuntimeError("wipe")
        self.session.gate.story_nodes.enter_side_stage.side_effect = RuntimeError("gate")
        self.machine._enter_node(602)
        self.assertTrue(any("floor scratch wipe for node 602 failed: wipe" in line for line in self.lines()))
        self.assertTrue(any("gate sc_set_node(602) failed: gate" in line for line in self.lines()))

    # The God magics of a node are those of its rooms.
    def test_god_magics_of(self):
        self.assertEqual(self.machine._god_magics_of(NODE_ONE), {5, 6})
        self.assertEqual(self.machine._god_magics_of(NODE_TWO), {7})


# The banner tasks of a floor.
class BannerTest(ChapterCase):
    # A floor without a chain sends the plain list of the side-story machine.
    def test_plain_list(self):
        self.go(2000, 1)
        self.machine.push_task_list()
        self.assertEqual(self.session.first("gs2c_battle_task_list"), {"task_list": [], "mark_task": 0})

    # The banner shows the task of the room the player is in, marks it, and lists the earlier ones as complete.
    def test_chain_follows_the_room(self):
        self.machine.push_task_list()
        self.assertEqual(self.session.first("gs2c_battle_task_list"),
                         {"task_list": [{"id": 801, "state": 2, "dur_value": 0, "progress": []}], "mark_task": 801})
        self.assertEqual(self.session.first("gs2c_update_mark_task"), {"task_id": 801})
        self.assertIn("battle task banner chain of floor 1000: showing 801 (position 1/2)", self.lines()[-1])
        self.go(1000, 2)
        self.session.events.clear()
        self.machine.push_task_list()
        self.assertEqual(self.session.first("gs2c_battle_task_list"),
                         {"task_list": [{"id": 801, "state": 3, "dur_value": 0, "progress": []},
                                        {"id": 802, "state": 2, "dur_value": 0, "progress": []}], "mark_task": 802})
        self.assertEqual(self.machine.chain_idx, {1000: 1})
        self.assertEqual(self.machine.track_task_id, 802)

    # Tasks the script completed move the banner on, and a finished chain shows all complete and no task marked.
    def test_chain_done(self):
        self.machine.push_task_list()
        self.machine.on_task_call("complete_task", {"pack_args": [801]})
        self.machine.on_task_call("complete_task", {"pack_args": [802]})
        self.session.events.clear()
        self.machine.push_task_list()
        banner = self.session.first("gs2c_battle_task_list")
        self.assertEqual([task["state"] for task in banner["task_list"]], [3, 3])
        self.assertEqual(banner["mark_task"], 0)

    # A task outside the chain is listed with its progress, and the task tracked before stays the one marked.
    def test_task_outside_the_chain(self):
        self.machine.tasks[801] = {"state": 2, "progress": {1: 0}, "marked": True}
        self.machine.on_task_call("accept_task_group", {"pack_args": ["5"]})
        self.machine.track_task_id = 51
        self.machine.push_task_list()
        banner = self.session.first("gs2c_battle_task_list")
        self.assertEqual([task["id"] for task in banner["task_list"]], [801, 51])
        self.assertEqual(banner["mark_task"], 51)

    # The rooms of a banner task are the heads of its contact entries that are numbers.
    def test_contact_rooms(self):
        self.assertEqual(story_chapter_machine.StoryChapterMachine._contact_rooms({"room_contace": ["11&x", "12", "ab&1"]}), {11, 12})
        self.assertEqual(story_chapter_machine.StoryChapterMachine._contact_rooms({}), set())


# The fight end, the settle story and the settling of nodes.
class SettleTest(ChapterCase):
    # A fight end in a room clears it, answers, makes its doors and settles nothing in a room that is not the node's last.
    def test_fight_end_plain_room(self):
        self.machine.on_fight_end({"pack_args": [True]})
        self.assertEqual((self.machine.cleared, self.session.fight_end_seen), ({(1000, 1)}, True))
        self.assertEqual(self.session.first("gs2c_fight_end"), {"is_win": True})
        self.assertEqual(self.machine.settled, set())
        self.assertIn("fight_end in room 1 (id 11): room cleared", self.lines()[-1])

    # A fight end in the last room of a node that ends on its own settles the node, and a lost one does not.
    def test_fight_end_last_room(self):
        self.go(1000, 2)
        self.machine.on_fight_end({"pack_args": [True]})
        self.assertEqual(self.machine.settled, {601})
        self.session.gate.story_nodes.push_save.assert_called_once_with({"node_id": 601, "result_list": [], "max_node_id": 601})
        self.machine.settled.clear()
        self.machine.on_fight_end({"pack_args": [False]})
        self.assertEqual(self.session.first("gs2c_fight_end") is not None, True)
        self.assertEqual(self.machine.settled, set())

    # A fight end in a room the chapter lacks is only answered.
    def test_fight_end_unknown_room(self):
        self.go(1000, 77)
        self.machine.on_fight_end({"pack_args": [True]})
        self.assertIn("fight_end in an unknown room", self.lines()[-1])

    # The settle story of the last room ends the node at once, keeping the run, and only the first time.
    def test_story_begin(self):
        self.go(1000, 2)
        self.machine.on_story_begin(5)
        self.assertEqual(self.machine.settled, set())
        self.machine.on_story_begin(77)
        self.assertEqual(self.machine.settled, {601})
        self.assertTrue(self.session.fight_end_seen)
        self.assertEqual(self.session.first("gs2c_fight_end"), {"is_win": True})
        self.session.gate.progress.leave.assert_not_called()
        self.session.events.clear()
        self.machine.on_story_begin(77)
        self.assertEqual(self.session.sent(), [])
        self.go(1000, 1)
        self.machine.on_story_begin(77)
        self.assertEqual(self.session.sent(), [])

    # The settle story of a room that is not the node's last room does nothing.
    def test_story_begin_other_node(self):
        self.machine.cur_node = 602
        self.go(1000, 2)
        self.machine.on_story_begin(77)
        self.assertEqual(self.machine.settled, set())

    # The door before a node's exit settles that node: the player's own first, then any node of the chapter.
    def test_tp_before(self):
        NODE_ONE["tp_dir"] = 4
        self.assertTrue(self.machine.on_tp_before(1, 2, 4))
        self.assertEqual(self.machine.settled, {601})
        self.machine.settled.clear()
        self.machine.cur_node = 602
        self.assertTrue(self.machine.on_tp_before(1, 2, 4))
        self.assertEqual(self.machine.settled, {601})
        self.assertFalse(self.machine.on_tp_before(1, 2, 9))
        self.assertIn("221 tp_next_room_before (floor 1, room 2, dir 9): no node settles here", self.lines()[-1])

    # A node settles once, and waits for a running story to end before it settles.
    def test_node_exit_waits_for_the_story(self):
        self.session._story_active = True
        with mock.patch("time.time", return_value=50.0):
            self.machine._node_exit(NODE_ONE)
        self.assertEqual(self.session._pending_node_exit, {"node_id": 601, "tag": "N1", "sc": True})
        self.assertEqual(self.session._pending_node_exit_defer_started, 50.0)
        self.session.gate.story_nodes.push_save.assert_not_called()
        self.machine._node_exit(NODE_ONE)
        self.assertEqual(self.machine.settled, {601})
        self.assertIn("node 601 (N1) exit deferred until the story ends", self.lines()[-1])

    # Settling records the node finished, grants its rewards, completes the floor's chain, tells the client and leaves the run.
    def test_do_node_exit(self):
        self.machine.push_task_list()
        self.machine.do_node_exit({"node_id": 602, "tag": "N2"})
        STATE.mark_node_finished.assert_called_once_with("a", 602)
        self.session.gate.story_nodes.grant_rewards.assert_called_once_with(602, True)
        self.session.gate.journey_events.refresh.assert_called_once_with()
        self.session.gate.story_nodes.push_unlock.assert_called_once_with({"nodes": [{"node_id": 602, "state": 1}]})
        self.session.gate.progress.leave.assert_called_once_with()
        self.assertTrue(any("node 602 (N2) settled: chapter_node_save + unlock" in line for line in self.lines()))

    # Settling the first node unlocks the next, completes the floor chain and keeps the run when told to.
    def test_do_node_exit_keep_run(self):
        self.machine.push_task_list()
        self.machine.do_node_exit({"node_id": 601, "tag": "N1", "keep_run": True})
        self.assertEqual([self.machine.tasks[801]["state"], self.machine.tasks[802]["state"]], [3, 3])
        self.session.gate.story_nodes.push_unlock.assert_called_once_with({"nodes": [{"node_id": 601, "state": 1}, {"node_id": 602, "state": 2}]})
        self.session.gate.progress.leave.assert_not_called()

    # Without a gate session the settling is dropped and logged, and failing refreshes are logged.
    def test_do_node_exit_failures(self):
        self.session.gate.journey_events.refresh.side_effect = RuntimeError("refresh")
        self.machine.do_node_exit({"node_id": 602, "tag": "N2"})
        self.assertTrue(any("journey-event refresh failed (node exit still proceeds): refresh" in line for line in self.lines()))
        gone = FakeSession()
        gone.gate = None
        machine = story_chapter_machine.StoryChapterMachine(gone, 500, 601)
        machine.do_node_exit({"node_id": 602, "tag": "N2"})
        self.assertTrue(any("WARNING: node 602 (N2) settled but no live gate session" in line for line in gone.lines()))


if __name__ == "__main__":
    unittest.main()
