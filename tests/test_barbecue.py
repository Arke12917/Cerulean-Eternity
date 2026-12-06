# Tests of the Summer Feast Stall (features/barbecue_stall), with made-up stall tables.

import unittest
from unittest import mock

import support
from core import task_states
from core.router import Request, Router

# Stage 2 needs stage 1; station 101 goes from level 1 to 2 for currency 41, station 102 for a bag item.
FILES = {
    "barbecue_stall_episodes.json": {"episodes": [{"id": 1, "front_episode_id": 0}, {"id": 2, "front_episode_id": 1}]},
    "barbecue_stall_upgrades.json": {"upgrades": [
        {"id": 1, "sys_id": 101, "limitation_lv": 1, "after_grade": 2, "cost_item": 41, "cost_count": 100},
        {"id": 2, "sys_id": 102, "limitation_lv": 1, "after_grade": 2, "cost_item": 1500, "cost_count": 1}]},
    "barbecue_stall_tasks.json": {"group_id": 333, "tasks": [
        {"id": 30, "kind": "clear_episode", "episode_id": 1, "items": [[3, 40]]},
        {"id": 31, "kind": "score", "threshold": 500, "items": [[3, 10], [1500, 1]]}]},
}
GAMEDATA = support.stub("gamedata", DATA_DIR="data", read_json=lambda path: FILES[path.replace("\\", "/").split("/")[-1]])    # the files
STORE = support.ProfileStore()    # stands in for the saved accounts; each test adds the functions it needs
rules = support.import_with("features.barbecue_stall.rules", {"gamedata": GAMEDATA, "state_store": STORE})    # the real rules
stall_gate = support.import_with("features.barbecue_stall.gate", {"state_store": STORE})    # tested with the rules


# A saved stall with stage 1 scored 600 in total.
def scored():
    return {"episodes": {"1": 300}, "sys_lv": {}, "finished_sys_task_ids": [], "lifetime_score": 600}


# The stall rules.
class RulesTest(unittest.TestCase):
    # The second stage opens once the first has a score; stations start at level 1.
    def test_stages_and_stations(self):
        self.assertEqual([entry["is_challenge"] for entry in rules.stage_list(scored())], [True, True])
        self.assertEqual([entry["is_challenge"] for entry in rules.stage_list({"episodes": {}, "sys_lv": {}})], [True, False])
        self.assertEqual(rules.station_list(scored()), [{"id": 101, "lv": 1}, {"id": 102, "lv": 1}])

    # An upgrade is refused once bought or at another level.
    def test_upgrade_refusals(self):
        self.assertIsNone(rules.upgrade_refusal(scored(), 1, rules.UPGRADES[1]))
        self.assertIsNotNone(rules.upgrade_refusal(dict(scored(), finished_sys_task_ids=[1]), 1, rules.UPGRADES[1]))
        self.assertIsNotNone(rules.upgrade_refusal(dict(scored(), sys_lv={"101": 2}), 1, rules.UPGRADES[1]))

    # Both kinds of task, with uncapped score progress.
    def test_task_list(self):
        entries = {entry["id"]: entry for entry in rules.task_entries(scored(), {30})}
        self.assertEqual(entries[30]["state"], task_states.CLAIMED)
        self.assertEqual((entries[31]["state"], entries[31]["progress"][0]["progress"]), (task_states.CLAIMABLE, 600))

    # A task listed twice in one request is paid once, and later requests pay nothing (it used to pay twice).
    def test_claiming(self):
        claimed_store, added = set(), []
        STORE.get_barbecue_tasks_claimed = lambda account: set(claimed_store)
        STORE.get_barbecue_state = lambda account: scored()
        STORE.mark_barbecue_task_claimed = lambda account, task: claimed_store.add(task)
        totals, claimed = rules.claim_tasks("a", [30, 30, 999], lambda item, count: added.append((item, count)))
        self.assertEqual((totals, claimed), ({3: 40}, [30]))
        self.assertEqual(rules.claim_tasks("a", [30], added.append), ({}, []))

    # A missing data file leaves the stall empty instead of stopping the server.
    def test_missing_file(self):
        with mock.patch.object(rules.gamedata, "read_json", side_effect=OSError("gone")):
            self.assertEqual(rules._load("x.json", "nothing", lambda data: data, {}), {})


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


