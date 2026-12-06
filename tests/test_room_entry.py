# Tests of entering a stage's room (features/stage_flow).

import base64
import json
import unittest
from unittest import mock

import support
from features.story_run import tables
from features.story_run.state import CurrentRun

SIDE = mock.Mock(NODES={9001: {}})    # stands in for features/story_data/storychap.py: side chapter story stage 9001
INTRO = mock.Mock(POINT_ID=7)         # stands in for features/new_player_intro/prologue.py, whose intro is stage 7
STORE = mock.Mock()                   # stands in for the account store
STORE.get.return_value.hero_entity_id.return_value = 55
# What the real modules are replaced with.
STUBS = {"features.story_data.storychap": SIDE, "features.new_player_intro.prologue": INTRO, "clock": support.stub("clock", time=lambda: 1000.0),
         "account_store": support.stub("account_store", get_store=lambda: STORE)}
# The modules under test, rebuilt around the stand-ins.
MODULES = ["features.stage_flow.room_rules", "features.stage_flow.room_gate", "features.story_run.towers",
           "features.story_run.layouts"]
LAYOUTS = support.stub("gamedata", table=lambda name: {})    # the maze table the tower layouts read
support.forget(*MODULES)
room_gate = support.import_with("features.stage_flow.room_gate", dict(STUBS, gamedata=LAYOUTS))    # imports the rules
rules = room_gate.room_rules    # the ones the entry uses
support.forget(*MODULES)


# A chapter with floor 10 holding rooms 1 and 2 (ids 101 and 102).
def chapter(stage, floor_key):
    nodes = {stage: {floor_key: 10, "floor_id": 10, "first_room_id": 102, "first_room_num": 2}}
    return tables.Chapter(nodes, floor_key, {10: {1: {"logic_num": 101}, 2: {"logic_num": 102}}}, [10], set())


# Chapter 1 stage 4, chapter 2 stage 201 and chapter 3 stage 301.
TABLES = tables.HistoryTables(chapter(4, "floor_id"), chapter(201, "scene_map"), chapter(301, "scene_map"),
                              {4: 0}, set(), frozenset(), None)


# Where rooms start.
class RulesTest(unittest.TestCase):
    # Single rooms and floor lists, with the floor kept in range.
    def test_floors(self):
        self.assertEqual(rules.single({"floor_id": 3, "room_num": 4})[:2], (3, 4))
        row = {"floors": [31, 32]}
        self.assertEqual([rules.floor_of(row, number) for number in (None, 2, 9, -1)],
                         [(1, 31), (2, 32), (2, 32), (1, 31)])

    # Chapter 2 prefers the retry room, then a room on the floor, then the resume position there, then the first.
    def test_chapter2(self):
        start = lambda room, retry=None, position=None: rules.chapter2(TABLES.ch2, 201, room, retry,
                                                                       lambda: position).room_num
        self.assertEqual([start(1), start(9), start(None, position=(10, 1)), start(9, position=(11, 1)),
                          start(1, retry=7)], [1, 2, 1, 2, 7])

    # Chapter 3 takes a room on the floor or the first one.
    def test_chapter3(self):
        self.assertEqual([rules.chapter3(TABLES.ch3, 301, room).room_num for room in (1, 9, "1")], [1, 2, 2])

    # Chapter 1 takes the named room on a named floor, or the stage's first room.
    def test_chapter1(self):
        row = TABLES.ch1.nodes[4]
        self.assertEqual(rules.chapter1(TABLES.ch1, row, 1, 9)[:2], (10, 9))
        for floor, room in ((None, 9), (5, 9), (1, None)):
            self.assertEqual(rules.chapter1(TABLES.ch1, row, floor, room)[:2], (10, 2))

    # The seed repeats for a room; the pass holds the hero, account, squad and state.
    def test_token(self):
        self.assertEqual(rules.random_seed("a", 1), rules.random_seed("a", 1))
        self.assertLess(rules.random_seed("a", 2), 1 << 31)
        parts = rules.token(5, "a", "squad", {"x": 1}, 1000.0).split(":")
        self.assertEqual((parts[0], parts[2], len(parts[4])), ("5", "squad", 32))
        self.assertEqual(json.loads(base64.urlsafe_b64decode(parts[3])), {"x": 1})
        self.assertNotEqual(parts[4], rules.token(5, "a", "squad", {"x": 1}, 1001.0).split(":")[4])


