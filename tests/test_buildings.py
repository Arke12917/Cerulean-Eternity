# Tests of the hub buildings (features/buildings), with small made-up tables and a stand-in store.

import contextlib
import copy
import io
import os
import unittest
from unittest import mock

import support
from core import task_states
from core.router import Request, Router

HOUR, DAY = 3600, 86400    # seconds, to move the stand-in clock
SAND, CLARITY = 31, 34     # the building currency and Clarity


# A commission of one quality giving one item, with optional team limits.
def commission(commission_id, quality, limits=()):
    return {"id": commission_id, "quality": quality, "team_limit_id": list(limits), "award_items": [SAND, commission_id]}


# The made-up data files, by name.
TABLES = {
    "building_levels.json": {
        "1": {"levels": {"2": {"condition": [100], "cost_item": SAND, "cost_count": 10},
                         "3": {"condition": [101], "cost_item": None, "cost_count": None}}},
        "2": {"levels": {"4": {"condition": [], "cost_item": 5000, "cost_count": 2, "requires_building_type": 1,
                               "requires_building_level": 3}}},
        "_conditions": {"100": {"type": 1008, "value": 5}, "101": {"type": 1132, "param": 1, "value": 2},
                        "102": {"type": 999}}},
    "building_factory.json": {
        "slots": [{"id": 1}, {"id": 2}],
        "materials": {"7": {"building_level": 1, "capacity": 50, "speed_unit": 1.0, "time_unit": 10},
                      "8": {"building_level": 3, "capacity": 5, "speed_unit": 0.0, "time_unit": 0}}},
    "building_adventure.json": {
        "types": [{"type": 1, "levels": [1, 2, 3], "task_count_by_level": [[2, 1], [2, 1], [2, 2]]},
                  {"type": 2, "levels": [1], "task_count_by_level": [[0, 2]]},
                  {"type": 3, "levels": [1], "task_count_by_level": [[0, 0, 1]]},
                  {"type": 4, "levels": [1], "task_count_by_level": [[0, 0, 0, 1]]}],
        "tasks": [commission(i, 1) for i in (1, 2, 3, 4, 5, 6)] + [commission(i, 2) for i in (11, 12, 13)]
        + [commission(33, 3), commission(40, 4, [1])],
        "quality_tiers": [{"quality": 1, "time_hours": 1, "ratio": [10000, 0]}, {"quality": 2, "time_hours": 1}],
        "clues": {"500": {"award_items": [2, 5], "add_weight_buddy": [9], "valid_time": 100}},
        "buddy_limits": {"1": {"type": 1, "arg": [9]}, "2": {"type": 2, "arg": [1]}}},
    "building_tasks.json": {"group_id": 1, "tasks": [
        {"id": 900, "kind": "adventure_complete", "dispatch_type": 1, "threshold": 1, "items": [[SAND, 5]]},
        {"id": 901, "kind": "building_level", "building_type": 1, "threshold": 2, "items": [[5000, 1]]},
        {"id": 902, "kind": "own_item", "item_id": SAND, "threshold": 1, "items": []},
        {"id": 903, "kind": "unknown", "threshold": 1}]},
    "episode_box_awards.json": {"70": [{"id": 3, "count": 4}]},
    "episode_box_groups.json": {"_comment": "chest -> group", "70": 7, "71": 8},
    "episode_box_node_groups.json": {"nodes": {"4": 7}},
}
NOW = [1_000 * DAY + 12 * HOUR]    # the stand-in clock: noon, after the day's reset


