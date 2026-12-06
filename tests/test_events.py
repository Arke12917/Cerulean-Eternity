# Tests of Forsaken Eternity, Time and Thoughts and the shared event tasks, with made-up event tables.

import unittest
from unittest import mock

import support
from core import event_tasks, task_states
from core.router import Request, Router
from core.stage_result import StageResult


# A task row: its kind, what it needs, and one reward.
def task(task_id, kind, value, params=(0, 0, 0)):
    return {"id": task_id, "cond_id": task_id, "type": kind, "value": value, "params": list(params), "items": [[3, 5], [2000, 1]]}


# Puzzle levels 1 and 2 (2 needs 1), songs 1 and 2 (2 needs a star on 1), one Möbius stage (battle 800).
FORSAKEN = {
    "puzzle": {"29": {"activity_id": 29, "open_time": 1000, "tasks": [task(1, 1179, 2), task(2, 1180, 1)], "episodes": [
        {"id": 1, "front": 0, "pass_time": 60, "epic_pass_time": 40, "open_day": 0, "sort": 1},
        {"id": 2, "front": 1, "pass_time": 60, "epic_pass_time": 40, "open_day": 1, "sort": 2}]}},
    "music": {"30": {"activity_id": 30, "tasks": [task(3, 1181, 100), task(4, 1182, 2, (0, 1)), task(5, 1183, 1), task(6, 1184, 9)],
                     "hard_tasks": [], "episodes": [{"id": 1, "front": 0, "star_score": [10, 20]}, {"id": 2, "front": 1, "star_score": [10]}],
                     "chapters": [{"id": 1, "sort": 1, "episodes": [1, 2]}]}},
    "mobius": {"23": {"activity_id": 23, "tasks": [task(7, 1024, 1, (800,)), task(8, 1177, 2)], "episodes": [
        {"id": 9, "epi_id": 800, "tower_id": 1, "floor_id": 2, "room_num": 1, "room_id": 3, "scene_logic": "x", "open_time": 0,
         "star_conditions": [{"a": 1}, {"a": 2}, {"a": 3}, {"a": 4}]}]}},
}
# Maze points 101 and 102 (102 comes after 101 and opens in the far future for 103).
MAZE = {"activity_id": 41, "tasks": [task(50, 1190, 1, (41, 101, 0)), task(51, 1191, 2)],
        "points": [{"id": 101, "unlock_time": 0, "pre_point": 0, "target_ponder": 7, "def_ponder": 8},
                   {"id": 102, "unlock_time": 0, "pre_point": 101, "target_ponder": 9, "def_ponder": 0},
                   {"id": 103, "unlock_time": 10**12, "pre_point": 0, "target_ponder": 1, "def_ponder": 1}],
        "battles": [{"epi_id": 610, "tower_id": 4, "floor_id": 5, "room_num": 1, "room_id": 6, "scene_logic": "y", "star_conditions": []}]}
FILES = {"forsaken_eternity.json": FORSAKEN, "ponder_maze.json": MAZE}    # the two data files
GAMEDATA = support.stub("gamedata", DATA_DIR="data", read_json=lambda path: FILES[path.replace("\\", "/").split("/")[-1]])    # reads them
STORE = support.ProfileStore()    # stands in for the saved accounts
CLOCK = support.stub("clock", time=lambda: 10_000)    # a fixed moment
STUBS = {"gamedata": GAMEDATA, "state_store": STORE, "clock": CLOCK}    # what the rules import
forsaken = support.import_with("features.forsaken_eternity.rules", STUBS)    # the real rules
maze = support.import_with("features.ponder_maze.rules", STUBS)    # the real maze rules
forsaken_gate = support.import_with("features.forsaken_eternity.gate", STUBS)    # tested with the rules
maze_gate = support.import_with("features.ponder_maze.gate", STUBS)    # tested with the maze rules


