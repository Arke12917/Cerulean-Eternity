# Tests of Tome of Fate's rings, chests, shops and save slots (features/tome_of_fate), with made-up tables.

import contextlib
import io
import os
import random
import unittest
from unittest import mock

import support
from core.router import Request, Router

WEEK = [100]    # the stand-in week number
MARK, UNKNOWN_MARK = 980001, 980999    # an Ancient Mark in the game's table, and one that is not
# The made-up data files, by name. Ring 1 lets the player choose its drop; ring 2 has a fixed one.
TABLES = {
    "curse_destiny_drops.json": {
        "rings": {"1": {"owning_group": 5, "drop_type": 2, "drop": 90, "cost_item": 11, "cost_count": 1, "max_level": 10},
                  "2": {"owning_group": 6, "drop_type": 1, "drop": 91, "cost_item": 0, "cost_count": 0, "max_level": 10}},
        "group_type": {"5": 1, "6": 2},
        "select": {"90": {"3": {"drop": 91}}},
        "layers": {"91": [1, [[7, 10000, 1], [8, 10000, 1]]], "92": [2, [[7, 1, 1], [8, 1, 2]]]},
        "cells": {"7": [28, 5, 5], "8": [MARK, 1, 1]}},
    "curse_ring_points.json": {"episodes": {
        "500": {"tower_id": 50, "config_id": 1, "difficulty": "Hard", "curse_group": 5, "consume_item_id": 11,
                "consume_count": 1, "unlock_after_episode_id": None, "reward_count": 100, "max_destiny_level": 10,
                "destiny_level_drop": 90, "floors": [{"room_id": 1, "cards": []}, {"room_id": 2, "cards": []}]},
        "600": {"tower_id": 60, "config_id": 2, "difficulty": "Easy", "curse_group": 6, "consume_item_id": None,
                "consume_count": 0, "unlock_after_episode_id": None, "reward_count": 100,
                "floors": [{"room_id": 3, "cards": []}]}}},
    "curse_ring_meta.json": {
        "bless": {"1": {"Name": "Attack", "CostItem": 29, "CostCnt": 5},
                  "2": {"Name": "More", "CostItem": 29, "CostCnt": 5, "PreBlessId": [1]},
                  "3": {"Name": "Odd", "CostItem": 7, "CostCnt": 5}},
        "good_group": {"101": [{"Id": 4, "ItemID": 700, "ItemNum": 2, "CostItem": 28, "CostNum": 10, "BuyLimit": 2},
                               {"Id": 5, "ItemID": 700, "ItemNum": 1, "CostItem": 7, "CostNum": 1, "BuyLimit": 2}]},
        "destiny_level": [{"Id": 1, "Grade": 1}, {"Id": 2, "Grade": 3}]},
    "curse_save_cfg.json": {"save_cfg": {"1": {"limit": 3, "time_limit": 1}, "2": {"limit": 1, "time_limit": 0}},
                            "episode_save_id": {"500": 1}, "quick_fight_config_ids": [1], "max_multiple": 4},
}


# One made-up data file.
def read(path):
    return TABLES[os.path.basename(path)]


