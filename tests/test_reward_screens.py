# Tests of the four reward screens (story rewards, level rewards, Vulcan's Grace, outfit trial), with made-up tables.

import contextlib
import io
import os
import unittest
from unittest import mock

import support
from core import claim_states, item_ids, task_states
from core.router import Request, Router

# The made-up data files, by name.
TABLES = {
    "activity_journey.json": {"journeys": [
        {"id": 1, "node_id": 10, "chapter_name": "one", "award_type": "weapon", "weapon_id": 500, "buddy_id": 7, "count": 1},
        {"id": 2, "node_id": 20, "chapter_name": "two", "award_type": "item", "item_id": 6000, "count": 4}]},
    "level_welfare.json": {"activity_id": 7, "levels": [{"id": 1, "level": 5, "items": [[2, 30], [6000, 1]]}]},
    "vulcans_grace.json": {"activity_id": 40, "group_index": 1, "task_count_threshold": 2, "weapon_pool": [500, 501],
                           "tasks": [{"id": 1, "type": 1008, "param": [], "target": 10}, {"id": 2, "type": 1008, "param": [], "target": 20},
                                     {"id": 3, "type": 1066, "param": [], "target": 1}]},
    "skin_tryout.json": {"activities": {"19": {"episode_id": 100, "award_items": [[3, 5]], "second_award_item": 900},
                                        "46": {"episode_id": 101, "award_items": [[3, 5]]}}},
}
# Stands in for the game data reader.
GAMEDATA = support.stub("gamedata", DATA_DIR="data", read_json=lambda path: TABLES[os.path.basename(path)])


# A module of one reward feature, with the stand-in data and storage.
def load(name, store):
    return support.import_with(name, {"gamedata": GAMEDATA, "state_store": store})


STORE = support.ProfileStore()    # stands in for the saved accounts
story = load("features.story_rewards.gate", STORE)        # story rewards, with their real rules
level = load("features.level_rewards.gate", STORE)        # level rewards
vulcan = load("features.vulcans_grace.gate", STORE)       # Vulcan's Grace
outfit = load("features.outfit_trial.gate", STORE)        # outfit trials


# Gives the stand-in storage the reward functions, recording what is saved in `saved`.
def fresh_store(saved):
    STORE.profiles.clear()
    claimed = {"journeys": [], "levels": [], "gold": [], "fashion": {}}    # what each screen has recorded
    STORE.get_finished_node_ids = lambda account: [10]
    STORE.get_episodes_passed = lambda account: [100]
    STORE.get_journeys_claimed = lambda account: list(claimed["journeys"])
    STORE.mark_activity_journey_claimed = lambda account, i: claimed["journeys"].append(i)
    STORE.get_level_awards_claimed = lambda account: list(claimed["levels"])
    STORE.mark_level_award_claimed = lambda account, i: claimed["levels"].append(i)
    STORE.get_gold_equip_claimed_indexes = lambda account, activity: list(claimed["gold"])
    STORE.mark_gold_equip_claimed = lambda account, activity, i: claimed["gold"].append(i)
    STORE.get_fashion_probation_claimed = lambda account, activity: set(claimed["fashion"].get(activity, ()))
    STORE.mark_fashion_probation_claimed = lambda account, activity, i: claimed["fashion"].setdefault(activity, set()).add(i)
    STORE.add_instance = lambda account, item, buddy: saved.append(("weapon", item, buddy)) or 77
    STORE.add_bag_item = lambda account, item, count: saved.append(("bag", item, count))
    STORE.add_res_amount = lambda account, item, count: saved.append(("balance", item, count))
    STORE.add_owned_fashion = lambda account, item: saved.append(("outfit", item))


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


# What the four screens share.
class SharedTest(unittest.TestCase):
    # Claimed wins over earned.
    def test_claim_states(self):
        self.assertEqual([claim_states.of(False, False), claim_states.of(True, False), claim_states.of(False, True)],
                         [claim_states.UNCOMPLETE, claim_states.COMPLETE, claim_states.GAINED])

    # Every currency (an id up to 999) goes to a balance, the Lost Time Key (21) among them.
    # It went to the bag before, where banners could not spend it. Other items go to the bag.
    def test_screen_reward_rule(self):
        saved = []
        fresh_store(saved)
        for item in (2, 30, 21, 28, 6000):
            item_ids.add_screen_reward(STORE, "a", item, 1)
        self.assertEqual([kind for kind, *_rest in saved], ["balance", "balance", "balance", "balance", "bag"])

    # An unreadable data file leaves its screen empty instead of stopping the server.
    def test_unreadable_tables(self):
        broken = support.stub("gamedata", DATA_DIR="data", read_json=mock.Mock(side_effect=OSError("missing")))
        with contextlib.redirect_stdout(io.StringIO()) as output:
            tables = [support.import_with(f"features.{name}.rules", {"gamedata": broken})
                      for name in ("story_rewards", "level_rewards", "vulcans_grace", "outfit_trial")]
        self.assertEqual((tables[0].JOURNEYS, tables[1].LEVELS, tables[2].CONFIG, tables[3].TRIALS), ([], [], {}, {}))
        self.assertEqual(output.getvalue().count("WARNING"), 4)


