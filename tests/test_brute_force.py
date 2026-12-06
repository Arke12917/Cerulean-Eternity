# Tests of Brute Force (features/brute_force), with made-up tables.

import unittest
from unittest import mock

import support
from core import task_states
from core.router import Request, Router

# The made-up tables: two tiers, one without floors here; handicap 2 is a battle buff.
TABLES = {
    "infinite_tower_tiers": [(1001, "Defined", 0, 200201, 200201), (1002, "Complex", 0, 5, 5)],
    "endless_progress_task_ids": [301101, 301102],
    "endless_task_info": {301101: (200201, 100), 301102: (200201, 900)},
    "endless_task_rewards": {301101: [(3, 30), (2, 3000)], 301102: [(1003, 5)]},
    "infinite_entry_ids": [1, 2, 3],
    "infinite_entry_cfg": {1: (40000001, 0.4, 1), 2: (40339101, 0.55, 1)},
}


# Stands in for state_store: scores, claims, the unfinished run and the potential limits.
class Store(support.ProfileStore):
    # A new account.
    def reset(self):
        self.scores, self.claimed, self.run, self.pot, self.marked = {}, [], None, None, []

    # Saved scores.
    def get_infinite_scores(self, account):
        return dict(self.scores)

    # Claimed score tasks.
    def get_infinite_tasks_claimed(self, account):
        return list(self.claimed)

    # Claims one.
    def mark_infinite_task_claimed(self, account, task):
        self.claimed.append(task)

    # Saves a tier's score.
    def mark_infinite_score(self, account, tier, score, **details):
        self.scores[str(tier)] = {"score": score}
        self.marked.append(details)

    # The unfinished run.
    def get_infinite_active_run(self, account):
        return self.run

    # Saves it.
    def set_infinite_active_run(self, account, tier, **values):
        self.run = {"tier_id": tier, **values}

    # Forgets it.
    def clear_infinite_active_run(self, account):
        self.run = None

    # The run's potential limits.
    def get_infinite_pot(self, account):
        return self.pot

    # Saves them.
    def set_infinite_pot(self, account, limits):
        self.pot = limits


STORE = Store()    # the saved account
STORE.reset()
STUBS = {    # what the real modules are replaced with
    "gamedata": support.stub("gamedata", table=TABLES.__getitem__), "state_store": STORE,
    "features.roster.potential_toggle": support.stub("potential_toggle", limits=lambda account: {7: 1},
                                     run_limits=lambda account: STORE.pot,
                                     active_count=lambda account, character, limits=None: 2)}
MODULES = ["features.brute_force." + name for name in ("data", "rules", "gate")]    # rebuilt around the stand-ins
support.forget(*MODULES)
brute_gate = support.import_with("features.brute_force.gate", STUBS)    # imports the rules and tables
rules, data = brute_gate.rules, brute_gate.data    # the ones the gate uses
support.forget(*MODULES)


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

    # The first recorded detail of one kind.
    def first(self, kind):
        return next(detail for found, detail in self.events if found == kind)