# Stands in for state_store: currencies, ring progress, blessings, the shop and save slots.
class Store(support.ProfileStore):
    # A new account with some of each currency.
    def reset(self):
        self.res, self.destiny, self.progress, self.selection = {11: 4, 28: 100, 29: 10}, {1: 5}, {}, {}
        self.blessed, self.bought, self.puzzles, self.key_week = set(), {}, {}, None
        self.saves, self.quick_file, self.renamed = {}, 1, []

    # Currency amounts.
    def get_res_amounts(self, account):
        return dict(self.res)

    # Changes a currency.
    def add_res_amount(self, account, item, count):
        self.res[item] = self.res.get(item, 0) + count

    # Ring progress.
    def get_curse_ring_progress(self, account):
        return {ring: dict(row) for ring, row in self.progress.items()}

    # Records floors passed.
    def record_curse_ring_pass(self, account, ring, floors):
        row = self.progress.setdefault(ring, {"pass_flooridx": 0, "bit": 0})
        changed = floors > row["pass_flooridx"]
        row["pass_flooridx"] = max(row["pass_flooridx"], floors)
        return dict(row), changed

    # Destiny levels.
    def get_curse_destiny_levels(self, account):
        return dict(self.destiny)

    # Changes a destiny level.
    def add_curse_destiny_level(self, account, group, gain, limit):
        self.destiny[group] = min(limit, self.destiny.get(group, 0) + gain)
        return self.destiny[group]

    # Chosen drops.
    def get_curse_drop_selection(self, account):
        return dict(self.selection)

    # Chooses a drop.
    def set_curse_drop_selection(self, account, drop, index):
        self.selection[drop] = index

    # Unlocked blessings.
    def get_curse_bless_unlocked(self, account):
        return set(self.blessed)

    # Unlocks one.
    def mark_curse_bless_unlocked(self, account, blessing):
        self.blessed.add(blessing)

    # Shop purchases.
    def get_curse_ring_shop_buy_counts(self, account):
        return dict(self.bought)

    # Counts a purchase.
    def add_curse_ring_shop_buy_count(self, account, goods, count):
        self.bought[str(goods)] = self.bought.get(str(goods), 0) + count

    # Ancient Marks held.
    def get_puzzles(self, account):
        return self.puzzles

    # The last week keys were given.
    def get_curse_key_week(self, account):
        return self.key_week

    # Saves it.
    def set_curse_key_week(self, account, week):
        self.key_week = week

    # Removes ended saves.
    def purge_expired_curse_saves(self, account, now):
        pass

    # Save groups.
    def get_curse_saves(self, account):
        return {group: dict(saved) for group, saved in self.saves.items()}

    # The quick clear slot.
    def get_curse_quick_file(self, account):
        return self.quick_file

    # Picks it.
    def set_curse_quick_file(self, account, slot):
        self.quick_file = slot

    # Keeps a run's build.
    def set_curse_save_temp(self, account, group, build):
        self.saves.setdefault(str(group), {"files": {}})["temp"] = build

    # Saves the kept build into a slot.
    def commit_curse_save_temp(self, account, group, slot, expires):
        saved = self.saves.get(str(group)) or {}
        if not saved.get("temp"):
            return False
        saved["files"][str(slot)] = {**saved.pop("temp"), "expire_time": expires, "index": slot}
        return True

    # Renames a slot.
    def rename_curse_save(self, account, group, slot, name):
        self.renamed.append((group, slot, name))
        return str(slot) in (self.saves.get(str(group)) or {}).get("files", {})

    # Removes a slot.
    def remove_curse_save(self, account, group, slot):
        return (self.saves.get(str(group)) or {}).get("files", {}).pop(str(slot), None) is not None

    # Rewrites a word fragment in a slot.
    def replace_curse_save_phrase(self, account, group, slot, old, new, grade):
        return str(slot) in (self.saves.get(str(group)) or {}).get("files", {})


STORE = Store()    # the saved account
STORE.reset()
UNLOCK_ALL = [False]    # the developer switch opening every ring
STUBS = {    # what the real modules are replaced with
    "gamedata": support.stub_gamedata(read), "state_store": STORE,
    "clock": support.stub("clock", time=lambda: 1_000_000),
    "test_rig": support.stub("test_rig", unlock_all_curse_rings=lambda: UNLOCK_ALL[0]),
    "core.daily_reset": support.stub("core.daily_reset", next_week_start=lambda now: now + 7),
    "features.battle_pass.rules": support.stub("features.battle_pass.rules", week_index=lambda now: WEEK[0])}
# Modules rebuilt around the stand-ins, and forgotten again so other tests do not find them.
MODULES = ["features.battle_pass.rules", "core.daily_reset"] + ["features.tome_of_fate." + name for name in (
    "data", "chests", "rings", "rings_gate", "saves", "saves_gate")]
support.forget(*MODULES)
rings_gate = support.import_with("features.tome_of_fate.rings_gate", STUBS)    # rings, chests and shops
saves_gate = support.import_with("features.tome_of_fate.saves_gate", STUBS)    # save slots
data, rings, chests, saves = rings_gate.data, rings_gate.rings, rings_gate.chests, saves_gate.saves    # their rules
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


# A build as the fight server reports it at the end of a run.
RUN_BUILD = {"ornaments": ["3"], "abilities": [{"id": "10", "level": "2"}], "lost_value": 4, "debuffs": ["5"],
             "light_dust": 300, "hero_hp": {7: "0.5"}}


