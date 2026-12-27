# Tests of the task list and claims (features/tasks), the new player tasks and Stellar Resonance, with made-up tables.

import contextlib
import io
import os
import unittest
from unittest import mock

import support
from core import task_states
from core.router import Request, Router

# The made-up data files, by name.
TABLES = {
    "chapter_progress_tasks.json": {"tasks": {"100": {"node_id": 7, "items": [[2, 50]]},
                                              "101": {"node_id": 8, "items": [[5000, 1]]}}},
    "newbie_task_conditions.json": {"tasks": [
        {"id": 1, "type": 1083, "value": 1, "params": [7], "trackable": True},
        {"id": 2, "type": 1140, "value": 5, "params": [], "trackable": True},
        {"id": 3, "type": 1083, "value": 1, "params": [7], "trackable": True},    # no reward in the table
        {"id": 4, "type": 1083, "value": 1, "params": [7], "trackable": False}]},
    "newbie_task_group_awards.json": {"groups": {"201": {"items": [[5000, 2], [22, 3], [3004009, 1]]},
                                                 "202": {"items": []}}},
    "newbie_task_awards.json": {"tasks": {"1": {"items": [[2, 10], [21, 1]]}, "2": {"items": []}}},
    "version_episode_stages.json": {"stages": [
        {"point_id": 600001, "fight_id": 9, "map_id": 90, "room_id": 91, "name": "Wave", "difficulty": "I",
         "recom_fight_val": 1, "fight_cost": 2, "award_group": 3, "reward": {"item_id": 41, "count": 10}}]},
    "version_episode_tasks.json": {"group_id": 332, "tasks": [
        {"id": 701, "kind": "clear_point", "point_id": 600001, "items": [[3, 40]]},
        {"id": 702, "kind": "coins", "threshold": 25, "items": [[5000, 1]]}]},
}


# One made-up data file.
def read(path):
    return TABLES[os.path.basename(path)]


# Stands in for state_store: stage records, claims, the bag and currencies.
class Store(support.ProfileStore):
    # A new account that cleared story stage 7.
    def reset(self):
        self.finished, self.res, self.bag, self.claimed = [7], {}, {}, {}
        self.draws, self.upgrades, self.scores, self.bosses, self.favor, self.characters = 0, 0, {}, {}, {}, {}
        self.weapons, self.hard, self.curse, self.tutorial, self.linear, self.stars = {}, {}, {}, {}, {}, {}
        self.episodes, self.coins, self.buildings, self.spent, self.skills, self.peripheral = {}, 0, {}, {}, {}, {}

    # How much of a currency was spent.
    def get_res_spent(self, account, item):
        return self.spent.get(item, 0)

    # Skill upgrades by character.
    def get_skill_upgrades_by_buddy(self, account):
        return dict(self.skills)

    # The level of each building.
    def get_building_levels(self, account):
        return dict(self.buildings)

    # Finished story stages.
    def get_finished_node_ids(self, account):
        return list(self.finished)

    # Changes a currency.
    def add_res_amount(self, account, item, count):
        self.res[item] = self.res.get(item, 0) + count

    # Adds to the bag and returns the new total.
    def add_bag_item(self, account, item, count):
        self.bag[item] = self.bag.get(item, 0) + count
        return self.bag[item]

    # One kind of claimed ids.
    def _claims(self, kind):
        return self.claimed.setdefault(kind, [])

    # Claimed chapter tasks.
    def get_chapter_tasks_claimed(self, account):
        return list(self._claims("chapter"))

    # Claims a chapter task.
    def mark_chapter_task_claimed(self, account, task):
        self._claims("chapter").append(task)

    # Claimed new player tasks.
    def get_newbie_tasks_claimed(self, account):
        return list(self._claims("newbie"))

    # Claims a new player task.
    def mark_newbie_task_claimed(self, account, task):
        self._claims("newbie").append(task)

    # Claimed phases.
    def get_newbie_task_groups_claimed(self, account):
        return list(self._claims("phase"))

    # Claims a phase.
    def mark_newbie_task_group_claimed(self, account, phase):
        self._claims("phase").append(phase)

    # Claimed event tasks.
    def get_version_episode_tasks_claimed(self, account):
        return set(self._claims("stellar"))

    # Claims an event task.
    def mark_version_episode_task_claimed(self, account, task):
        self._claims("stellar").append(task)

    # The event's clears and coins.
    def get_version_episode_state(self, account):
        return {"episodes": dict(self.episodes), "lifetime_coin_earned": self.coins}

    # Records a clear.
    def mark_version_episode_pass(self, account, stage):
        self.episodes[str(stage)] = {"is_pass": True}

    # Adds to the coin total.
    def add_version_episode_lifetime_coin(self, account, count):
        self.coins += count
        return self.coins

    # Ancient Mark upgrades.
    def get_puzzle_upgrade_count(self, account):
        return self.upgrades

    # Endless scores.
    def get_infinite_scores(self, account):
        return self.scores

    # Beaten bosses.
    def get_boss_fight_pass_times(self, account):
        return self.bosses

    # Owned characters.
    def list_owned_buddy_ids(self, account):
        return list(self.characters)

    # A character's level.
    def get_buddy_progress(self, account, character):
        return {"lv": self.characters[character]}

    # A character's affection.
    def get_buddy_favor(self, account, character):
        return {"favor_lv": self.favor.get(character, 0)}

    # Weapons by uuid.
    def list_instances(self, account):
        return self.weapons

    # Hard stage records.
    def get_hardmode(self, account):
        return {"points": self.hard}

    # A Tome of Fate result.
    def get_curse_run_result(self, account, stage):
        return self.curse.get(stage)

    # Tutorial floors passed.
    def get_buddy_teach_progress(self, account):
        return self.tutorial

    # Head Librarian progress.
    def get_linear_progress(self, account):
        return self.linear

    # Material stage stars.
    def get_material_point_stars(self, account, stage):
        return self.stars.get(stage, [])