# The rules.
class RulesTest(unittest.TestCase):
    # A new account.
    def setUp(self):
        STORE.reset()

    # Handicaps add to the coefficient and give skills or battle buffs.
    def test_handicaps(self):
        self.assertEqual((rules.coefficient([]), rules.coefficient([1, 2, 9])), (1.0, 1.95))
        self.assertEqual(rules.buffs_for([1, 2, 9]), ([40000001], [40339101]))

    # Scores grow with kills and shrink after the par time.
    def test_scores(self):
        self.assertEqual(rules.floor_score(None, None, None), 0)
        self.assertEqual(rules.floor_score(10, 30, 1), int(round(0.605 * 10 ** 2.24)))
        self.assertEqual(rules.floor_score(10, 51, 2), int(round(0.605 * 10 ** 2.24 * 0.7 * 2)))
        self.assertEqual(rules.floor_score(-3, -1, 2), 0)

    # The tier list and tasks show best scores; reached tasks are marked once.
    def test_records(self):
        STORE.scores = {"1001": {"score": 500}}
        self.assertEqual([(t["id"], t["score"]) for t in rules.tier_list(STORE.scores)], [(1001, 500), (1002, 0)])
        states = [(e["state"], e["progress"][0]["progress"]) for e in rules.task_entries("a")]
        self.assertEqual(states, [(task_states.CLAIMABLE, 500), (task_states.IN_PROGRESS, 500)])
        given = []
        add = lambda item, count: given.append((item, count))
        # A reached task pays its items once, also when listed twice; one not reached or unknown pays nothing.
        # (They were marked claimed and paid nothing, although the game lists the items.)
        self.assertEqual(rules.claim_score_tasks("a", [301101, 301101, 301102, 5], add), ({3: 30, 2: 3000}, [301101]))
        self.assertEqual(given, [(3, 30), (2, 3000)])
        self.assertEqual(rules.claim_score_tasks("a", [301101], add), ({}, []))
        self.assertEqual(rules.claim_score_tasks("", [301101], add), ({}, []))
        self.assertEqual(rules.claim_score_tasks("a", [5], add), ({}, []))
        self.assertEqual(len(given), 2)
        self.assertEqual(rules.task_entries("")[0]["state"], task_states.IN_PROGRESS)

    # The tower has one room per floor and keeps the floor within them.
    def test_tower(self):
        body = rules.tower(200201, 200201, 9, 3)
        self.assertEqual((body["cur_floor_idx"], len(body["floor_list"]), body["cur_tp_dir"]), (4, 4, 3))
        self.assertEqual(body["floor_list"][1]["room_tbl"][0]["room_id"], 200202)