# Sends requests to one screen and records what comes back.
class ScreenTest(unittest.TestCase):
    # A new account, a stand-in connection and records of saves and resends.
    def setUp(self):
        self.saved, self.player, self.router = [], Player(), Router()
        fresh_store(self.saved)

    # A function that records that something was resent.
    def resend(self, what):
        return lambda *arguments: self.player.push(what, arguments)

    # Sends one request and returns what was sent for it.
    def ask(self, name, **body):
        self.player.events.clear()
        self.assertTrue(self.router.dispatch(Request(name, 1, 1, body)))
        return self.player.sent()


# Memory of Babel Tower.
class StoryRewardsTest(ScreenTest):
    # A finished stage's weapon is claimed once; locked and unknown rewards get no answer.
    def test_claiming(self):
        screen = story.StoryRewards(self.player, self.resend("weapons"), self.resend("bag"))
        screen.register(self.router)
        self.assertEqual(self.ask("c2gs_activity_journey_gain", id=2), [])
        self.assertEqual(self.ask("c2gs_activity_journey_gain", id=9), [])
        self.assertEqual(self.ask("c2gs_activity_journey_gain", id=1),
                         ["reply", "gs2c_activity_journey_list", "gs2c_activity_journey_update", "weapons", "gs2c_award_record"])
        self.assertEqual(self.ask("c2gs_activity_journey_gain", id=1), [])
        self.assertEqual(self.saved, [("weapon", 500, 7)])

    # An item reward goes to the bag; storage failures are only logged.
    def test_item_reward_and_failures(self):
        screen = story.StoryRewards(self.player, self.resend("weapons"), self.resend("bag"))
        screen.register(self.router)
        STORE.get_finished_node_ids = lambda account: [20]
        self.assertIn("bag", self.ask("c2gs_activity_journey_gain", id=2))
        self.assertEqual(self.saved, [("bag", 6000, 4)])
        STORE.get_journeys_claimed = mock.Mock(side_effect=RuntimeError("broken"))
        self.assertEqual(self.ask("c2gs_activity_journey_gain", id=1), [])
        screen.push_list()
        screen._push_state(TABLES["activity_journey.json"]["journeys"][0])


# Vision Expansion.
class LevelRewardsTest(ScreenTest):
    # The level is required; a claim gives everything once.
    def test_claiming(self):
        seer = {"level": 4}
        screen = level.LevelRewards(self.player, lambda: seer["level"], self.resend("bag"), self.resend("balances"))
        screen.register(self.router)
        self.assertEqual(self.ask("c2gs_activity_level_award_gain", level_award_id=1), [])
        seer["level"] = 5
        self.assertEqual(self.ask("c2gs_activity_level_award_gain", level_award_id=1),
                         ["reply", "bag", "balances", "gs2c_activity_level_award", "gs2c_award_record"])
        self.assertEqual(self.ask("c2gs_activity_level_award_gain", level_award_id=1), [])
        self.assertEqual(self.ask("c2gs_activity_level_award_gain", level_award_id=9), [])
        self.assertEqual(self.saved, [("balance", 2, 30), ("bag", 6000, 1)])
        STORE.get_level_awards_claimed = mock.Mock(side_effect=RuntimeError("broken"))
        self.assertEqual(self.ask("c2gs_activity_level_award_gain", level_award_id=1), [])
        screen.push_list()


# Vulcan's Grace.
class VulcansGraceTest(ScreenTest):
    # Sends a pick of `weapon` and returns what was sent for it.
    def pick(self, weapon, activity=40, index=1):
        return self.ask("c2gs_activity_gold_equip_gain", activity_id=activity, index=index, equip_id=weapon)

    # Enough tasks, a weapon from the list and one pick only.
    def test_picking(self):
        seer = {"level": 15, "draws": 0}
        screen = vulcan.VulcansGrace(self.player, {500: {"buddy_id": 7}}, lambda: dict(seer), self.resend("weapons"))
        screen.register(self.router)
        self.assertEqual(self.pick(500), [])    # one task done, two needed
        seer["level"] = 20
        for refused in (self.pick(500, activity=1), self.pick(500, index=2), self.pick(9), self.pick(501)):
            self.assertEqual(refused, [])    # 501 is listed but has no weapon data
        self.assertEqual(self.pick(500), ["reply", "weapons", "gs2c_activity_gold_equip_info", "gs2c_award_record"])
        self.assertEqual(self.pick(500), [])
        self.assertEqual(self.saved, [("weapon", 500, 7)])
        STORE.get_gold_equip_claimed_indexes = mock.Mock(side_effect=RuntimeError("broken"))
        self.assertEqual(self.pick(500), [])
        screen.push_info()
        self.player.account_id = ""
        self.player.events.clear()
        screen.push_info()
        self.assertEqual(self.player.events, [])