STORE = Store()    # the saved account
STORE.reset()
RETRIEVAL = support.stub("features.retrieval.rules", load=lambda account: None,
                         total_draws=lambda saved: STORE.draws)    # lifetime banner draws
MULTIVERSE = support.stub("features.multiverse.rules", load=lambda account: {},
                          fixed_stars=lambda saved, stage: STORE.peripheral.get(stage, []))    # Peripheral Area stars
STUBS = {    # what the real modules are replaced with
    "gamedata": support.stub("gamedata", DATA_DIR="data", read_json=read), "state_store": STORE,
    "features.retrieval.rules": RETRIEVAL, "features.multiverse.rules": MULTIVERSE}
# Modules rebuilt around the stand-ins, and forgotten again so other tests do not find them.
MODULES = ["features.retrieval.rules", "features.multiverse.rules"] + ["features." + name for name in (
    "tasks.chapter", "tasks.gate", "new_player_tasks.data", "new_player_tasks.rules", "new_player_tasks.gate",
    "stellar_resonance.data", "stellar_resonance.rules", "stellar_resonance.gate")]
support.forget(*MODULES)
tasks_gate = support.import_with("features.tasks.gate", STUBS)    # imports the chapter tasks
newbie_gate = support.import_with("features.new_player_tasks.gate", STUBS)    # the new player tasks
stellar_gate = support.import_with("features.stellar_resonance.gate", STUBS)    # Stellar Resonance
chapter, newbie, stellar = tasks_gate.chapter, newbie_gate.rules, stellar_gate.rules    # their rules
support.forget(*MODULES)

# What other systems know about stages: one stage of each kind.
RECORDS = newbie.StageRecords(
    hard_stage_stars=lambda stage: {20: 3}.get(stage), tutorial_floors={10030001: 2},
    linear_stages={30: {"linear_id": 4}}, material_stages={40: 5}, log=mock.Mock())


# One task of a goal type.
def goal(kind, value=1, params=(7,)):
    return {"id": 9, "type": kind, "value": value, "params": list(params), "trackable": True}


# A stand-in connection that records what is sent to it.
class Player:
    account_id = "a"    # any logged-in account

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

    # Every recorded detail of one kind.
    def all(self, kind):
        return [detail for found, detail in self.events if found == kind]