# The connection side.
class GateTest(unittest.TestCase):
    # A new account playing tier 1.
    def setUp(self):
        STORE.reset()
        self.player, self.router, self.stage = Player(), Router(), [200201]
        record = lambda what: lambda *args, **kwargs: self.player.push(what, args)
        self.progress = record("progress")
        self.brute = brute_gate.BruteForce(self.player, brute_gate.BruteForceServices(
            current_stage=lambda: self.stage[0], team=lambda: [{"buddy_id": 5}], team_leader=lambda: 2,
            tower_uuid=lambda: 0, push_progress=lambda *args, **kwargs: self.progress(*args, **kwargs),
            push_task_list=record("tasks"), resume_stage=record("resume")))
        self.brute.register(self.router)

    # Picking handicaps keeps them for the tier and sets the coefficient.
    def test_picking(self):
        body = {"infinite_id": 1001, "option_id": 4, "entry_list": [{"entry_id": 2}, {"entry_id": 0}]}
        self.router.dispatch(Request("c2gs_infinite_selected_entry_save", 1, 1, body))
        self.assertEqual(self.brute.selected[1001], {"option_id": 4, "entries": body["entry_list"], "entry_ids": [2],
                                                     "buff_ids": [], "battle_buff_ids": [40339101]})
        self.assertEqual(self.brute.coeff, 1.55)
        self.router.dispatch(Request("c2gs_infinite_selected_entry_save", 1, 1, None))
        self.assertEqual((self.brute.coeff, self.player.sent()), (1.0, ["reply", "reply"]))

    # A start drops any unfinished run and fixes the potential limits.
    def test_start(self):
        STORE.run, self.brute.floor, self.brute.score = {"tier_id": 1}, 3, 9
        self.brute.start()
        self.assertEqual((STORE.run, STORE.pot, self.brute.floor, self.brute.score), (None, {7: 1}, 1, 0))
        self.player.account_id = ""
        STORE.pot = None
        self.brute.start()
        self.assertIsNone(STORE.pot)

    # The fight server reports each floor by name; the run is saved to resume until it ends.
    def test_floors(self):
        self.brute.coeff, self.brute.selected = 2.0, {1001: {"entry_ids": [2]}}
        self.brute.floor_progress(floor_idx=1, fight_time=12.9, floor_kills=10, floor_seconds=20.0)
        self.assertEqual(self.player.sent(), ["progress", "gs2c_infinite_tower_list", "tasks"])
        score = rules.floor_score(10, 20.0, 2.0)
        self.assertEqual((STORE.run["floor_idx"], STORE.run["cum_score"], STORE.run["entry_ids"]), (2, score, [2]))
        self.assertEqual(STORE.marked[0]["buddys"], [{"buddy_id": 5, "pot": 2}])
        self.brute.floor_progress(floor_idx=4, fight_time=30, run_end=True)
        self.assertEqual((STORE.run, self.brute.floor, self.brute.shown_floor()), (None, 4, 4))
        summary = self.brute.progress_summary()
        self.assertEqual((summary["score"], summary["fight_time"], summary["main_pos"], summary["floor_idx"]),
                         (score, 30, 2, 4))

    # Floors outside the mode are ignored; failed saves are only logged.
    def test_floor_edges(self):
        self.stage[0] = 7
        self.brute.floor_progress(1, 1)
        self.assertEqual(self.player.sent(), [])
        self.stage[0] = 200201
        with mock.patch.object(STORE, "mark_infinite_score", side_effect=RuntimeError("gone")):
            self.brute.floor_progress(1, 1)
        self.assertIn("failed", self.player.events[-1][1])
        self.player.account_id = ""
        self.player.events.clear()
        self.brute.floor_progress(1, 1)
        self.assertEqual(self.player.sent(), ["progress"])

    # Leaving mid-run resends the tower.
    def test_keep_on_quit(self):
        self.brute.keep_on_quit()
        self.assertEqual(self.player.sent(), ["progress"])
        self.progress = mock.Mock(side_effect=RuntimeError("gone"))
        self.brute.keep_on_quit()
        self.assertIn("failed", self.player.events[-2][1])
        self.stage[0] = 7
        self.player.events.clear()
        self.brute.keep_on_quit()
        self.assertEqual(self.player.events, [])

    # A saved run is brought back with its handicaps; runs on missing tiers are dropped.
    def test_restore(self):
        self.brute.restore_run()
        STORE.run = {"tier_id": 1001, "floor_idx": 3, "cum_score": 40, "cum_time": 5, "coeff": 1.5, "entry_ids": [1]}
        self.brute.restore_run()
        self.assertEqual(self.player.sent(), ["resume", "progress"])
        self.assertEqual((self.brute.floor, self.brute.cleared_floors, self.brute.score, self.brute.coeff, STORE.pot),
                         (3, 2, 40, 1.5, {7: 1}))
        self.assertEqual(self.brute.selected[1001]["buff_ids"], [40000001])
        for tier in (1002, 9):
            STORE.run = {"tier_id": tier}
            self.brute.restore_run()
            self.assertIsNone(STORE.run)
        STORE.run = {"tier_id": 1001, "floor_idx": 1, "cum_score": 0, "cum_time": 0, "coeff": 1.0}
        self.progress = mock.Mock(side_effect=RuntimeError("gone"))
        self.brute.restore_run()
        self.assertIn("failed", self.player.events[-1][1])
        self.player.account_id = ""
        self.player.events.clear()
        self.brute.restore_run()
        self.assertEqual(self.player.events, [])

    # The tier list, tasks and tower.
    def test_screens(self):
        self.brute.push_list()
        self.assertEqual(self.player.first("gs2c_infinite_tower_list")["entry_list"], [1, 2, 3])
        self.assertEqual(len(self.brute.task_entries()), 2)
        self.assertEqual(self.brute.claim_score_tasks([301101]), ({}, []))
        self.assertEqual(self.brute.tower_info(200201)["tower_uuid"], 1)
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        self.brute.push_list()
        self.assertIn("failed", self.player.events[-1][1])


if __name__ == "__main__":
    unittest.main()