# The connection side.
class RoomEntryTest(unittest.TestCase):
    # A player with one stage kind of its own start (70) and one single room (71).
    def setUp(self):
        INTRO.start_room.return_value = (20, 3)
        SIDE.floor_of_node.return_value, SIDE.first_room_num.return_value = {"map_id": 30}, 4
        self.player = support.RecordingPlayer()
        self.run_state = CurrentRun()
        self.history = mock.Mock(tables=TABLES, skipped_room=None)
        self.history.last_position.return_value = None
        self.team_body = mock.Mock(return_value={"hero_list": [1], "main_pos": 1})
        self.entry = room_gate.RoomEntry(self.player, self.run_state, self.history, 4, room_gate.RoomServices(
            stage_rooms=lambda: [({70: {}}, lambda stage, row: rules.StartRoom(40, 5, tome_floor=2)),
                                 ({71: {"floor_id": 41, "room_num": 6}}, None)],
            retry_room=lambda stage: 8, team_body=self.team_body, fight_address=lambda: "host:1"))

    # Enters and returns the answer and the pass's state.
    def enter(self, **body):
        self.player.events.clear()
        self.entry._on_enter(mock.Mock(body=body))
        reply = self.player.first("reply")
        return reply, json.loads(base64.urlsafe_b64decode(reply["fs_token"].split(":")[3]))

    # Every kind of run starts in its own place.
    def test_starts(self):
        for point, side, node, expected in ((7, False, None, (20, 3)), (50, True, 9001, (30, 4)),
                                            (70, False, None, (40, 5)), (71, False, None, (41, 6)),
                                            (None, False, 4, (10, 2)), (None, False, 999, (10, 2))):
            self.run_state.point_id, self.run_state.side_active, self.run_state.node_id = point, side, node
            reply, state = self.enter()
            self.assertEqual((state["map_id"], state["room_num"]), expected, point)
        self.assertEqual((reply["hero_uuid"], reply["fs_addr"], reply["errcode"]), (55, "host:1", 0))

    # Chapter runs use their floor; a retried chapter 2 stage uses its special room once.
    def test_chapters(self):
        self.run_state.ch2_active, self.run_state.node_id, self.run_state.ch2_retry_stage = True, 201, 201
        self.assertEqual(self.enter(room_num=1)[1]["room_num"], 8)
        reply, state = self.enter(room_num=1)
        self.assertEqual((state["room_num"], state["ch2_node_id"], self.run_state.ch2_retry_stage), (1, 201, None))
        self.run_state.ch2_active, self.run_state.ch3_active, self.run_state.node_id = False, True, 301
        self.assertEqual(self.enter(room_num=1)[1]["ch3_node_id"], 301)

    # The squad is sent before the room; the continue and skipped room notes are used once.
    def test_team_and_notes(self):
        self.run_state.team = {"buddys": [1]}
        self.run_state.continuing, self.history.skipped_room = True, 1215
        reply, state = self.enter()
        self.assertEqual(self.player.sent(), ["gs2c_create_battle_team", "reply"])
        self.assertEqual((state["team_pushed"], state["is_continue"], state["redirect_hazard_room_id"]),
                         (True, True, 1215))
        self.assertEqual((self.run_state.continuing, self.history.skipped_room), (False, None))
        squad = reply["fs_token"].split(":")[2]
        self.assertEqual(json.loads(base64.urlsafe_b64decode(squad)), {"buddys": [1]})

    # Without a squad, or when building it fails, the fight server sends it.
    def test_no_team(self):
        self.assertFalse(self.enter()[1]["team_pushed"])
        self.run_state.team = {"buddys": [1], "bad": {1}}
        self.team_body.side_effect = KeyError("x")
        reply, state = self.enter()
        self.assertEqual((state["team_pushed"], reply["fs_token"].split(":")[2]), (False, ""))
        lines = " ".join(self.player.lines())
        self.assertIn("create_battle_team push failed", lines)
        self.assertIn("couldn't encode fight_team", lines)

    # The room message is registered.
    def test_register(self):
        router = mock.Mock()
        self.entry.register(router)
        self.assertEqual(router.add.call_args.args[0], "c2gs_enter_room")


if __name__ == "__main__":
    unittest.main()
