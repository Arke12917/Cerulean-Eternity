# Tests of the tower layouts (features/story_run), with small made-up chapters.

import unittest
from unittest import mock

import support
from features.story_run import tables
from features.story_run.state import CurrentRun

# The made-up maze doors read from the game tables.
MAZE_TABLE = {5: [(1, 1, 11)], 11: [(1, 1, 12)], 12: [(1, 1, 13)], 13: [(1, 1, 5)]}


# Stands in for state_store: the saved cleared rooms and door changes.
class Store(support.ProfileStore):
    # The saved cleared rooms.
    def get_cleared_room_keys(self, account):
        return {(10, 1)}

    # The saved door changes.
    def get_route_status(self, account):
        return {"10:1-2": False}


SIDE = mock.Mock()    # stands in for features/story_data/sidestory.py
# What the real modules are replaced with.
STUBS = {"gamedata": support.stub("gamedata", table=lambda name: MAZE_TABLE), "features.story_data.sidestory": SIDE,
         "state_store": Store()}
# The modules under test, rebuilt around the stand-ins.
MODULES = ["features.story_run." + name for name in ("layouts", "towers", "tower_screens", "history", "slices",
                                                     "backtrack")]
support.forget(*MODULES)
screens_module = support.import_with("features.story_run.tower_screens", STUBS)    # imports the layouts
towers = screens_module.towers    # the layouts the screens use
layouts = towers.layouts          # the layouts they read
support.forget(*MODULES)


# A chapter 1 floor 10: rooms 1 to 3 in a line, with a loop door 1 to 3, and room 3 locked from room 2.
def connected(floor_key="floor_id", floor=10, spans=None, rooms=None):
    rooms = rooms or {1: (101, [(2, {}), (3, {})]), 2: (102, [(1, {}), (3, {"unlock_condition": True})]),
                      3: (103, [(1, {}), (2, {"locked": True})])}
    spans = spans or {4: (101, 101), 5: (102, 103)}
    table = {number: {"logic_num": room, "connections": {i: dict(extra, target_room_num=target)
                                                         for i, (target, extra) in enumerate(doors)}}
             for number, (room, doors) in rooms.items()}
    nodes = {stage: {floor_key: floor, "first_room_id": first, "last_room_id": last, "floor_idx": 1,
                     "first_room_num": 2} for stage, (first, last) in spans.items()}
    return tables.Chapter(nodes, floor_key, {floor: table}, [floor], set())


CH1 = connected()    # chapter 1
CH2 = connected("scene_map", layouts.CH2_MAZE_FLOOR, {201: (102, 102)},
                {1: (101, []), 5: (105, [(1, {"locked": True})])})    # chapter 2, on the maze floor
CH3 = connected("scene_map", 30, {301: (101, 101), 302: (102, 102)})    # chapter 3
# All three, with chapter 1's stage 5 after stage 4 and chapter 3's floor not shared.
TABLES = tables.HistoryTables(CH1, CH2, CH3, {4: 0, 5: 1, 20: 2, 21: 3}, set(), frozenset(), lambda f, r: None)


# The layout rules.
class TowersTest(unittest.TestCase):
    # A single room stage sends no maze status fields.
    def test_single_room(self):
        body = towers.single_room(7, {"floor_id": 3, "room_num": 2, "room_id": 9, "cur_tp_dir": 4}, 0)
        only = body["floor_list"][0]["room_tbl"][0]
        self.assertNotIn("maze_room_status", only)
        self.assertEqual((body["tower_uuid"], body["cur_tp_dir"], body["cur_room_num"], only["room_id"]),
                         (1, 4, 2, 9))

    # Chapter 1's unlock doors open from stage 20 once the door opened, or after stage 20.
    def test_unlock(self):
        self.assertFalse(towers.has_unlock(TABLES, 5, {}))
        self.assertFalse(towers.has_unlock(TABLES, 20, {}))
        self.assertTrue(towers.has_unlock(TABLES, 20, {layouts.CH1_UNLOCK_DOOR: True}))
        self.assertTrue(towers.has_unlock(TABLES, 21, {}))
        self.assertFalse(towers.has_unlock(TABLES._replace(ch1_order={4: 0}), 4, {}))

    # A saved door change decides first, then entrance locks, table locks and unlock conditions.
    def test_ch1_door(self):
        door = {"target_room_num": 2, "unlock_condition": True}
        self.assertFalse(towers.ch1_door_locked(10, 1, door, set(), {"10:1-2": True}, False))
        self.assertTrue(towers.ch1_door_locked(10, 1, door, {(10, 1, 2)}, {}, True))
        self.assertTrue(towers.ch1_door_locked(10, 1, {"target_room_num": 2, "locked": True}, set(), {}, True))
        self.assertEqual([towers.ch1_door_locked(10, 1, door, set(), {}, unlocked) for unlocked in (False, True)],
                         [True, False])

    # Doors to another stage's first room are locked both ways, unless that would cut rooms off.
    def test_entrance_locks(self):
        self.assertEqual(towers.ch1_entrance_locks(CH1, 4), ({(10, 1, 2), (10, 2, 1)}, set()))
        loop = connected(spans={4: (101, 101), 5: (102, 102)})
        self.assertEqual(towers.ch1_entrance_locks(loop, 4), ({(10, 1, 2), (10, 2, 1)}, set()))
        line = connected(rooms={1: (101, [(2, {})]), 2: (102, [(1, {})])}, spans={4: (101, 101), 5: (102, 102)})
        self.assertEqual(towers.ch1_entrance_locks(line, 4), (set(), {2}))
        self.assertEqual(towers.ch1_entrance_locks(connected(spans={4: (999, 999)}), 4), (set(), set()))
        alone = connected(spans={4: (101, 103)})
        self.assertEqual(towers.ch1_entrance_locks(alone, 4), (set(), set()))

    # Chapter 2 has the maze rooms, closing doors and positions shown elsewhere.
    def test_ch2(self):
        floors = towers.ch2_floors(CH2, {(layouts.CH2_MAZE_FLOOR, 11)}, 201)
        rooms = {room["room_num"]: room for room in floors[0]["room_tbl"]}
        self.assertEqual(sorted(rooms), [1, 5, 11, 12, 13])
        self.assertEqual((rooms[5]["maze_room"], rooms[1]["maze_room"], rooms[11]["status"]), (True, False, 1))
        self.assertEqual(rooms[5]["lock_list"], [{"target_room_num": 1, "locak_state": 2}])
        self.assertTrue(towers.closed_behind(200004, 1010210101, 13, 17))
        self.assertFalse(towers.closed_behind(200003, 1010210101, 13, 17))
        self.assertFalse(towers.closed_behind(None, 1010210101, 13, 17))
        self.assertEqual(towers.ch2_shown_position(200015, layouts.CH2_MAZE_FLOOR, 12), 5)
        self.assertEqual(towers.ch2_shown_position(200015, layouts.CH2_MAZE_FLOOR, 6), 2)

    # A resume moves forward only, and only on the chapter's floors.
    def test_resumed_position(self):
        self.assertEqual(towers.resumed_position([1, 2], (2, 1), (1, 3)), (2, 1))
        self.assertEqual(towers.resumed_position([1, 2], (1, 1), (2, 3)), (2, 3))
        self.assertEqual(towers.resumed_position([1, 2], (1, 1), (9, 3)), (1, 1))
        self.assertEqual(towers.resumed_position([1, 2], (1, 1), None), (1, 1))