# New player goals.
class NewPlayerRulesTest(unittest.TestCase):
    # A new account.
    def setUp(self):
        STORE.reset()

    # Each goal type reads its own record.
    def test_goals(self):
        STORE.draws, STORE.upgrades, STORE.scores = 6, 2, {"1001": {"score": 300}}
        STORE.characters, STORE.favor, STORE.bosses = {1: 20, 2: 5}, {1: 3}, {"88": 1}
        STORE.weapons = {1: {"lv": 40}, 2: {"lv": 1}}
        for task, expected in ((goal(1083), (1, True)), (goal(1083, params=[8]), (0, False)),
                               (goal(1140, 5), (6, True)), (goal(1134, 3), (2, False)),
                               (goal(1128, 3, [20]), (3, True)), (goal(1128, 3, [21]), (0, False)),
                               (goal(1102, 100, [1001]), (300, True)), (goal(1153, params=[88]), (1, True)),
                               (goal(1153, params=[89]), (0, False)), (goal(1145, 3), (3, True)),
                               (goal(1046, 1, [0, 20]), (1, True)), (goal(1049, 2, [0, 40]), (1, False)),
                               (goal(9999), (0, False)), (goal(1024, params=[]), (0, False))):
            self.assertEqual(newbie.progress("a", task, RECORDS), expected, task)

    # A building goal reads the saved level of its building, so a building upgraded before the goal existed counts.
    # The Babel Tower goals were never checked: they were marked as not followed and had no goal type.
    def test_building_level_goal(self):
        for levels, expected in (({}, (0, False)), ({1: 1}, (1, False)), ({1: 2}, (2, True)), ({1: 5, 2: 1}, (5, True)),
                                 ({2: 9}, (0, False))):
            STORE.buildings = levels
            self.assertEqual(newbie.progress("a", goal(1132, 2, [1]), RECORDS), expected, levels)

    # The goals that were marked as not followed: items spent, Peripheral Area stars and one character's skill upgrades.
    # They never completed for any account, whatever it had done.
    def test_spent_stars_and_skill_goals(self):
        STORE.spent, STORE.peripheral, STORE.skills = {28: 300}, {20100003: [1, 3]}, {1: 4, 2: 10}
        for task, expected in ((goal(1120, 250, [28]), (300, True)), (goal(1120, 500, [28]), (300, False)),
                               (goal(1120, 250, [29]), (0, False)), (goal(1086, 1, [20100003, 1]), (1, True)),
                               (goal(1086, 1, [20100003, 3]), (2, False)), (goal(1086, 1, [20100005, 1]), (0, False)),
                               (goal(1037, 1, [10]), (1, True)), (goal(1037, 1, [11]), (0, False)),
                               (goal(1037, 3, [4]), (2, False)), (goal(1037, 2, [4]), (2, True))):
            self.assertEqual(newbie.progress("a", task, RECORDS), expected, task)
        STORE.skills = {1: 4, 2: 9}    # spread over characters, none has ten
        self.assertEqual(newbie.progress("a", goal(1037, 1, [10]), RECORDS), (0, False))
        STORE.skills = {}
        self.assertEqual(newbie.progress("a", goal(1037, 1, [10]), RECORDS), (0, False))

    # A "pass this stage" goal checks each kind of stage record.
    def test_stage_goals(self):
        for stage in (50, 30, 40, 10030001):    # nothing passed yet
            self.assertEqual(newbie.progress("a", goal(1024, params=[stage]), RECORDS), (0, False), stage)
        STORE.hard, STORE.curse, STORE.stars = {"60": {"clears": 2}, "61": None}, {70: {"x": 1}}, {5: [1, 2]}
        STORE.linear, STORE.tutorial = {"4": {"passed": True}}, {"10030001": 2}
        for stage, expected in ((60, (1, True)), (61, (0, False)), (70, (1, True)), (30, (1, True)),
                                (40, (2, True)), (10030001, (2, True))):
            self.assertEqual(newbie.progress("a", goal(1024, params=[stage]), RECORDS), expected, stage)

    # Untracked tasks, logged-out players and errors count as not started.
    def test_not_checked(self):
        self.assertEqual(newbie.progress("", goal(1083), RECORDS), (0, False))
        self.assertEqual(newbie.progress("a", {**goal(1083), "trackable": False}, RECORDS), (0, False))
        STORE.characters = {1: 1}
        RECORDS.log.reset_mock()
        self.assertEqual(newbie.progress("a", goal(1046, 1, []), RECORDS), (0, False))    # no level to compare
        RECORDS.log.assert_called_once()

    # Complete tasks pay once; keys go to the currency balance, where banners charge them (they went to the bag).
    # A task without a reward row stays unclaimed.
    def test_claim(self):
        STORE.draws = 9
        totals, claimed = newbie.claim("a", [1, 2, 3, 4, 99], RECORDS)
        self.assertEqual((totals, claimed), ({2: 10, 21: 1}, [1, 2]))
        self.assertEqual((STORE.res, STORE.bag), ({2: 10, 21: 1}, {}))
        self.assertEqual(newbie.claim("a", [1], RECORDS), ({}, []))
        self.assertEqual(newbie.claim("", [1], RECORDS), ({}, []))
        states = {entry["id"]: entry["state"] for entry in newbie.entries("a", RECORDS)}
        self.assertEqual((states[1], states[3], states[4]),
                         (task_states.CLAIMED, task_states.CLAIMABLE, task_states.IN_PROGRESS))

    # Phases are claimed in order and show up to the one being worked on.
    def test_phases(self):
        self.assertEqual((newbie.next_phase("a"), len(newbie.phase_states("a"))), (201, 1))
        STORE.claimed["phase"] = [201]
        self.assertEqual([phase["state"] for phase in newbie.phase_states("a")], [4, 0])
        STORE.claimed["phase"] = list(range(201, 208))
        self.assertEqual((newbie.next_phase("a"), len(newbie.phase_states("a"))), (None, 7))
        self.assertEqual(newbie.grant_phase_reward("a", 201), [(5000, 2), (22, 3), (3004009, 1)])
        self.assertEqual((STORE.res.get(22), STORE.bag.get(22)), (3, None))    # the key is a currency, not a bag item
        self.assertEqual(STORE.bag.get(3004009), 1)    # the outfit goes through the grant that makes outfits owned
        self.assertIsNone(newbie.grant_phase_reward("a", 207))


