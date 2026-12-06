# Tests of the shooting game (features/shooting_game) and the fishing game (features/fishing), with made-up tables.

import unittest
from unittest import mock

import support
from core import task_states
from core.router import Request, Router

# Two targets (the second pays a bag item); random shots cost 1 of item 39 and give item 40; aimed ones cost 10 of item 40.
SHOOTING = {"activity_id": 33, "consume_id": 39, "consume_count": 1, "accurate_consume_id": 40, "accurate_consume_count": 10,
            "byproduct_item_id": 40, "byproduct_item_count": 1,
            "targets": [{"type": 1, "quality": 3, "award_id": 5, "items": [[3, 25]]}, {"type": 2, "quality": 4, "award_id": 0, "items": [[1500, 1]]}],
            "daily_login_task": {"id": 29704, "condition_id": 1, "condition_value": 1, "items": [[39, 1]]},
            "counter_tasks": [{"id": 29705, "condition_id": 2, "counter": "clarity", "value": 80, "items": [[39, 1]]},
                              {"id": 29708, "condition_id": 3, "counter": "commissions", "value": 2, "items": [[39, 1]]}]}
# One fishing stage, a task for passing it and one for a stage with all three stars.
FISH_FILES = {"fish_game.json": {"35": {"activity_id": 35}}, "fish_game_stage.json": {"stages": [{"id": 1}]},
              "fish_game_task_awards.json": {"tasks": {"1": {"kind": "clear_stage", "stage_id": 1, "items": [[3, 5]]},
                                                       "2": {"kind": "star3", "star3_count": 1, "items": [[3, 6]]}}}}
FILES = {"shooting_game.json": SHOOTING, **FISH_FILES}    # every data file the two games read
GAMEDATA = support.stub("gamedata", DATA_DIR="data", read_json=lambda path: FILES[path.replace("\\", "/").split("/")[-1]])    # reads them
STORE = support.ProfileStore()    # stands in for the saved accounts; each test adds the functions it needs
CLOCK = support.stub("clock", time=lambda: 100_000)    # a fixed moment, in game day 0 plus a bit
STUBS = {"gamedata": GAMEDATA, "state_store": STORE, "clock": CLOCK}    # what the modules import
shooting = support.import_with("features.shooting_game.rules", STUBS)    # the real shooting rules
fishing = support.import_with("features.fishing.rules", STUBS)    # the real fishing rules
shooting_gate = support.import_with("features.shooting_game.gate", STUBS)    # tested with the rules
fishing_gate = support.import_with("features.fishing.gate", STUBS)    # tested with the rules


# A random choice that always takes the last candidate.
class LastChoice:
    # The last of `options`.
    def choice(self, options):
        return options[-1]


# The shooting rules.
class ShootingRulesTest(unittest.TestCase):
    # Aimed shots hit the chosen target once; random ones choose among those left; the view hides prizes.
    def test_hitting(self):
        targets = shooting.new_targets()
        self.assertEqual(shooting.hit_by(targets, shooting.AIMED_SHOT, 1)["index"], 1)
        targets[1]["is_invalid"] = True
        self.assertIsNone(shooting.hit_by(targets, shooting.AIMED_SHOT, 2))
        self.assertEqual(shooting.hit_by(targets, shooting.RANDOM_SHOT, None, rng=LastChoice())["index"], 1)
        targets[0]["is_invalid"] = True
        self.assertIsNone(shooting.hit_by(targets, shooting.RANDOM_SHOT, None))
        self.assertNotIn("items", shooting.target_view(targets[0]))
        self.assertEqual((shooting.shot_cost(0), shooting.shot_cost(1), shooting.shot_cost(2)), ((39, 1), (40, 10), (39, 1)))

    # The login task is claimable until claimed today; counter tasks follow their counts.
    def test_tasks(self):
        states = lambda day, logged: [entry["state"] for entry in shooting.task_entries(day, 7, logged)]
        progress = task_states.IN_PROGRESS
        self.assertEqual(states(6, True), [task_states.CLAIMABLE, progress, progress])
        self.assertEqual(states(7, True), [task_states.CLAIMED, progress, progress])
        self.assertEqual(states(None, False), [progress, progress])

    # A counter task shows its count up to its target, is claimable once reached, and claimed afterwards.
    # (These tasks used to stay at zero for ever: nothing counted them.)
    def test_counter_tasks(self):
        entries = shooting.task_entries(7, 7, True, {"clarity": 50, "commissions": 5}, set())
        self.assertEqual([(e["id"], e["state"], e["progress"][0]["progress"]) for e in entries[1:]],
                         [(29705, task_states.IN_PROGRESS, 50), (29708, task_states.CLAIMABLE, 2)])
        entries = shooting.task_entries(7, 7, True, {"commissions": 2}, {29708})
        self.assertEqual(entries[2]["state"], task_states.CLAIMED)
        counts = {"clarity": 100, "commissions": 1}
        self.assertEqual([task["id"] for task in shooting.claimable_counter_tasks([29705, 29708, 1], counts, set())], [29705])
        self.assertEqual(shooting.claimable_counter_tasks([29705], counts, {29705}), [])
        self.assertEqual([task["id"] for task in shooting.completed_by("clarity", 70, 90)], [29705])
        self.assertEqual(shooting.completed_by("clarity", 80, 90), [])