# Stands in for state_store: one account's building data, items and progress.
class Store(support.ProfileStore):
    # A new account with every building at level 1 and nothing else.
    def reset(self):
        self.data = {"levels": {1: 1, 2: 1, 3: 1, 4: 1}, "adventure": {}, "factory": {}, "clues": [], "res": {}, "bag": {},
                     "recover": None, "claimed": set(), "nodes": [], "boxes": []}    # everything saved for it

    # Building levels.
    def get_building_levels(self, account):
        return dict(self.data["levels"])

    # Saves a building level.
    def set_building_level(self, account, kind, level):
        self.data["levels"][kind] = level

    # Currency amounts.
    def get_res_amounts(self, account):
        return dict(self.data["res"])

    # Changes a currency amount.
    def add_res_amount(self, account, item, count):
        self.data["res"][item] = self.data["res"].get(item, 0) + count

    # Bag entries.
    def get_bag_items(self, account):
        return {item: {"count": count} for item, count in self.data["bag"].items()}

    # Adds to the bag.
    def add_bag_item(self, account, item, count):
        self.data["bag"][item] = self.data["bag"].get(item, 0) + count

    # Takes from the bag.
    def consume_bag_item(self, account, item, count):
        self.data["bag"][item] -= count

    # The saved lists of one commission type, copied as the real store does, with the running total of finished ones.
    def get_adventure_state(self, account, kind):
        empty = {"current": [], "history": [], "next_refresh_time": 0}
        state = copy.deepcopy(self.data["adventure"].get(kind, empty))
        state["finished_total"] = max(state.get("finished_total", 0), len(state["history"]))
        return state

    # The live saved lists of a type, created empty.
    def _lists(self, kind):
        return self.data["adventure"].setdefault(kind, {"current": [], "history": [], "next_refresh_time": 0})

    # Saves the current list and the refresh time.
    def set_adventure_slate(self, account, kind, current, refresh):
        self._lists(kind).update(current=copy.deepcopy(current), next_refresh_time=int(refresh))

    # Saves the history.
    def set_adventure_history(self, account, kind, history):
        self._lists(kind)["history"] = copy.deepcopy(history)

    # Stamps the newest history entry in a slot.
    def set_history_claimed_at(self, account, kind, index, when):
        next(t for t in reversed(self._lists(kind)["history"]) if t["index"] == index)["claimed_at"] = when

    # Changes one current commission.
    def update_adventure_task(self, account, kind, index, **fields):
        next(t for t in self._lists(kind)["current"] if t["index"] == index).update(fields)

    # Moves a commission to the history as complete.
    def complete_adventure_task(self, account, kind, index):
        lists = self._lists(kind)
        task = next(t for t in lists["current"] if t["index"] == index)
        lists["current"].remove(task)
        task["state"] = 2
        lists["finished_total"] = max(lists.get("finished_total", 0), len(lists["history"])) + 1
        lists["history"].append(task)
        return copy.deepcopy(task)

    # The clues.
    def get_building_clues(self, account):
        return copy.deepcopy(self.data["clues"])

    # Adds a clue and returns its uuid.
    def add_building_clue(self, account, clue, expires):
        uuid = len(self.data["clues"]) + 100
        self.data["clues"].append({"id": clue, "uuid": uuid, "expire_time": expires})
        return uuid

    # Removes clues.
    def remove_building_clues(self, account, uuids):
        self.data["clues"] = [c for c in self.data["clues"] if c["uuid"] not in uuids]

    # Trade Station slots.
    def get_factory_slots(self, account):
        return copy.deepcopy(self.data["factory"])

    # Sets a slot's material.
    def set_factory_slot(self, account, slot, material, start):
        self.data["factory"][slot] = {"material_id": material, "start_time": start}

    # Speeds a slot up.
    def add_factory_fast_seconds(self, account, slot, seconds):
        self.data["factory"][slot]["start_time"] -= seconds

    # When Clarity was last counted.
    def get_item_recover_last_time(self, account, item):
        return self.data["recover"]

    # Saves it.
    def set_item_recover_last_time(self, account, item, when):
        self.data["recover"] = when

    # Claimed building tasks.
    def get_building_tasks_claimed(self, account):
        return set(self.data["claimed"])

    # Records a claimed task.
    def mark_building_task_claimed(self, account, task):
        self.data["claimed"].add(task)

    # Finished story stages.
    def get_finished_node_ids(self, account):
        return list(self.data["nodes"])

    # Opened chapter chests.
    def get_opened_box_ids(self, account):
        return list(self.data["boxes"])

    # Opens a chest.
    def mark_box_opened(self, account, chest):
        self.data["boxes"].append(chest)


STORE = Store()    # the saved account
STORE.reset()
# The Experience chain: bird 33 opens a task once; no next bird until a story stage is finished.
EXPERIENCE = support.stub("experience", BIRDS={33: {"group": 5}}, load=lambda account: {},
                          next_bird_task=lambda saved, nodes: 33 if nodes else None,
                          unlock_group=lambda saved, group: 3001, save=lambda account, saved: None)