# Shared setup for the tests below.
class FeatureTest(unittest.TestCase):
    # A new account and a connection with the ring screens and save slots.
    def setUp(self):
        STORE.reset()
        WEEK[0], UNLOCK_ALL[0] = 100, False
        random.seed(1)
        self.player, self.router, self.week = Player(), Router(), []
        record = lambda what: lambda *args: self.player.push(what, args)
        self.rings = rings_gate.TomeRings(self.player, rings_gate.RingServices(
            grant_items=record("items"), grant_marks=record("marks"), known_marks={MARK},
            push_resources=record("resources"), push_resource=record("resource"), count_week=self.week.append))
        self.rings.register(self.router)
        self.saves = saves_gate.TomeSaves(self.player)
        self.saves.register(self.router)

    # Sends one request and returns the answer's number.
    def ask(self, name, body=None):
        self.player.events.clear()
        self.assertTrue(self.router.dispatch(Request(name, 1, 1, body)))
        return self.player.first("reply")["errcode"]


# The tables.
class DataTest(FeatureTest):
    # Each ring stage gets its floors, destiny group and settings.
    def test_stages(self):
        self.assertEqual(data.STAGES[500]["floors"], [1, 2])
        self.assertEqual((data.STAGES[500]["destiny_type"], data.STAGES[600]["max_destiny_level"]), (1, 0))
        self.assertEqual(data.STAGE_BY_RING, {1: 500, 2: 600})
        self.assertEqual((data.QUICK_RING_IDS, data.MAX_QUICK_MULTIPLE, data.STAGE_SAVE_GROUP), ({1}, 4, {500: 1}))

    # Missing tables leave Tome of Fate empty with a warning each.
    def test_unreadable(self):
        broken = support.stub_gamedata(mock.Mock(side_effect=OSError("missing")))
        name = "features.tome_of_fate.data"
        support.forget(name)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            empty = support.import_with(name, {"gamedata": broken})
        support.forget(name)
        self.assertEqual((empty.STAGES, empty.DESTINY_RINGS, empty.BLESSINGS, empty.CONTRIBUTION_GOODS,
                          empty.SAVE_GROUPS, empty.QUICK_RING_IDS, empty.MAX_QUICK_MULTIPLE),
                         ({}, {}, {}, {}, {}, set(), 1))
        self.assertEqual(output.getvalue().count("WARNING"), 4)


# Chests.
class ChestsTest(FeatureTest):
    # A choosing ring needs a choice; every cell of an ordinary layer rolls, a weighted layer picks one.
    def test_layers_and_rolls(self):
        ring = data.DESTINY_RINGS[1]
        self.assertEqual(chests.layer_for("a", ring), (None, None))
        STORE.selection = {90: 3}
        self.assertEqual((chests.layer_for("a", ring), chests.layer_for("a", data.DESTINY_RINGS[2])),
                         ((91, 3), (91, None)))
        self.assertEqual(chests.roll(91, 2), {28: 10, MARK: 2})
        self.assertEqual(chests.roll_layer(5), {})
        for _roll in range(20):
            self.assertIn(chests.roll_layer(92), ({28: 5}, {MARK: 2}))
        with mock.patch.object(random, "uniform", return_value=99):    # past every weight: the last cell
            self.assertEqual(chests.roll_layer(92), {MARK: 2})

    # Unknown marks are removed, then marks beyond the bag's room.
    def test_fitting_marks(self):
        haul = {28: 3, UNKNOWN_MARK: 1, MARK: 3, 980002: 2}
        with mock.patch.object(data, "MARK_BAG_LIMIT", 4):
            STORE.puzzles = {1: {}}
            unknown, lost = chests.fit_marks("a", haul, {MARK, 980002})
        self.assertEqual((unknown, lost, haul), ([UNKNOWN_MARK], 2, {28: 3, MARK: 3, 980002: 0}))
        self.assertEqual((chests.marks_in(haul), chests.plain_items(haul)), ([MARK] * 3, [(28, 3)]))
        self.assertEqual(chests.fit_marks("a", haul, {MARK, 980002}), ([], 0))