# The phase messages.
class NewPlayerMessagesTest(unittest.TestCase):
    # A new account and a connection with the feature.
    def setUp(self):
        STORE.reset()
        self.player, self.router, self.push_bag = Player(), Router(), mock.Mock()
        self.feature = newbie_gate.NewPlayerTasks(self.player, RECORDS, self.push_bag, mock.Mock())
        self.feature.register(self.router)

    # Asks to claim a phase.
    def claim(self, phase):
        self.player.events.clear()
        self.router.dispatch(Request("c2gs_task_group_submit", 1, 1, {"id": phase}))
        return self.player.sent()

    # The next phase pays and updates; others are only answered.
    def test_phase_claim(self):
        self.assertEqual(self.claim(202), ["reply"])
        self.assertEqual(self.claim(201),
                         ["gs2c_award_record", "gs2c_task_group_list", "gs2c_task_group_award_list", "reply"])
        self.assertEqual(self.claim(202), ["gs2c_task_group_list", "gs2c_task_group_award_list", "reply"])
        self.assertEqual(self.claim(203), ["gs2c_task_group_list", "gs2c_task_group_award_list", "reply"])
        self.assertEqual(self.push_bag.call_count, 2)

    # The feature answers for the connection's account, and its pushes log errors.
    def test_questions(self):
        self.assertEqual(self.feature.progress(goal(1083)), (1, True))
        self.assertEqual(len(self.feature.task_entries()), 4)
        self.assertEqual(self.feature.claim_tasks([1])[1], [1])
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        for push in (self.feature.push_phases, self.feature.push_claimed_phases):
            self.player.events.clear()
            push()
            self.assertIn("failed", self.player.events[-1][1])