ACHIEVEMENTS = support.stub("features.achievements.rules", bump=mock.Mock())    # counts production
# What the real modules are replaced with.
STUBS = {"gamedata": support.stub("gamedata", DATA_DIR="data", read_json=lambda path: TABLES[os.path.basename(path)]),
         "state_store": STORE, "clock": support.stub("clock", time=lambda: NOW[0]), "features.experience_tasks.experience": EXPERIENCE,
         "features.achievements.rules": ACHIEVEMENTS}
MODULES = ["features.buildings." + name for name in ("data", "commissions", "rules", "gate")]    # rebuilt
support.forget("features.achievements.rules", *MODULES)
gate_module = support.import_with("features.buildings.gate", STUBS)    # imports the data, commissions and rules
commissions, rules, data = gate_module.commissions, gate_module.rules, gate_module.data    # the modules the gate uses
support.forget(*MODULES)    # other tests must not find these stand-in versions


# A new account at the same noon.
def new_account():
    STORE.reset()
    NOW[0] = 1_000 * DAY + 12 * HOUR


# A claim's events, recorded as a list.
def events(record):
    return commissions.ClaimEvents(chest_opened=lambda chest: record.append(("chest", chest)),
                                   clue_found=lambda *clue: record.append(("clue",) + clue),
                                   task_unlocked=lambda *task: record.append(("task",) + task))


# Upgrades, Trade Station, Clarity and building tasks.
class RulesTest(unittest.TestCase):
    # A new account.
    def setUp(self):
        new_account()

    # Each upgrade requirement can refuse; paying works for currencies and bag items.
    def test_upgrades(self):
        seer = lambda: 4
        self.assertTrue(rules.condition_met(0, seer, dict))
        self.assertFalse(rules.condition_met(102, seer, dict))
        self.assertFalse(rules.condition_met(555, seer, dict))
        self.assertIn("condition 100", rules.upgrade_refusal("a", rules.upgrade_row(1, 2), seer))
        self.assertIn("need 10", rules.upgrade_refusal("a", rules.upgrade_row(1, 2), lambda: 5))
        STORE.data["res"][SAND] = 10
        self.assertIsNone(rules.upgrade_refusal("a", rules.upgrade_row(1, 2), lambda: 5))
        rules.upgrade("a", 1, 2, rules.upgrade_row(1, 2))
        self.assertEqual((STORE.data["res"][SAND], STORE.data["levels"][1]), (0, 2))
        self.assertEqual(rules.met_conditions("a", lambda: 5), {100, 101})
        self.assertIn("needs building 1", rules.upgrade_refusal("a", rules.upgrade_row(2, 4), seer))
        STORE.data["levels"][1] = 3
        self.assertIn("need 2x item 5000", rules.upgrade_refusal("a", rules.upgrade_row(2, 4), seer))
        STORE.data["bag"][5000] = 2
        rules.upgrade("a", 2, 4, rules.upgrade_row(2, 4))
        self.assertEqual(STORE.data["bag"][5000], 0)
        self.assertIsNone(rules.upgrade_row(9, 1))
        self.assertEqual(rules.levels_of(""), {})

    # Production counts whole rounds up to the capacity.
    def test_trade_station(self):
        self.assertEqual(rules.production_refusal(9, 7, 1), (True, None))
        self.assertTrue(rules.production_refusal(1, 8, 1)[1])
        self.assertEqual(rules.production_refusal(1, 7, 1), (False, None))
        material = data.FACTORY_MATERIALS[7]
        self.assertEqual([rules.produced(material, seconds) for seconds in (0, 19 * 60, 99 * 60)], [0, 10, 50])
        self.assertEqual(rules.produced(data.FACTORY_MATERIALS[8], 99), 0)
        self.assertEqual(rules.speedup_seconds(material, 2), 2 * HOUR)
        self.assertEqual([row["id"] for row in rules.factory_entries("")], [1, 2])

    # Clarity recovers one per 18 minutes up to the capacity, keeping the rest of a unit.
    def test_clarity(self):
        self.assertEqual(rules.recover_clarity("a", NOW[0])[0], 0)
        later = NOW[0] + 3 * data.CLARITY_SECONDS + 5
        units, counted, capacity, _amount = rules.recover_clarity("a", later)
        self.assertEqual((units, counted, capacity), (3, NOW[0] + 3 * data.CLARITY_SECONDS, 100))
        STORE.data["res"][CLARITY] = 100
        self.assertEqual(rules.recover_clarity("a", later + DAY)[0], 0)

    # Building tasks are claimed when done, once; an id listed twice pays twice, as the old server did.
    def test_tasks(self):
        self.assertEqual(rules.task_entries(""), [])
        STORE.data["levels"][1] = 2
        states = {row["id"]: row["state"] for row in rules.task_entries("a")}
        self.assertEqual(states, {900: task_states.IN_PROGRESS, 901: task_states.CLAIMABLE, 902: task_states.IN_PROGRESS,
                                  903: task_states.IN_PROGRESS})
        self.assertEqual(rules.claim_tasks("a", [901, 901, 900, 999]), ({5000: 1}, [901]))
        self.assertEqual(rules.task_entries("a")[1]["state"], task_states.CLAIMED)
        self.assertEqual(rules.claim_tasks("", [901]), ({}, []))
        STORE.data["res"][SAND] = 1
        STORE.data["adventure"][1] = {"current": [], "history": [{"id": 1}], "next_refresh_time": 0}
        self.assertEqual(rules.claim_tasks("a", [902, 900])[1], [902, 900])