# The fishing rules.
class FishingRulesTest(unittest.TestCase):
    # Passing and full stars count for their own tasks.
    def test_tasks_and_claims(self):
        episodes = {1: {"star_map": [1, 2, 3], "is_pass": True}}
        self.assertEqual(fishing.task_progress(fishing.TASKS[1], episodes), (True, 1))
        self.assertEqual(fishing.task_progress(fishing.TASKS[2], episodes), (True, 1))
        self.assertEqual([entry["state"] for entry in fishing.task_entries({}, {2})], [task_states.IN_PROGRESS, task_states.CLAIMED])
        STORE.get_fish_game_tasks_claimed = lambda account: set()
        STORE.get_fish_game_episodes = lambda account: episodes
        STORE.mark_fish_game_task_claimed = lambda account, task: None
        self.assertEqual(fishing.claim_tasks("a", [1, 1, 3], lambda item, count: None), ({3: 5}, [1]))
        self.assertEqual(fishing.stage_list(episodes), [{"episode_id": 1, "score": 0, "star_map": [1, 2, 3], "is_pass": True}])

    # A missing table leaves the events inert.
    def test_missing_files(self):
        with mock.patch.object(fishing.gamedata, "read_json", side_effect=OSError("gone")):
            self.assertEqual(fishing._load()[0], {})
            self.assertEqual(shooting._load(), {})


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