# Stellar Resonance.
class StellarTest(unittest.TestCase):
    # A new account and a connection with the event.
    def setUp(self):
        STORE.reset()
        self.player, self.router = Player(), Router()
        record = lambda what: lambda *args, **kwargs: self.player.push(what, args)
        self.listed = [{"id": 701, "state": task_states.CLAIMABLE}, {"id": 5, "state": task_states.CLAIMABLE}]
        self.feature = stellar_gate.StellarResonance(self.player, stellar_gate.StellarServices(
            push_progress=record("progress"), push_resources=record("resources"), push_resource=record("resource"),
            push_task_list=lambda: self.listed, push_task=record("task")))
        self.feature.register(self.router)

    # A win pays the reward times the picked multiple and shows the newly claimable event tasks.
    def test_stage_won(self):
        self.feature.multiple = 3
        self.assertEqual(self.feature.award_list(600001), [{"id": 41, "count": 30}])
        self.assertEqual(self.feature.award_list(5), [])
        self.feature.stage_won(600001, 12.5, None)
        self.assertEqual(self.player.sent(),
                         ["progress", "gs2c_update_version_episode_data", "resources", "resource", "task"])
        self.assertEqual((STORE.res, STORE.coins, STORE.episodes), ({41: 30}, 30, {"600001": {"is_pass": True}}))
        self.feature.multiple = 0
        self.assertEqual(self.feature.award_list(600001), [{"id": 41, "count": 10}])
        self.player.events.clear()
        self.feature.stage_won(5)
        self.assertEqual(self.player.sent(), [])

    # Failures of the result screen or the task refresh are only logged.
    def test_stage_won_failures(self):
        broken = mock.Mock(side_effect=RuntimeError("gone"))
        self.feature._services = self.feature._services._replace(push_progress=broken, push_task_list=broken)
        self.feature.stage_won(600001)
        self.assertEqual(self.player.sent(), ["gs2c_update_version_episode_data", "resources", "resource"])

    # The screen shows each slot; the "new" dot is only answered.
    def test_screen(self):
        with mock.patch.object(stellar.data, "SLOTS", (600001, 5)):
            self.feature.push_data()
        slots = self.player.all("gs2c_version_episode_data")[0]["episode_data"]
        self.assertEqual([(slot["id"], slot["entry"], slot["is_pass"]) for slot in slots],
                         [(1, 1001, False), (2, 1001, False)])
        self.player.events.clear()
        self.router.dispatch(Request("c2gs_version_episode_red_status_update", 1, 1, {}))
        self.assertEqual(self.player.sent(), ["reply"])
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        for push in (self.feature.push_data, lambda: self.feature.push_stage(600001)):
            self.player.events.clear()
            push()
            self.assertIn("failed", self.player.events[-1][1])

    # Event tasks complete on a clear or a coin total, and pay once.
    def test_event_tasks(self):
        self.assertEqual(stellar.entries(""), [])
        self.assertEqual(self.feature.claim_tasks([701, 702]), ({}, []))
        STORE.episodes, STORE.coins = {"600001": {"is_pass": True}}, 26
        self.assertEqual([entry["progress"][0]["progress"] for entry in self.feature.task_entries()], [1, 26])
        self.assertEqual(self.feature.claim_tasks([701, 702, 9]), ({3: 40, 5000: 1}, [701, 702]))
        self.assertEqual(stellar.claim("", [701]), ({}, []))

    # Missing tables leave the event and the new player tasks empty, with a warning for each table.
    def test_unreadable(self):
        broken = support.stub("gamedata", DATA_DIR="data", read_json=mock.Mock(side_effect=OSError("missing")))
        loaded = {}    # feature -> its tables, imported without any
        with contextlib.redirect_stdout(io.StringIO()) as output:
            for feature in ("stellar_resonance", "new_player_tasks"):
                name = f"features.{feature}.data"
                support.forget(name)
                loaded[feature] = support.import_with(name, {"gamedata": broken})
                support.forget(name)
        self.assertEqual((loaded["stellar_resonance"].STAGES, loaded["stellar_resonance"].TASKS), ({}, {}))
        new_player = loaded["new_player_tasks"]
        self.assertEqual((new_player.TASKS, new_player.PHASE_REWARDS, new_player.TASK_REWARDS), ([], {}, {}))
        self.assertEqual(output.getvalue().count("WARNING"), 5)