# The Forsaken Eternity rules.
class ForsakenRulesTest(unittest.TestCase):
    # A fresh progress record.
    def setUp(self):
        STORE.profiles.clear()
        self.state = forsaken.load("a")

    # Levels open in order; times outside the limit are refused; the best time and grade are kept.
    def test_puzzle(self):
        self.assertFalse(forsaken.puzzle_pass(self.state, 2, 10))
        for seconds in (0, 61):
            self.assertFalse(forsaken.puzzle_pass(self.state, 1, seconds))
        self.assertTrue(forsaken.puzzle_pass(self.state, 1, 50))
        self.assertTrue(forsaken.puzzle_pass(self.state, 1, 30))
        self.assertTrue(forsaken.puzzle_pass(self.state, 1, 55))
        self.assertEqual(forsaken.puzzle_entry(self.state, 1), {"id": 1, "pass_second": 30, "start_time": 1000, "grade": forsaken.GRADE_S})
        self.assertEqual([entry["start_time"] for entry in forsaken.puzzle_list(self.state)], [1000, 87400])

    # Songs unlock by stars; the best score and combo are kept and the total adds up.
    def test_music(self):
        self.assertFalse(forsaken.music_report(self.state, 1, 2, 50, 1))
        self.assertTrue(forsaken.music_entry(self.state, 1)["is_red"])
        self.assertTrue(forsaken.music_report(self.state, 1, 1, 25, 12))
        self.assertTrue(forsaken.music_report(self.state, 1, 1, 5, 3))
        self.assertEqual(forsaken.music_entry(self.state, 1), {"episode_id": 1, "score": 25, "is_red": False, "star": 2, "combo_num": 12})
        self.assertEqual(len(forsaken.music_chapter(self.state, 1)["episodes"]), 2)
        self.assertEqual(self.state["music_score_total"], 30)
        self.assertFalse(forsaken.music_report(self.state, 1, 1, -1, 0))
        self.assertTrue(forsaken.music_read(self.state, 1, 2))
        self.assertFalse(forsaken.music_read(self.state, 9, 2))

    # Every kind of task counts its own thing, and an unknown kind is an error.
    def test_tasks(self):
        forsaken.puzzle_pass(self.state, 1, 30)
        forsaken.music_report(self.state, 1, 1, 200, 12)
        forsaken.mobius_record(self.state, 800, 0b101)
        done = {task_id for task_id, row in forsaken.TASKS.items() if forsaken.task_progress(self.state, row)[1]}
        self.assertEqual(done, {2, 3, 4, 5, 6, 7, 8})
        with self.assertRaises(ValueError):
            forsaken.task_progress(self.state, task(99, 5, 1))

    # Stars add up over several clears, and battles name their stage.
    def test_mobius(self):
        forsaken.mobius_record(self.state, 800, 0b001)
        forsaken.mobius_record(self.state, 800, 0b100)
        self.assertEqual(forsaken.mobius_list(self.state), [{"id": 9, "time_open": True, "star_bit": 0b101}])
        self.assertEqual(forsaken.mobius_routes()[800]["mobius_id"], 9)


# The maze rules.
class MazeRulesTest(unittest.TestCase):
    # Points need the point before and their opening time; outcomes give ponders once.
    def test_points(self):
        STORE.profiles.clear()
        state = maze.load("a")
        self.assertFalse(maze.report(state, 102, True))
        self.assertFalse(maze.report(state, 103, True))
        self.assertTrue(maze.report(state, 101, False))
        self.assertTrue(maze.report(state, 101, True))
        self.assertTrue(maze.report(state, 102, False))
        self.assertEqual(sorted(state["ponders"]), [7, 8])
        self.assertTrue(maze.click_red(state, 103))
        self.assertFalse(maze.click_red(state, 999))
        self.assertTrue(maze.battle_node_passed(state, 3))
        self.assertFalse(maze.battle_node_passed(state, 3))
        self.assertEqual(maze.list_body(state)["pass_fight_nodes"], [3])
        self.assertEqual({task_id for task_id, row in maze.TASKS.items() if maze.task_progress(state, row)[1]}, {50, 51})
        self.assertTrue(maze.routes()[610]["ponder_battle"])


# The shared task listing, refresh and claim.
class EventTasksTest(unittest.TestCase):
    # A fresh account with the first maze point cleared.
    def setUp(self):
        STORE.profiles.clear()
        state = maze.load("a")
        maze.report(state, 101, True)
        maze.save("a", state)

    # States and capped progress; claimed tasks stay claimed and are not claimed twice.
    def test_listing_and_claiming(self):
        listed = {entry["id"]: entry for entry in event_tasks.entries("a", (maze,))}
        self.assertEqual(listed[50]["state"], task_states.CLAIMABLE)
        self.assertEqual(listed[51]["state"], task_states.IN_PROGRESS)
        added = []
        totals, claimed = event_tasks.claim("a", (forsaken, maze), [50, 50, 51, 1, 999], lambda item, count: added.append((item, count)))
        self.assertEqual((totals, claimed, added), ({3: 5, 2000: 1}, [50], [(3, 5), (2000, 1)]))
        self.assertEqual(event_tasks.entries("a", (maze,))[0]["state"], task_states.CLAIMED)
        self.assertEqual(event_tasks.claim("a", (maze,), [50], added.append), ({}, []))

    # Only claimable tasks of these events are shown; a failure is logged.
    def test_showing_claimable_tasks(self):
        shown, logs = [], []
        listed = [{"id": 50, "state": task_states.CLAIMABLE}, {"id": 51, "state": task_states.IN_PROGRESS},
                  {"id": 777, "state": task_states.CLAIMABLE}]
        event_tasks.show_claimable((maze,), lambda: listed, shown.append, logs.append)
        self.assertEqual([entry["id"] for entry in shown], [50])
        event_tasks.show_claimable((maze,), mock.Mock(side_effect=RuntimeError("broken")), shown.append, logs.append)
        self.assertEqual(len(logs), 1)

    # Currencies and bag items are saved in their own places.
    def test_adding_rewards(self):
        calls = []
        store = support.stub("store", add_res_amount=lambda *a: calls.append("res"), add_bag_item=lambda *a: calls.append("bag"))
        event_tasks.add_to_account(store, "a", 3, 1)
        event_tasks.add_to_account(store, "a", 2000, 1)
        self.assertEqual(calls, ["res", "bag"])