# The messages of both games, with stand-in storage.
class ArcadeMessagesTest(unittest.TestCase):
    # One account with 1 random shot and 10 aimed-shot items.
    def setUp(self):
        self.res, self.record, self.board = {39: 1, 40: 10}, [], {}
        STORE.get_shooting_game_state = lambda account: self.board
        STORE.set_shooting_game_targets = lambda account, targets, day: self.board.update(targets=targets, day_index=day)
        STORE.get_res_amounts = lambda account: self.res
        STORE.add_res_amount = lambda account, item, count: self.res.__setitem__(item, self.res.get(item, 0) + count)
        STORE.add_bag_item = lambda account, item, count: self.record.append(("bag", item, count))
        STORE.add_shooting_game_reward = lambda account, item, count: self.record.append(("won", item, count))
        STORE.get_shooting_game_rewards = lambda account: {3: 25}
        STORE.set_fish_game_episode = lambda account, stage, score, stars, passed: {"episode_id": stage, "score": score, "star_map": stars,
                                                                                    "is_pass": passed}
        self.player, self.router = Player(), Router()
        push = lambda name: lambda *args: self.player.push(name, args)    # a service that records its use in order
        self.shooting = shooting_gate.ShootingGame(self.player, push("bag"), push("resources"), push("task"))
        self.counts, self.claimed = {}, set()    # the saved event counts and claimed counter tasks
        STORE.get_shooting_counts = lambda account: dict(self.counts)
        STORE.add_shooting_count = lambda account, name, amount: self.counts.__setitem__(name, self.counts.get(name, 0) + amount)
        STORE.get_shooting_tasks_claimed = lambda account: set(self.claimed)
        STORE.mark_shooting_task_claimed = lambda account, task: self.claimed.add(task)
        STORE.get_daily_login_claimed_day = lambda account: None
        self.fishing = fishing_gate.Fishing(self.player, lambda: [{"id": 1, "state": task_states.CLAIMABLE}], push("task_info"))
        self.shooting.register(self.router)
        self.fishing.register(self.router)

    # Sends one request and returns what was sent for it.
    def ask(self, name, **body):
        self.player.events.clear()
        self.assertTrue(self.router.dispatch(Request(name, 1, 1, body)))
        return self.player.sent()

    # A random shot pays one item, wins its prizes plus the bonus, and answers before the screens.
    def test_shots(self):
        with mock.patch.object(shooting.random, "choice", LastChoice().choice):
            self.assertEqual(self.ask("c2gs_activity_shooting_game_shoot"),
                             ["reply", "gs2c_activity_shooting_game_update", "bag", "resources", "gs2c_award_record"])
        self.assertEqual((self.res[39], self.res[40]), (0, 11))
        self.assertEqual(self.record, [("bag", 1500, 1), ("won", 1500, 1), ("won", 40, 1)])
        self.assertEqual(self.ask("c2gs_activity_shooting_game_shoot"), [])
        self.assertEqual(self.ask("c2gs_activity_shooting_game_shoot", type=1, target_index=2), [])
        self.assertEqual(self.ask("c2gs_activity_shooting_game_record"), ["reply"])

    # The login task pays once a day.
    def test_login_task(self):
        claimed = {}
        STORE.get_daily_login_claimed_day = lambda account: claimed.get("day")
        STORE.mark_daily_login_claimed = lambda account, day: claimed.update(day=day)
        self.assertEqual(self.shooting.claim_tasks([29704]), ({39: 1}, [29704]))
        self.assertEqual(self.shooting.claim_tasks([29704]), ({}, []))
        self.assertEqual(self.shooting.claim_tasks([1]), ({}, []))
        self.assertEqual(len(self.shooting.task_entries()), 3)

    # Clarity spent and commissions done count towards the event.
    # The task that is completed is shown as it is, and claiming pays each finished task once.
    def test_counter_tasks_count_and_pay(self):
        STORE.add_res_amount = lambda account, item, count: self.record.append(("res", item, count))
        self.shooting.count_clarity(50)
        self.assertEqual(self.player.sent(), [])    # nothing completed yet
        self.shooting.count_clarity(40)
        self.assertEqual(self.player.sent(), ["task"])
        self.assertEqual(self.player.events[-1][1][0]["state"], task_states.CLAIMABLE)
        self.shooting.count_commission()
        self.shooting.count_clarity(5)    # no further task completed
        self.assertEqual(self.counts, {"clarity": 95, "commissions": 1})
        self.assertEqual(len(self.player.sent()), 1)
        self.assertEqual(self.shooting.claim_tasks([29705, 29705, 29708]), ({39: 1}, [29705]))
        self.assertEqual(self.shooting.claim_tasks([29705]), ({}, []))
        self.player.account_id = ""
        self.shooting.count_clarity(500)    # nobody is logged in: nothing is counted
        self.assertEqual(self.counts["clarity"], 95)

    # Fishing sends the stage, shows ready tasks, then answers; failures give no answer.
    # An unknown stage is refused (it was answered "success").
    def test_fishing_results(self):
        self.assertEqual(self.ask("c2gs_activity_pass_fish_game_episode", episode_id=1, soce=5, finsh_star=[1]),
                         ["gs2c_activity_update_fish_game_episode_data", "task_info", "reply"])
        self.assertEqual(self.ask("c2gs_activity_pass_fish_game_episode", episode_id=9), ["reply"])
        self.assertIn(("reply", {"errcode": 1}), self.player.events)
        self.assertEqual(self.ask("c2gs_activity_pass_fish_game_episode"), [])

    # Failing screens are only logged.
    def test_failing_screens(self):
        STORE.get_fish_game_episodes = lambda account: {}
        self.fishing.push_stages()
        self.shooting.push_board()
        self.assertEqual(self.player.sent(), ["gs2c_activity_fish_game_data", "gs2c_activity_shooting_game_info"])
        self.player.push = mock.Mock(side_effect=RuntimeError("broken"))
        self.fishing.push_stages()
        self.shooting.push_board()
        self.fishing._push_stage({"episode_id": 1})
        self.shooting._push_hit(shooting.new_targets()[0])
        self.shooting._push_awards({3: 1})


if __name__ == "__main__":
    unittest.main()