# The task list and claims.
class TasksTest(unittest.TestCase):
    # A new account and a connection whose task systems are stand-ins.
    def setUp(self):
        STORE.reset()
        self.player, self.router, self.calls = Player(), Router(), []
        self.own = mock.Mock()
        record = lambda what: lambda *args: self.player.push(what, args)

        # A system that claims `owned` ids and pays `totals` for them.
        def system(name, owned, totals, last=False):
            # Claims the ids this system owns, paying its reward if any matched.
            def claim(ids):
                self.calls.append(name)
                claimed = [task for task in ids if task in owned]
                return (dict(totals) if claimed else {}), claimed

            return tasks_gate.RewardClaims(name, claim, shown_last=last)

        self.listed = [{"id": task, "state": task_states.CLAIMABLE} for task in (1, 10, 20, 30)]
        self.feature = tasks_gate.Tasks(self.player, tasks_gate.TaskServices(
            entry_lists=(lambda: self.listed[:2], lambda: self.listed[2:]),
            own_claims=(tasks_gate.OwnClaims(lambda task: task == 500, self.own),),
            reward_claims=(system("first", [10], {7000: 1}), system("late", [20], {3: 5}, last=True),
                           system("third", [30], {})),
            push_bag=record("bag"), push_resources=record("resources"), push_items=record("items"),
            push_resource=record("resource")))
        self.feature.register(self.router)

    # Sends one claim and returns what was sent.
    def submit(self, body, name="c2gs_task_submit_list"):
        self.player.events.clear()
        self.router.dispatch(Request(name, 1, 1, body))
        return self.player.sent()

    # Rewards are paid in order but the flagged system is shown last; then bag, items and tasks follow.
    def test_claims(self):
        sent = self.submit({"id_list": [1, 10, 20, 30]})    # task 1 belongs to no system here
        self.assertEqual(sent, ["gs2c_award_record", "gs2c_award_record", "bag", "resources", "items", "resource",
                                "gs2c_task_list"] + ["gs2c_task_info"] * 3 + ["reply"])
        self.assertEqual(self.calls, ["first", "late", "third"])
        windows = [window["award_list"][0]["id"] for window in self.player.all("gs2c_award_record")]
        self.assertEqual(windows, [7000, 3])
        self.assertEqual([info["task"]["id"] for info in self.player.all("gs2c_task_info")], [10, 30, 20])

    # Tasks no system claims, and requests without tasks, only get the answer.
    def test_nothing_paid(self):
        for body, name in (({}, "c2gs_task_submit"), (None, "c2gs_task_submit_list"), ({"id": 99}, "c2gs_task_submit"),
                           ({"id": 1}, "c2gs_task_submit")):
            self.assertEqual(self.submit(body, name), ["reply"], body)

    # A system with its own claims takes its ids and answers alone if nothing else was asked.
    def test_own_claims(self):
        self.assertEqual(self.submit({"id_list": [500]}), ["reply"])
        self.own.assert_called_once_with([500])
        self.assertEqual(self.calls, [])
        self.assertIn("gs2c_task_list", self.submit({"id_list": [500, 10]}))

    # A stage clear refreshes the chapter tasks it completes.
    def test_stage_refresh(self):
        self.feature.refresh_stage(7)
        self.assertEqual(self.player.sent(), ["gs2c_task_list", "gs2c_task_info"])
        self.assertEqual(self.player.all("gs2c_task_info")[0]["task"]["state"], task_states.CLAIMABLE)
        self.player.events.clear()
        self.feature.refresh_stage(99)
        self.feature.refresh_stage("x")
        self.assertEqual(self.player.sent(), [])

    # Screens that count the same tasks (Vulcan's Grace's weapon count) are refreshed after every list that is sent.
    def test_after_list(self):
        refreshed = mock.Mock()
        feature = tasks_gate.Tasks(self.player, self.feature._services._replace(after_list=(refreshed,)))
        feature.push_list()
        refreshed.assert_called_once_with()
        self.assertEqual(self.player.sent(), ["gs2c_task_list"])

    # The list and a task log their errors instead of raising.
    def test_errors(self):
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        self.assertEqual(self.feature.push_list(), [])
        self.feature.push_task({"id": 1})
        self.assertEqual(sum("failed" in text for kind, text in self.player.events), 2)

    # Chapter tasks pay once their stage is cleared.
    def test_chapter(self):
        self.assertEqual(chapter.claim("a", [100, 101, 5]), ({2: 50}, [100]))
        self.assertEqual(chapter.claim("", [100]), ({}, []))
        self.assertEqual([entry["state"] for entry in chapter.entries("a")],
                         [task_states.CLAIMED, task_states.IN_PROGRESS])
        self.assertEqual(len(chapter.entries("")), 2)
        self.assertEqual(chapter.tasks_for_stage(8), {101})


if __name__ == "__main__":
    unittest.main()