# Commissions.
class CommissionsTest(unittest.TestCase):
    # A new account.
    def setUp(self):
        new_account()
        self.log = []

    # The current commissions of a type.
    def current(self, kind):
        return commissions.lists("a", kind)["current"]

    # Sends characters on a commission, expecting success.
    def send(self, kind, index, characters=(9,), clues=(), target=0):
        self.assertIsNone(commissions.accept("a", kind, index, list(characters), list(clues), target, lambda uuids: None))

    # New sets follow the level's counts; unbuilt stations and unreached birds offer nothing.
    def test_new_sets(self):
        self.assertEqual([(t["index"], t["quality"]) for t in self.current(1)], [(1, 1), (2, 1), (3, 2)])
        self.assertEqual(len(self.current(2)), 2)
        self.assertEqual(self.current(3), [])
        self.assertEqual(commissions.new_set("a", 9, 1), [])
        self.assertEqual(commissions.new_set("a", 1, 0), [])
        self.assertEqual(commissions.lists("", 1)["current"], [])
        STORE.data["nodes"] = [4]
        NOW[0] += DAY
        self.assertEqual([t["id"] for t in self.current(3)], [33])
        with mock.patch.dict(data.COMMISSIONS_BY_QUALITY, {1: []}):
            self.assertEqual([t["quality"] for t in commissions.new_set("a", 1, 1)], [2])

    # Refusals, clue use and team limits.
    def test_accepting(self):
        STORE.data["clues"] = [{"id": 500, "uuid": 1, "expire_time": 0}]
        self.current(1)
        used = []
        self.assertIn("no offered", commissions.accept("a", 1, 99, [], [], 0, used.append))
        self.assertIsNone(commissions.accept("a", 1, 1, [9], [1, 7], 500, used.append))
        self.assertEqual((used, STORE.data["clues"]), ([[1, 7]], []))
        task = commissions.find("a", 1, 1)
        self.assertEqual((task["clue_types"], task["target_clue_id"], task["state"]), ([500], 500, commissions.UNDER_WAY))
        self.assertIn("already", commissions.accept("a", 1, 1, [], [], 0, used.append))
        STORE.data["adventure"][4] = {"current": [dict(commissions._offer(1, 40, 4))], "history": [],
                                      "next_refresh_time": NOW[0] + HOUR}
        self.assertIn("requires buddy 9", commissions.accept("a", 4, 1, [5], [], 0, used.append))
        STORE.data["adventure"][1]["current"][1]["id"] = 999
        self.assertIn("unknown task", commissions.accept("a", 1, 2, [], [], 0, used.append))

    # Early claims are refused; a claim gives the reward and the clues' rewards, and may drop the target clue.
    def test_claiming(self):
        self.current(1)
        STORE.data["clues"] = [{"id": 500, "uuid": 1, "expire_time": 0}]
        self.send(1, 1, clues=[1], target=500)
        record = []
        self.assertIn("not in progress", commissions.claim("a", 1, 2, events(record), self.log.append)[0])
        self.assertIn("no task", commissions.claim("a", 1, 9, events(record), self.log.append)[0])
        self.assertIn("not finished", commissions.claim("a", 1, 1, events(record), self.log.append)[0])
        NOW[0] += HOUR
        reason, items, claimed = commissions.claim("a", 1, 1, events(record), self.log.append)
        self.assertIsNone(reason)
        self.assertEqual(sorted(items), [(2, 5), (SAND, claimed["id"])])
        self.assertEqual(record, [("clue", 500, 100, NOW[0] + 100)])
        self.assertEqual(commissions.finished_count("a", 1), 1)
        self.assertEqual(commissions.finished_count("", 1), 0)

    # Chest commissions open the next reachable chest, then give their own item when none is left.
    def test_chests(self):
        STORE.data["nodes"] = [4]
        record = []
        for expected in ([(3, 4)], [(SAND, 40)]):
            self.current(4)
            self.send(4, 1)
            NOW[0] += 6 * HOUR
            self.assertEqual(commissions.claim("a", 4, 1, events(record), self.log.append)[1], expected)
            NOW[0] += DAY
        self.assertEqual(record, [("chest", 70)])
        self.assertEqual(commissions.reachable_chests(""), [])

    # A bird commission opens the next Experience task.
    def test_birds(self):
        STORE.data["nodes"] = [4]
        self.current(3)
        self.send(3, 1)
        NOW[0] += 6 * HOUR
        record = []
        commissions.claim("a", 3, 1, events(record), self.log.append)
        self.assertEqual(record, [("task", 3001, 33)])
        NOW[0] += DAY    # the next day's bird opens nothing new
        self.current(3)
        self.send(3, 1)
        NOW[0] += 6 * HOUR
        with mock.patch.object(EXPERIENCE, "unlock_group", return_value=None):
            commissions.claim("a", 3, 1, events(record), self.log.append)
        self.assertEqual(len(record), 1)

    # The lifetime count of finished commissions survives the history being cleared each day.
    # It fell back to 0, so the achievements for 20 or 100 commissions could never complete.
    def test_finished_count_outlives_the_history(self):
        self.send(1, 1)
        NOW[0] += 2 * HOUR
        commissions.claim("a", 1, 1, events([]), self.log.append)
        NOW[0] += DAY
        self.assertEqual(commissions.lists("a", 1)["history"], [])
        self.assertEqual(commissions.finished_count("a", 1), 1)

    # Days top up the normal ones without replacing them; history only keeps the current day.
    def test_daily_top_up(self):
        first = self.current(1)
        self.send(1, 1)
        NOW[0] += 2 * HOUR
        commissions.claim("a", 1, 1, events([]), self.log.append)
        NOW[0] += DAY
        after = self.current(1)
        self.assertEqual(sorted(t["index"] for t in after), [1, 2, 3])
        self.assertEqual({t["id"] for t in first[1:]} - {t["id"] for t in after}, set())
        self.assertEqual(commissions.lists("a", 1)["history"], [])
        STORE.data["levels"][2] = 3
        NOW[0] += DAY
        self.assertEqual(len(self.current(1)), 4)

    # Claiming after the day it was offered refills the slot at once.
    def test_late_claim_refills(self):
        self.current(1)
        self.send(1, 1)
        NOW[0] += DAY
        commissions.claim("a", 1, 1, events([]), self.log.append)
        self.assertIn(1, [t["index"] for t in self.current(1)])
        self.assertTrue(any("refilled" in line for line in self.log))
        with mock.patch.dict(data.COMMISSION_TYPES, {1: {}}):
            commissions._refill_slot("a", 2, self.log.append)
            self.assertIsNone(commissions._daily_top_up("a", {"current": [], "history": [], "next_refresh_time": 0}, 1, 0))
        commissions._refill_slot("a", 2, self.log.append)
        STORE.data["levels"][2] = 0
        commissions._refill_slot("a", 2, self.log.append)

    # Running commissions survive daily and weekly refreshes.
    def test_refreshes_keep_running(self):
        self.current(2)
        self.send(2, 2)
        STORE.data["nodes"] = [4]
        self.current(4)
        self.send(4, 1)
        NOW[0] += 8 * DAY
        self.assertEqual([(t["index"], t["state"]) for t in self.current(2)], [(2, 1), (3, 0)])
        self.assertEqual([t["state"] for t in self.current(4)], [1])

    # Tidying keeps commissions in their slots and drops extra ones.
    def test_tidy(self):
        STORE.data["adventure"][2] = {"current": [dict(commissions._offer(i, 1, 1)) for i in (0, 2, 2, 7, 3, 4)],
                                      "history": [], "next_refresh_time": NOW[0] + HOUR}
        self.assertEqual([t["index"] for t in self.current(2)], [1, 2, 3])

    # A refresh time saved by a clock that ran ahead is pulled back, which refreshes at once.
    def test_clock_ahead(self):
        STORE.data["adventure"][2] = {"current": [commissions._offer(1, 1, 1)], "history": [],
                                      "next_refresh_time": NOW[0] + 30 * DAY}
        self.assertEqual([t["quality"] for t in self.current(2)], [2, 2])
        self.assertLessEqual(STORE.data["adventure"][2]["next_refresh_time"], NOW[0] + 7 * DAY)

    # A commission type the game does not have is ignored and saves nothing.
    # A request without a type used to leave a junk entry named "None" in the saved account.
    def test_unknown_type(self):
        before = copy.deepcopy(STORE.data["adventure"])
        for kind in (9, None, "x"):
            self.assertEqual(commissions.lists("a", kind), {"current": [], "history": [], "next_refresh_time": 0})
            self.assertIsNone(commissions.find("a", kind, 1))
        self.assertEqual(STORE.data["adventure"], before)

    # Rerolls pick another commission of the quality; none if the quality has none.
    def test_reroll(self):
        task = self.current(1)[0]
        new = commissions.reroll("a", 1, 1, task, 0)
        self.assertNotEqual(new, task["id"])
        self.assertEqual(commissions.find("a", 1, 1)["flush_count"], 1)
        self.assertIsNone(commissions.reroll("a", 1, 1, dict(task, quality=7), 0))
        with mock.patch.dict(data.COMMISSIONS_BY_QUALITY, {1: [5, 6]}):
            same = (5 + NOW[0]) % 2
            self.assertNotEqual(commissions.reroll("a", 1, 1, dict(task, id=[5, 6][same]), 0), [5, 6][same])

    # Entries show characters while offered, none once claimed, and the target clue only when set.
    def test_entries(self):
        task = dict(commissions._offer(1, 1, 1), buddy_ids=[9], target_clue_id=500)
        self.assertEqual(commissions.entry(task, 1)["buddy_list"], [{"buddy_id": 9, "is_help_fight": False}])
        self.assertEqual(commissions.entry(task, 1, True)["buddy_list"], [])
        self.assertEqual((commissions.claimed_entry(task, 1)["state"], commissions.entry(task, 1)["target_clue_id"]), (2, 500))
        shown = commissions.claimed_entry(task, 1, [(31, 200), (2, 5)], 500)
        self.assertEqual((shown["drop_clue_id"], [(a["id"], a["count"]) for a in shown["award_list"]]), (500, [(31, 200), (2, 5)]))
        self.assertEqual((commissions.claimed_entry(task, 1)["drop_clue_id"], commissions.claimed_entry(task, 1)["award_list"]), (0, []))
        self.assertEqual(commissions.type_entry("a", 1)["type"], 1)