# Ring progress, keys and shops.
class RingsTest(FeatureTest):
    # The screen shows each ring's floors and destiny level; the developer switch opens all floors.
    def test_ring_list(self):
        STORE.progress = {1: {"pass_flooridx": 1, "bit": 3}, 9: {"pass_flooridx": 4}}
        STORE.selection = {90: 3}
        listed = rings.ring_list("a")
        self.assertEqual(listed["curse_data"][0], {"id": 1, "bit": 3, "pass_flooridx": 1, "destiny_level": 5})
        self.assertEqual(listed["curse_data"][1]["destiny_level"], 0)
        self.assertEqual(listed["curse_drop_datas"], [{"curse_id": 1, "drop_index": 3}])
        UNLOCK_ALL[0] = True
        self.assertEqual(rings.best_floors("a"), [{"tower_id": 50, "max_floor": 2}, {"tower_id": 60, "max_floor": 1}])
        self.assertEqual(rings.destiny_gain(2), 4)

    # Keys come weekly, capped; the first time gives one week's keys.
    def test_keys(self):
        self.assertIn("+2", rings.recover_keys("a"))
        self.assertIsNone(rings.recover_keys("a"))
        WEEK[0] = 109
        self.assertIn("+18", rings.recover_keys("a"))    # nine weeks of two keys, under the limit
        self.assertEqual(rings.keys_held("a"), 24)    # the account started with 4
        WEEK[0] = 300
        self.assertIn(f"+{data.KARMA_KEY_LIMIT - 24}", rings.recover_keys("a"))    # many weeks of keys stop at the limit
        self.assertEqual(rings.keys_held("a"), data.KARMA_KEY_LIMIT)
        self.assertEqual(data.KARMA_KEY_LIMIT, 99)
        self.assertTrue(self.rings.over_key_limit({"target_id": 11, "count": 1}, 1))
        self.assertFalse(self.rings.over_key_limit({"target_id": 12, "count": 99}, 1))

    # Blessings need the ones before them and their currency.
    def test_blessings(self):
        self.assertEqual(self.ask("c2gs_curse_ring_unlock", {"bless_id": 2}), data.BAD_REQUEST)
        self.assertEqual(self.ask("c2gs_curse_ring_unlock", {"bless_id": 1}), 0)
        self.assertEqual(self.player.sent(), ["resources", "resource", "reply"])
        self.assertEqual(self.ask("c2gs_curse_ring_unlock", {"bless_id": 1}), data.BAD_REQUEST)
        self.assertEqual(self.ask("c2gs_curse_ring_unlock", {"bless_id": 3}), data.BAD_REQUEST)
        STORE.res[29] = 0
        self.assertEqual(self.ask("c2gs_curse_ring_unlock", {"bless_id": 2}), data.NOT_ENOUGH)
        self.assertEqual(self.ask("c2gs_curse_ring_unlock"), data.BAD_REQUEST)

    # The contribution shop checks the limit, the currency and the amount held.
    def test_contribution_shop(self):
        self.assertEqual(self.ask("c2gs_curse_ring_shop_buy", {"good_id": 4, "good_num": 2}), 0)
        self.assertEqual(self.player.sent(), ["resources", "resource", "items", "reply"])
        for body, answer in (({"good_id": 4, "good_num": 1}, data.NOT_ENOUGH),
                             ({"good_id": 5, "good_num": 1}, data.BAD_REQUEST),
                             ({"good_id": 4, "good_num": 0}, data.BAD_REQUEST),
                             ({"good_id": 4}, data.BAD_REQUEST),    # no count: it used to drop the connection
                             ({"good_id": 9, "good_num": 1}, data.BAD_REQUEST)):
            self.assertEqual(self.ask("c2gs_curse_ring_shop_buy", body), answer, body)
        STORE.bought, STORE.res[28] = {}, 0
        self.assertEqual(self.ask("c2gs_curse_ring_shop_buy", {"good_id": 4, "good_num": 1}), data.NOT_ENOUGH)

    # Choosing drops only works on choosing rings and their options.
    def test_choosing_drops(self):
        body = lambda ring, index: {"curse_drop_data": {"curse_id": ring, "drop_index": index}}
        self.assertEqual(self.ask("c2gs_activity_curse_select_drop", body(1, 3)), 0)
        self.assertEqual(STORE.selection, {90: 3})
        for wrong in (body(2, 3), body(1, 4), body(9, 3), None):
            self.assertEqual(self.ask("c2gs_activity_curse_select_drop", wrong), data.BAD_REQUEST)

    # Destiny levels become chests, paying keys; each check refuses in turn.
    def test_destiny_chests(self):
        asking = lambda stage, grade: self.ask("c2gs_get_curse_desnity_level_award",
                                               {"curse_episode": stage, "grade": grade})
        self.assertEqual(asking(500, 1), data.BAD_REQUEST)    # nothing chosen
        STORE.selection = {90: 3}
        self.assertEqual(asking(500, 6), data.NOT_ENOUGH)
        self.assertEqual(asking(500, 2), 0)
        self.assertEqual(self.player.sent(), ["resources", "resource", "items", "marks", "gs2c_award_record",
                                              "gs2c_activity_curse_destiny_level", "gs2c_activity_curse_update", "reply"])
        self.assertEqual((STORE.destiny[1], self.week), (3, [2]))
        self.assertEqual(asking(600, 1), data.NOT_ENOUGH)    # ring 2 has no destiny levels yet
        for stage, grade in ((500, 0), (None, 1)):
            self.assertEqual(asking(stage, grade), data.BAD_REQUEST, (stage, grade))
        with mock.patch.object(data, "MARK_BAG_LIMIT", 0):
            self.assertEqual(asking(500, 1), data.BAD_REQUEST)
        STORE.res[11], STORE.key_week = 0, 100
        self.assertEqual(asking(500, 1), data.NOT_ENOUGH)

    # Quick clear chests drop what fits, show marks, and count towards the weekly chest tasks.
    def test_quick_chests(self):
        info = data.STAGES[500]
        self.assertEqual(self.rings.open_quick_chests(info, 1), {})    # nothing chosen
        STORE.selection = {90: 3}
        self.assertEqual(self.rings.open_quick_chests(info, 2), {28: 10, MARK: 2})
        self.assertEqual(self.week, [2])
        STORE.puzzles = {number: {} for number in range(data.MARK_BAG_LIMIT)}
        self.assertEqual(self.rings.open_quick_chests(info, 1), {28: 5})
        self.assertEqual(self.rings.open_quick_chests(info, 0), {})
        with mock.patch.dict(data.DESTINY["layers"], {"91": [1, [[9, 10000, 1]]]}):
            with mock.patch.dict(data.DESTINY["cells"], {"9": [UNKNOWN_MARK, 1, 1]}):
                self.assertEqual(self.rings.open_quick_chests(info, 1), {})
        self.assertIn("not in this build", " ".join(str(detail) for _kind, detail in self.player.events))

    # Floors passed update the ring once per best, and settle into destiny levels once.
    def test_run_progress(self):
        self.rings.record_floors_passed(500, 2)
        self.assertEqual(self.player.sent(), ["gs2c_activity_curse_update", "gs2c_tower_history_floor"])
        self.player.events.clear()
        self.rings.record_floors_passed(500, 1)
        self.rings.record_floors_passed(500, 0)
        self.rings.record_floors_passed(7, 1)
        self.assertEqual(self.player.sent(), [])
        self.rings.record_floors_passed(500, 2)
        self.rings.settle_run(500)
        self.assertEqual(STORE.destiny[1], 9)
        self.player.events.clear()
        self.rings.settle_run(500)
        self.assertEqual(self.player.sent(), [])
        self.rings.record_floors_passed(500, 2)
        with mock.patch.object(data, "DESTINY_LEVELS_PER_FLOOR", {}):
            self.rings.settle_run(500)
        self.assertEqual(STORE.destiny[1], 9)

    # The login pushes, which send nothing before login.
    def test_pushes(self):
        self.rings.push_list()
        self.rings.recover_keys()
        self.assertEqual(self.player.sent(),
                         ["gs2c_activity_curse_list", "gs2c_tower_history_floor", "gs2c_activity_curse_destiny_level"])
        self.player.account_id = ""
        self.player.events.clear()
        for push in (self.rings.push_list, self.rings.push_floor_records, self.rings.push_destiny_levels,
                     self.rings.recover_keys, self.saves.push_all):
            push()
        self.assertEqual((self.player.events, self.rings.open_quick_chests(data.STAGES[500], 1)), ([], {}))