# The messages, with stand-in storage and services.
class StallTest(unittest.TestCase):
    # A saved stall with 150 of currency 41 and one of the bag item.
    def setUp(self):
        self.res, self.bag, self.state = {41: 150}, {1500: {"count": 1}}, scored()
        STORE.get_barbecue_state = lambda account: self.state
        STORE.get_barbecue_tasks_claimed = lambda account: set()
        STORE.set_barbecue_episode_score = lambda account, stage, score: (score, True)
        STORE.add_barbecue_lifetime_score = lambda account, score: score
        STORE.get_res_amounts = lambda account: self.res
        STORE.add_res_amount = lambda account, item, count: self.res.__setitem__(item, self.res.get(item, 0) + count)
        STORE.get_bag_items = lambda account: self.bag
        STORE.consume_bag_item = lambda account, item, count: self.bag.pop(item)
        STORE.set_barbecue_sys_lv = lambda account, station, level: self.state["sys_lv"].__setitem__(str(station), level)
        STORE.mark_barbecue_sys_task_finished = lambda account, upgrade: self.state["finished_sys_task_ids"].append(upgrade)
        self.player, self.router, self.calls = Player(), Router(), []
        record = lambda name: lambda *args: self.calls.append(name)    # a service that only records that it was used
        services = stall_gate.StallServices(lambda: [{"id": 31, "state": task_states.CLAIMABLE}],
                                            record("task_info"), record("bag"), record("resources"), record("resource"), record("counts"))
        self.stall = stall_gate.BarbecueStall(self.player, services)
        self.stall.register(self.router)

    # Sends one request and returns its answer.
    def ask(self, name, **body):
        self.assertTrue(self.router.dispatch(Request(name, 1, 1, body)))
        return next(detail for kind, detail in reversed(self.player.events) if kind == "reply")

    # A known stage saves the score, sends the stage after the answer and refreshes tasks; unknown stages are refused.
    def test_scores(self):
        self.assertEqual(self.ask("c2gs_barbecue_stall_game_set_score", episode_id=2, score=5), {"errcode": 0})
        self.assertEqual(self.player.sent(), ["reply", "gs2c_activity_update_barbecue_episode_data"])
        self.assertEqual(self.calls, ["task_info"])
        self.assertEqual(self.ask("c2gs_barbecue_stall_game_set_score", episode_id=9), {"errcode": stall_gate.REFUSED})

    # Upgrades take currency or bag items; too little or unknown is refused.
    def test_upgrades(self):
        self.assertEqual(self.ask("c2gs_barbecue_stall_update_sys_grade", sys_task_id=1), {"errcode": 0})
        self.assertEqual((self.res[41], self.calls), (50, ["resources", "resource", "counts"]))
        self.calls.clear()
        self.assertEqual(self.ask("c2gs_barbecue_stall_update_sys_grade", sys_task_id=2), {"errcode": 0})
        self.assertEqual(self.calls, ["bag", "counts"])
        for upgrade in (1, 9):
            self.assertEqual(self.ask("c2gs_barbecue_stall_update_sys_grade", sys_task_id=upgrade), {"errcode": stall_gate.REFUSED})
        self.state = scored()
        self.assertEqual(self.ask("c2gs_barbecue_stall_update_sys_grade", sys_task_id=1), {"errcode": stall_gate.REFUSED})

    # Without an account there are no tasks and nothing to claim; failing screens are only logged.
    def test_login_and_failures(self):
        self.stall.push_stall()
        self.assertEqual(self.player.sent(), ["gs2c_activity_barbecue_episode_data"])
        self.assertEqual(len(self.stall.task_entries()), 2)
        self.player.account_id = ""
        self.assertEqual((self.stall.task_entries(), self.stall.claim_tasks([30])), ([], ({}, [])))
        self.player.push = mock.Mock(side_effect=RuntimeError("broken"))
        self.stall.push_stall()
        self.stall._push_stage(1)
        self.stall._push_station(101, 2, 1)


if __name__ == "__main__":
    unittest.main()