# A stand-in connection that records what is sent to it.
class Player:
    account_id = "a"              # any logged-in account
    client_channel = "global"     # the English game, the usual case

    # Starts with nothing recorded.
    def __init__(self):
        self.events = []    # what happened, as (kind, detail), kept in order because order matters

    # Records a log line.
    def log(self, text):
        self.events.append(("log", text))

    # Records a message sent to the game.
    def push(self, name, body):
        self.events.append((name, body))

    # Records an answer.
    def reply(self, request, body):
        self.events.append(("reply", body))

    # The recorded kinds, without log lines.
    def sent(self):
        return [kind for kind, _detail in self.events if kind != "log"]


# The messages and battle results of both events.
class EventMessagesTest(unittest.TestCase):
    # Both events registered on one router, with services that record what they are asked.
    def setUp(self):
        STORE.profiles.clear()
        self.player, self.router, self.arguments = Player(), Router(), [41, 3]
        refresh = lambda: self.player.push("tasks", None)
        progress = lambda tower, **result: self.player.push("stage", (tower, result))
        self.forsaken = forsaken_gate.ForsakenEternity(self.player, forsaken_gate.ForsakenServices(
            refresh, progress, lambda goal, *rest: goal["a"] % 2 == 1))
        self.maze = maze_gate.PonderMaze(self.player, maze_gate.PonderServices(refresh, progress, lambda: self.arguments))
        self.forsaken.register(self.router)
        self.maze.register(self.router)

    # Sends one request and returns what was sent for it.
    def ask(self, name, **body):
        self.player.events.clear()
        self.assertTrue(self.router.dispatch(Request(name, 1, 1, body)))
        return self.player.sent()

    # Updates come before the answer in the event, after it in the maze; tasks refresh only after successes.
    def test_message_order(self):
        self.assertEqual(self.ask("c2gs_puzzle_game_pass_episode", activity_id=29, id=1, pass_second=30),
                         ["gs2c_puzzle_game_update", "reply", "tasks"])
        self.assertEqual(self.ask("c2gs_puzzle_game_pass_episode", activity_id=1), ["reply"])
        self.assertEqual(self.ask("c2gs_activity_music_game_report", activity_id=30, game_id=1, episode_id=1, score=20),
                         ["gs2c_activity_music_game_update", "reply", "tasks"])
        self.assertEqual(self.ask("c2gs_activity_music_game_clicked_red", activity_id=30, game_id=1, episode_id=2),
                         ["gs2c_activity_music_game_update", "reply"])
        self.assertEqual(self.ask("c2gs_activity_ponder_report_pass_point", activity_id=41, id=101, is_win=True),
                         ["reply", "gs2c_activity_ponder_list", "tasks"])
        self.assertEqual(self.ask("c2gs_activity_ponder_click_red", activity_id=41, id=999), ["reply"])

    # A Möbius win saves its stars (only the first three goals count) and sends the result, the stage and the tasks.
    def test_mobius_win(self):
        self.forsaken.stage_cleared(800, forsaken.mobius_routes()[800], StageResult(9, [], 0, 0, {}))
        self.assertEqual(self.player.sent(), ["stage", "gs2c_activity_mini_game_update", "tasks"])
        self.assertEqual(forsaken.load("a")["mobius"]["9"]["star_bit"], 0b101)

    # A maze battle saves its spot when the stage was started with one; failing screens are only logged.
    def test_maze_battle_and_login(self):
        self.maze.battle_won(610, maze.routes()[610], StageResult(9, [], 0, 0, {}))
        self.assertEqual(maze.load("a")["fight_nodes"], [3])
        self.arguments = []
        self.player.events.clear()
        self.maze.battle_won(610, maze.routes()[610], StageResult(9, [], 0, 0, {}))
        self.assertEqual(self.player.sent(), ["stage"])
        self.player.events.clear()
        self.forsaken.push_all()
        self.maze.push_maze()
        self.assertEqual(self.player.sent(), ["gs2c_activity_mini_game_info", "gs2c_puzzle_game_list", "gs2c_activity_music_game_info",
                                              "gs2c_activity_ponder_list"])
        self.player.push = mock.Mock(side_effect=RuntimeError("broken"))
        self.forsaken.push_all()
        self.maze.push_maze()


if __name__ == "__main__":
    unittest.main()