# The kinds of task Vulcan's Grace has. Each reads one figure of the account's facts.
class VulcanTasksTest(unittest.TestCase):
    # Every task kind is done at its target, and not one short of it. Only the weapon event's rules are used.
    def test_each_kind_of_task(self):
        rules = vulcan.rules
        facts = {"level": 40, "draws": 30, "nodes": {910017}, "item_history": {42: 3500}, "fish_stars": {10: 1},
                 "score": 70000, "passed": {106}}
        short = {"level": 39, "draws": 29, "nodes": set(), "item_history": {42: 3499}, "fish_stars": {10: 0},
                 "score": 69999, "passed": {105}}
        tasks = [{"type": 1008, "param": [], "target": 40}, {"type": 1066, "param": [], "target": 30},
                 {"type": 1083, "param": [910017], "target": 1}, {"type": 1121, "param": [42], "target": 3500},
                 {"type": 1187, "param": [35, 10], "target": 1}, {"type": 1189, "param": [36], "target": 70000},
                 {"type": 1190, "param": [41, 106], "target": 1}]
        self.assertEqual([rules.task_done(task, facts) for task in tasks], [True] * 7)
        self.assertEqual([rules.task_done(task, short) for task in tasks], [False] * 7)
        self.assertEqual(rules.completed_tasks(facts), 3)    # the made-up table lists two level tasks and a draw task, all met


# The event's tasks in the game's task list. The game's task screen reads its figures from there.
# (They were never sent, so every task of the event showed 0/0 and the weapon seemed to need nothing.)
class VulcanTaskListTest(ScreenTest):
    # Every task is listed with its figure up to its target; a done one is sent as taken, since it pays nothing itself.
    def test_entries(self):
        facts = {"level": 15, "draws": 0, "nodes": set(), "item_history": {}, "fish_stars": {}, "score": 0, "passed": set()}
        screen = vulcan.VulcansGrace(self.player, {}, lambda: dict(facts), self.resend("weapons"))
        states = lambda: [(entry["state"], entry["progress"][0]["progress"]) for entry in screen.task_entries()]
        self.assertEqual(states(), [(task_states.CLAIMED, 10), (task_states.IN_PROGRESS, 15), (task_states.IN_PROGRESS, 0)])
        facts.update(level=25, draws=7)
        self.assertEqual(states(), [(task_states.CLAIMED, 10), (task_states.CLAIMED, 20), (task_states.CLAIMED, 1)])
        self.assertEqual([entry["id"] for entry in screen.task_entries()], [1, 2, 3])
        self.player.account_id = ""
        self.assertEqual(screen.task_entries(), [])    # nobody is logged in

# The outfit trials.
class OutfitTrialTest(ScreenTest):
    # Each slot needs the passed stage and is claimed once; the outfit slot only where there is an outfit.
    def test_claiming(self):
        screen = outfit.OutfitTrial(self.player, self.resend("outfits"), self.resend("bag"), self.resend("balances"))
        screen.register(self.router)
        claim, info = "c2gs_activity_fashion_probation_get_award", "gs2c_activity_fashion_probation_info"
        for activity, slot in ((46, 2), (19, 3), (46, 1), (99, 1)):
            self.assertEqual(self.ask(claim, activity_id=activity, activity_arg=slot), [])
        self.assertEqual(self.ask(claim, activity_id=19, activity_arg=1), ["bag", "balances", info, "reply", "gs2c_award_record"])
        self.assertEqual(self.ask(claim, activity_id=19, activity_arg=1), [])
        self.assertEqual(self.ask(claim, activity_id=19, activity_arg=2), ["outfits", info, "reply", "gs2c_award_record"])
        self.assertEqual(self.saved, [("balance", 3, 5), ("outfit", 900)])

    # Login sends every trial, a passed stage only its own; unknown ids and storage failures send nothing.
    def test_pushes(self):
        screen = outfit.OutfitTrial(self.player, self.resend("outfits"), self.resend("bag"), self.resend("balances"))
        screen.register(self.router)
        screen.push_all()
        self.assertEqual(len(self.player.sent()), 2)
        self.player.events.clear()
        screen.stage_passed(101)
        screen.push_info(99)
        self.assertEqual(self.player.events[0][1], {"activity_id": 46, "state": claim_states.UNCOMPLETE,
                                                    "second_award_state": claim_states.UNCOMPLETE})
        self.assertEqual(len(self.player.sent()), 1)
        STORE.get_episodes_passed = mock.Mock(side_effect=RuntimeError("broken"))
        self.assertEqual(self.ask("c2gs_activity_fashion_probation_get_award", activity_id=19, activity_arg=1), [])
        screen.push_all()
        self.assertEqual(self.player.sent(), [])


if __name__ == "__main__":
    unittest.main()