# Save slots and quick clears.
class SavesTest(FeatureTest):
    # A run's build is kept, then saved into a slot, hiding what the game is not sent.
    def test_keep_and_save(self):
        self.saves.keep_run_build(500, RUN_BUILD, {2: {"branch_id": "1"}, 1: {"level": 3}}, 6)
        kept = STORE.saves["1"]["temp"]
        self.assertEqual((kept["sect"], kept["equation_list"][0]), (6, {"id": 1, "level": 3, "branch_id": 0}))
        self.assertEqual((kept["hero_hp"], kept["light_dust"]), ({"7": 0.5}, 300))
        self.saves.keep_run_build(600, RUN_BUILD, {}, 1)    # a stage without save slots
        self.assertEqual(self.ask("c2gs_activity_curse_set_save_data", {"save_id": 1, "save_idx": 2}), 0)
        self.assertEqual(self.player.sent(), ["gs2c_activity_curse_save_data_update", "reply"])
        shown = self.player.first("gs2c_activity_curse_save_data_update")["curse_save_data"]["save_list"][0]
        self.assertNotIn("hero_hp", shown)
        self.assertNotIn("light_dust", shown)
        self.assertEqual(shown["expire_time"], 1_000_007)
        for body in ({"save_id": 1, "save_idx": 2}, {"save_id": 1, "save_idx": 9}, {"save_id": 7, "save_idx": 1}, None):
            self.assertEqual(self.ask("c2gs_activity_curse_set_save_data", body), data.BAD_REQUEST, body)

    # Renaming and removing act on filled slots only.
    def test_rename_and_remove(self):
        STORE.saves = {"1": {"files": {"2": {"index": 2}}}}
        self.assertEqual(self.ask("c2gs_activity_curse_change_name", {"save_id": 1, "save_idx": 2}), 0)
        self.assertEqual(STORE.renamed, [(1, 2, "")])
        self.assertEqual(self.ask("c2gs_activity_curse_remove_save_data", {"save_id": 1, "save_idx": 2}), 0)
        self.assertEqual(self.ask("c2gs_activity_curse_remove_save_data", {"save_id": 1, "save_idx": 2}),
                         data.BAD_REQUEST)

    # The quick clear slot must hold a save; every save screen shows each group.
    def test_quick_slot_and_screen(self):
        self.assertEqual(self.ask("c2gs_activity_curse_set_save_id", {"save_idx": 2}), data.BAD_REQUEST)
        STORE.saves = {"1": {"files": {"2": {"index": 2}}, "temp": {"index": 0}}}
        self.assertEqual(self.ask("c2gs_activity_curse_set_save_id", {"save_idx": 2}), 0)
        self.player.events.clear()
        self.saves.push_all()
        groups = self.player.first("gs2c_activity_curse_save_data")["curse_save_datas"]
        self.assertEqual([group["id"] for group in groups], [1, 2])
        self.assertIn("temp_save_data", groups[0])
        self.player.account_id = ""
        self.assertEqual(self.ask("c2gs_activity_curse_set_save_id"), data.BAD_REQUEST)
        self.assertEqual(self.ask("c2gs_activity_curse_change_name"), data.BAD_REQUEST)
        self.assertEqual(saves.start_quick("", 500, data.STAGES[500], {}), (data.BAD_REQUEST, "", None))

    # A quick clear copies the picked save, limits the multiple and checks the keys.
    def test_quick_clear(self):
        info = data.STAGES[500]
        self.assertEqual(self.saves.start_quick(500, info, {})[0], data.BAD_REQUEST)
        STORE.saves = {"1": {"files": {"1": {"sect": 2, "ability_list": [{"id": 10, "level": 1}]}}}}
        self.assertEqual(self.saves.start_quick(500, info, {"challenge_multiple": 9})[0], 0)
        STORE.res[11] = 1
        self.assertEqual(self.saves.start_quick(500, info, {"challenge_multiple": 2})[0], data.NOT_ENOUGH)
        answer, quick = self.saves.start_quick(500, info, {})
        self.assertEqual((answer, quick["mult"], quick["keys"], quick["slot"], quick["save_id"]), (0, 1, 1, 1, 1))
        self.assertTrue(self.saves.reforge(quick, 10, 20, 3))
        self.assertEqual(quick["file"]["ability_list"], [{"id": 20, "level": 3}])
        self.assertEqual(STORE.saves["1"]["files"]["1"]["ability_list"], [{"id": 10, "level": 1}])
        self.assertFalse(self.saves.reforge(None, 10, 20, 3))
        self.assertFalse(self.saves.reforge({**quick, "slot": 3}, 10, 20, 3))


if __name__ == "__main__":
    unittest.main()