# The connection side.
class TowerScreensTest(unittest.TestCase):
    # A run with nothing saved by its history.
    def setUp(self):
        self.player = support.RecordingPlayer()
        self.player.uuid = 5
        self.run_state = CurrentRun()
        self.history = mock.Mock(tables=TABLES)
        self.history.cleared_rooms.return_value = None
        self.history.route_status.return_value = None
        self.history.last_position.return_value = None
        self.table = {70: {"floor_id": 1, "room_num": 1, "room_id": 2, "sidestory": False},
                      71: {"floor_id": 1, "room_num": 1, "room_id": 2, "sidestory": True}}
        self.screens = screens_module.TowerScreens(self.player, self.run_state, self.history,
                                                   screens_module.TowerServices(
            routes=lambda: [({80: {}}, lambda stage, tower, row: {"own": stage}), (self.table, None)],
            retry_room=lambda stage: None))

    # Stage kinds are tried in order; chapter 1 is the fallback, from saved rooms and doors.
    def test_build(self):
        self.run_state.point_id = 80
        self.assertEqual(self.screens.build(1), {"own": 80})
        self.run_state.point_id = 70
        self.assertEqual(self.screens.build(1)["floor_list"][0]["map_id"], 1)
        SIDE.tower_info.return_value = "side"
        self.assertEqual(self.screens.side_or_single(71, 1, self.table[71]), "side")
        self.assertEqual(self.screens.side_or_single(70, 1, self.table[70])["tower_uuid"], 5)
        self.run_state.point_id = None
        body = self.screens.build(1)
        room = body["floor_list"][0]["room_tbl"][0]
        self.assertEqual((body["node_id"], room["status"], room["lock_list"][0]["locak_state"]), (4, 1, 2))

    # Chapters 2 and 3 use their own layouts and resume positions.
    def test_chapters(self):
        self.run_state.ch2_active, self.run_state.node_id = True, 201
        self.history.last_position.return_value = (layouts.CH2_MAZE_FLOOR, 12)
        self.assertEqual(self.screens.build(1)["cur_room_num"], 5)
        self.screens._services = self.screens._services._replace(retry_room=lambda stage: 1)
        self.history.last_position.return_value = None
        self.assertEqual(self.screens.build(1)["cur_room_num"], 1)
        self.run_state.ch2_active, self.run_state.ch3_active, self.run_state.node_id = False, True, 301
        self.history.last_position.return_value = (30, 3)
        self.assertEqual(self.screens.build(1)["cur_room_num"], 3)
        self.history.tables = self.screens._history.tables = TABLES._replace(shared_floors=frozenset({30}))
        self.assertEqual(self.screens.build(1)["cur_room_num"], 2)
        self.history.tables = TABLES

    # Without an account nothing counts as cleared or changed.
    def test_no_account(self):
        self.player.account_id = ""
        room = self.screens.chapter1(1)["floor_list"][0]["room_tbl"][0]
        self.assertEqual((room["status"], [door["locak_state"] for door in room["lock_list"]]), (0, [2, 3]))

    # Door checks for the fight server; unknown doors are open.
    def test_door_checks(self):
        self.assertTrue(self.screens.ch1_door_locked_now(10, 1, 2))
        self.assertTrue(self.screens.ch1_door_locked_now(10, 3, 2))
        self.assertFalse(self.screens.ch1_door_locked_now(10, 1, 9))
        self.assertTrue(self.screens.ch2_door_locked_now(layouts.CH2_MAZE_FLOOR, 5, 1))
        self.assertFalse(self.screens.ch2_door_locked_now(layouts.CH2_MAZE_FLOOR, 5, 9))
        self.run_state.node_id = 201
        with mock.patch.object(layouts, "CH2_CLOSING_DOORS", {(layouts.CH2_MAZE_FLOOR, 5): {9: 201}}):
            self.assertTrue(self.screens.ch2_door_locked_now(layouts.CH2_MAZE_FLOOR, 5, 9))


if __name__ == "__main__":
    unittest.main()