# Missing tables leave the feature empty with warnings instead of stopping the server.
class DataTest(unittest.TestCase):
    # Every table unreadable.
    def test_unreadable(self):
        broken = support.stub("gamedata", DATA_DIR="data", read_json=mock.Mock(side_effect=OSError("missing")))
        support.forget("features.buildings.data")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            empty = support.import_with("features.buildings.data", {"gamedata": broken})
        support.forget("features.buildings.data")
        self.assertEqual((empty.LEVELS, empty.FACTORY_SLOTS, empty.COMMISSIONS, empty.TASKS, empty.CHEST_GROUPS), ({},) * 5)
        self.assertEqual(output.getvalue().count("WARNING"), 6)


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


# The messages.
class MessagesTest(unittest.TestCase):
    UPDATE = "gs2c_building_update"    # the one-building message

    # A new account and a connection whose services are recorded; delayed pushes run at once.
    def setUp(self):
        new_account()
        self.player, self.router, self.connected = Player(), Router(), [True]
        record = lambda what: lambda *args, **kwargs: self.player.push(what, args)
        grant = lambda items, **options: self.player.push("grant", (items, options)) or items
        services = gate_module.BuildingServices(
            seer_level=lambda: 9, grant_items=grant, push_resources=record("resources"), push_resource=record("resource"),
            push_items=record("items"), push_experience_task=record("experience"), push_chest_list=record("chests"),
            push_achievement_progress=record("achievements"), count_commission=record("counted"),
            still_connected=lambda: self.connected[0])
        self.buildings = gate_module.Buildings(self.player, services)
        self.buildings.register(self.router)
        timer = mock.patch.object(gate_module.threading, "Timer", lambda delay, send: mock.Mock(start=send))
        timer.start()
        self.addCleanup(timer.stop)

    # Sends one request and returns what was sent for it.
    def ask(self, name, body=None):
        self.player.events.clear()
        self.assertTrue(self.router.dispatch(Request(name, 1, 1, body or {})))
        return self.player.sent()

    # The answer's error number.
    def error(self, name, body=None):
        self.ask(name, body)
        return next(detail for kind, detail in self.player.events if kind == "reply")["errcode"]

    # An upgrade pays, resends the building and its currency, and announces newly met conditions.
    def test_upgrade(self):
        STORE.data["res"][SAND] = 10
        sent = self.ask("c2gs_building_up_level", {"type": 1})
        self.assertEqual(sent, ["reply", self.UPDATE, "resource", "items", "gs2c_building_condition_finish"])
        self.assertEqual(self.error("c2gs_building_up_level", {"type": 9}), gate_module.REFUSED)
        STORE.data["levels"][1] = 1
        self.assertEqual(self.error("c2gs_building_up_level", {"type": 1}), gate_module.REFUSED)
        self.player.account_id = ""
        self.assertEqual(self.ask("c2gs_building_up_level", {"type": 2}), ["reply"])

    # Accepting, claiming one and all; the claim gives items before the delayed building update.
    def test_commissions(self):
        commissions.lists("a", 1)
        one = {"type": 1, "index": 1, "buddy_list": [{"buddy_id": 9}]}
        self.assertEqual(self.ask("c2gs_building_adventure_accept_task", one), ["reply", self.UPDATE])
        self.assertEqual(self.ask("c2gs_building_adventure_accept_task", one), ["reply"])
        batch = {"task_list": [dict(one, index=2), dict(one, index=99)]}
        self.assertEqual(self.ask("c2gs_building_adventure_batch_accept_task", batch), ["reply", self.UPDATE])
        self.assertEqual(self.ask("c2gs_building_adventure_gain_task_reward", {"type": 1, "index": 1}), ["reply"])
        NOW[0] += 6 * HOUR
        sent = self.ask("c2gs_building_adventure_gain_task_reward", {"type": 1, "index": 1})
        self.assertEqual(sent, ["grant", "counted", "reply", self.UPDATE])    # no target clue, so none drops
        self.assertIn("grant", self.ask("c2gs_building_batch_adventure_gain_task_reward"))
        listed = next(d for k, d in self.player.events if k == "reply")["task_list"]
        self.assertEqual(len(listed), 1)
        paid = next(d for k, d in self.player.events if k == "grant")[0]
        self.assertEqual(listed[0]["award_list"], [{"id": item, "count": count, "uuid": 0} for item, count in paid])
        self.assertIn(SAND, [award["id"] for award in listed[0]["award_list"]])    # the Tower Sand is on the summary
        self.connected[0] = False
        self.assertNotIn(self.UPDATE, self.ask("c2gs_building_batch_adventure_gain_task_reward"))

    # A refused claim inside claim-all is only logged.
    def test_claim_all_refusal(self):
        commissions.lists("a", 1)
        self.ask("c2gs_building_adventure_accept_task", {"type": 1, "index": 1})
        self.assertEqual(self.ask("c2gs_building_batch_adventure_gain_task_reward"), ["reply", self.UPDATE])

    # Chest claims send the chest list first; bird claims the Experience task.
    def test_claim_events(self):
        STORE.data["nodes"] = [4]
        for kind in (3, 4):
            commissions.lists("a", kind)
            self.ask("c2gs_building_adventure_accept_task", {"type": kind, "index": 1, "buddy_list": [{"buddy_id": 9}]})
        NOW[0] += 6 * HOUR
        sent = self.ask("c2gs_building_adventure_gain_task_reward", {"type": 4, "index": 1})
        self.assertEqual(sent[:2], ["chests", "achievements"])
        self.assertIn("experience", self.ask("c2gs_building_adventure_gain_task_reward", {"type": 3, "index": 1}))
        grant = next(detail for kind, detail in self.player.events if kind == "grant")
        self.assertEqual(grant[1], {"source_system_id": 14})

    # One free reroll, then Tower Sand; only offered commissions.
    def test_reroll(self):
        commissions.lists("a", 1)
        self.assertEqual(self.ask("c2gs_building_adventure_task_flush", {"type": 1, "index": 1}),
                         ["reply", self.UPDATE, "resources"])
        self.assertEqual(self.error("c2gs_building_adventure_task_flush", {"type": 1, "index": 1}), gate_module.REFUSED)
        STORE.data["res"][SAND] = data.REROLL_COST
        self.assertEqual(self.error("c2gs_building_adventure_task_flush", {"type": 1, "index": 1}), 0)
        self.assertEqual(STORE.data["res"][SAND], 0)
        self.assertEqual(self.error("c2gs_building_adventure_task_flush", {"type": 1, "index": 77}), gate_module.REFUSED)

    # Starting, speeding up, collecting and changing production.
    def test_trade_station(self):
        self.assertEqual(self.ask("c2gs_building_factory_working", {"id": 1, "material_id": 7}), ["reply", self.UPDATE])
        self.assertEqual(self.error("c2gs_building_factory_working", {"id": 1, "material_id": 8}), gate_module.REFUSED)
        self.assertEqual(self.error("c2gs_building_factory_change_material", {"id": 9, "material_id": 7}), 1)
        self.assertEqual(self.error("c2gs_building_factory_gain_award", {"id": 1}), gate_module.REFUSED)
        self.assertEqual(self.error("c2gs_building_factory_gain_award", {"id": 2}), gate_module.REFUSED)
        self.assertEqual(self.error("c2gs_building_factory_fast", {"id": 1, "fast_count": 1}), gate_module.REFUSED)
        self.assertEqual(self.error("c2gs_building_factory_fast", {"id": 1}), gate_module.REFUSED)
        STORE.data["res"][SAND] = data.SPEEDUP_COST
        self.assertEqual(self.ask("c2gs_building_factory_fast", {"id": 1, "fast_count": 1}),
                         ["reply", self.UPDATE, "resources"])
        self.assertEqual(self.ask("c2gs_building_factory_gain_award", {"id": 1}),
                         ["grant", "achievements", "reply", self.UPDATE])
        ACHIEVEMENTS.bump.assert_called_with("a", "factory_7", 50)

    # Clarity recharges; other items answer "now".
    def test_clarity(self):
        self.assertEqual(self.ask("c2gs_item_recover_time", {"id": CLARITY}), ["reply"])
        NOW[0] += DAY
        self.assertEqual(self.ask("c2gs_item_recover_time", {"id": CLARITY}), ["resources", "reply"])
        self.ask("c2gs_item_recover_time", {"id": 1})
        self.assertEqual(self.player.events[-1], ("reply", {"errcode": 0, "last_recover_time": NOW[0]}))

    # Login pushes, the task list and claims, and failures only logged.
    def test_pushes_and_failures(self):
        self.buildings.push_list()
        self.buildings.push_clue_list()
        self.assertEqual(self.player.sent(), ["gs2c_building_list", "gs2c_building_clue_list"])
        self.assertEqual(len(self.buildings.task_entries()), 4)
        self.assertEqual(self.buildings.claim_tasks([900]), ({}, []))
        self.assertEqual(self.buildings.finished_commissions(1), 0)
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        self.buildings.push_list()
        self.buildings.push_clue_list()
        self.buildings._push_building(1)
        self.buildings._push_condition(100)
        self.buildings._push_clue(1, 2, 3)
        self.buildings._push_clue_delete([1])


if __name__ == "__main__":
    unittest.main()
