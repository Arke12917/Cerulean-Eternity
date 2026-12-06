# Tests of character and weapon progression (features/progression), with made-up cost tables.

import contextlib
import io
import os
import unittest
from unittest import mock

import support
from core.router import Request, Router

HERO = 1001001    # a character with a potential item (20001)
COIN = 2          # Orelium, also the coin of every cost
# The made-up cost tables.
COSTS = {
    "buddy_break_curve": {"max_break_lv": 3, "tiers": [
        {"break_lv": 1, "coin": 10, "tier_item_id": 1020, "tier_item_count": 2, "elem_tier": 2, "elem_item_count": 1},
        {"break_lv": 2, "coin": 10, "tier_item_id": 1020, "tier_item_count": 2, "elem_tier": 1, "elem_item_count": 1}]},
    "buddy_elemental_item_tier1": {str(HERO): 1060},
    "buddy_advance_curve": {"max_lv": 3, "cost_count_per_level": 1},
    "buddy_talent_curve": {"max_lv": 3, "need_break_by_level": {"2": 1, "3": 2}},
    "equip_break_curve": {"tiers": [{"break_lv": 1, "coin": 100, "item_id": 1010, "item_count": 4},
                                    {"break_lv": 2, "coin": 200, "item_id": 1010, "item_count": 6}]},
    "equip_sync_item_by_quality": {"4": 32},
}
# The made-up skill table: skill 7 is raised from level 1 (coins 50, three of 1080) and from level 2 (needs breakthrough 2).
SKILL_TABLE = {"max_raw": 3, "skills": {"7": {"1": [1, {"2": 50, "1080": 3}], "2": [2, {"2": 5, "1081": 1}]}}}
# The made-up privileges, with different shares so the refunds can be told apart.
PRIVILEGES = {"weapon_reforge": {"privilege_id": 2, "gold_rebate_pct": 5000, "exp_rebate_pct": 10000,
                                 "break_rebate_pct": 10000},
              "weapon_disassembly": {"privilege_id": 3, "gold_rebate_pct": 10000, "exp_rebate_pct": 10000,
                                     "break_rebate_pct": 5000}}
LEVEL_TABLE = {level: 100 for level in range(1, 91)}    # every level costs 100 experience
COIN_TABLE = {level: 1 for level in range(1, 91)}       # and 1 coin for weapons
CATALOG = {10: {"quality": 3}, 11: {"quality": 4}}      # a blue and a purple weapon


# One data file or level table by name.
def read(path):
    name = os.path.basename(path)
    if name == "skill_levels.json":
        return SKILL_TABLE
    return COSTS if name.startswith("buddy_equip") else PRIVILEGES


# Stands in for the game data reader.
GAMEDATA = support.stub("gamedata", DATA_DIR="data", read_json=read,
                        table=lambda name: COIN_TABLE if "coin" in name else LEVEL_TABLE)


# Stands in for state_store: characters, skills, affection, weapons, bag and currencies of one account.
class Store(support.ProfileStore):
    # A fresh account with plenty of everything and two blue and two purple weapons.
    def reset(self):
        self.progress = {"lv": 1, "exp": 0, "break_lv": 1, "advance": 1, "talent_lv": 1}
        self.skills = {}                  # skill id -> level
        self.favor = {"favor_lv": 3, "favor_exp": 0, "favor_item_already_exp": 0, "gained_favor_award_level": 1}
        self.bag = {1000: 100, 1005: 100, 1020: 10, 1065: 5, 1060: 5, 20001: 1, 1080: 9, 1081: 9, 1010: 20}
        self.res = {COIN: 1000, 32: 3}    # currencies
        self.weapons = {i: {"weapon_id": 10 if i < 3 else 11, "buddy_id": HERO, "lv": 1, "break_lv": 1, "exp": 0,
                            "advance": 1, "locked": i == 2} for i in (1, 2, 3, 4)}    # weapons 3 and 4 are purple
        self.equipped = 1                 # the equipped weapon

    # A character's progress, copied as the real store does.
    def get_buddy_progress(self, account, character):
        return dict(self.progress)

    # Saves character progress.
    def update_buddy_progress(self, account, character, **fields):
        self.progress.update(fields)

    # A skill's level.
    def get_skill_progress(self, account, character, skill):
        return {"lv": self.skills.get(skill, 1)}

    # Saves a skill level.
    def update_skill_progress(self, account, character, skill, lv):
        self.skills[skill] = lv

    # A character's affection, copied.
    def get_buddy_favor(self, account, character):
        return dict(self.favor)

    # Saves affection.
    def set_buddy_favor(self, account, character, level, exp, item_exp, claimed):
        self.favor.update(favor_lv=level, favor_exp=exp, favor_item_already_exp=item_exp, gained_favor_award_level=claimed)

    # Bag entries.
    def get_bag_items(self, account):
        return {item: {"count": count} for item, count in self.bag.items()}

    # Adds to the bag.
    def add_bag_item(self, account, item, count):
        self.bag[item] = self.bag.get(item, 0) + count

    # Takes from the bag if there is enough.
    def consume_bag_item(self, account, item, count):
        if self.bag.get(item, 0) < count:
            return False
        self.bag[item] -= count
        return True

    # Currency amounts.
    def get_res_amounts(self, account):
        return dict(self.res)

    # Changes a currency.
    def add_res_amount(self, account, item, count):
        self.res[item] = self.res.get(item, 0) + count

    # One weapon, copied.
    def get_instance(self, account, uuid):
        return dict(self.weapons[uuid]) if uuid in self.weapons else None

    # Changes a weapon.
    def update_instance(self, account, uuid, **fields):
        if uuid in self.weapons:
            self.weapons[uuid].update(fields)

    # Deletes a weapon unless locked (without bypass) or equipped.
    def delete_instance(self, account, uuid, bypass_lock=False):
        weapon = self.weapons.get(uuid)
        if not weapon or (weapon["locked"] and not bypass_lock) or uuid == self.equipped:
            return False
        del self.weapons[uuid]
        return True

    # The equipped weapon.
    def get_equipped_instance_id(self, account, character):
        return self.equipped

    # Equips a weapon.
    def set_equipped_instance_id(self, account, character, uuid):
        self.equipped = uuid


STORE = Store()    # the saved account
STORE.reset()
# Affection level N gives N of item 3.
OUTFITS = support.stub("outfits", affection_awards=lambda character, level: [(3, level)])
STUBS = {"gamedata": GAMEDATA, "state_store": STORE, "features.wardrobe.outfits": OUTFITS}    # what the real modules are replaced with
MODULES = ["features.progression." + name for name in ("data", "levels", "characters", "weapons", "gate")]    # rebuilt
support.forget(*MODULES)
with contextlib.redirect_stdout(io.StringIO()):
    gate_module = support.import_with("features.progression.gate", STUBS)    # imports the rules and tables
characters, weapons, data = gate_module.characters, gate_module.weapons, gate_module.data    # the modules the gate uses
support.forget(*MODULES)    # other tests must not find these stand-in versions


# Character upgrades.
class CharactersTest(unittest.TestCase):
    # A fresh account.
    def setUp(self):
        STORE.reset()

    # Books are used up; levels stop at the cap and spare experience is lost there.
    def test_levels(self):
        result = characters.upgrade("a", HERO, [{"id": 1000, "count": 3}, {"id": 1000, "count": 1000}, {"id": 5}])
        self.assertEqual((result["level"], result["gained"], result["kept"], STORE.bag[1000]), (4, 300, 0, 97))
        self.assertEqual(characters.upgrade("a", HERO, [{"id": 1000, "count": 30}])["level"], 20)
        self.assertEqual((STORE.progress["exp"], data.LEVEL_CAPS[1]), (0, 20))

    # Breakthrough needs coins and both materials, raises the level to the old cap and ends at the top.
    def test_breakthrough(self):
        STORE.res[COIN] = 0
        self.assertIn("insufficient", characters.breakthrough("a", HERO)[0])
        STORE.res[COIN] = 100
        refusal, result = characters.breakthrough("a", HERO)
        self.assertEqual((refusal, result["level"], result["items"], STORE.bag[1065]), (None, 20, [1020, 1065], 4))
        self.assertEqual(characters.breakthrough("a", HERO)[1]["level"], 40)
        self.assertIn("already at max", characters.breakthrough("a", HERO)[0])
        STORE.progress["break_lv"] = 1
        with mock.patch.dict(data.COSTS, {"buddy_elemental_item_tier1": {}}):
            self.assertIsNone(characters.breakthrough("a", HERO)[1]["items"][1])

    # Potential needs its item and says so; talent needs a breakthrough.
    def test_potential_and_talent(self):
        refusal, answered, result = characters.raise_potential("a", HERO)
        self.assertEqual((refusal, result["advance"]), (None, 2))
        self.assertEqual(characters.raise_potential("a", HERO)[:2], ("insufficient item 20001", True))
        STORE.progress["advance"] = 3
        self.assertEqual(characters.raise_potential("a", HERO)[1], False)
        self.assertEqual(characters.raise_talent("a", HERO), (None, 2))
        self.assertIn("required 2", characters.raise_talent("a", HERO)[0])
        STORE.progress["talent_lv"] = 3
        self.assertIn("already at max", characters.raise_talent("a", HERO)[0])

    # A skill level costs what the row of the level it is at lists (not the next level's row, which the old server charged),
    # needs that row's breakthrough, and stops at the trained maximum.
    def test_skills(self):
        STORE.res[COIN] = 0
        self.assertIn("insufficient", characters.raise_skill("a", HERO, 7)[0])
        STORE.res[COIN] = 100
        refusal, result = characters.raise_skill("a", HERO, 7)
        self.assertEqual((refusal, result["items"], result["coins"], result["level"]), (None, [1080], 50, 2))
        self.assertEqual((STORE.res[COIN], STORE.bag[1080]), (50, 6))
        self.assertIn("required 2", characters.raise_skill("a", HERO, 7)[0])    # needs breakthrough 2
        STORE.progress["break_lv"] = 2
        self.assertEqual(characters.raise_skill("a", HERO, 7)[1]["items"], [1081])
        self.assertIn("trained maximum", characters.raise_skill("a", HERO, 7)[0])
        self.assertIn("trained maximum", characters.raise_skill("a", HERO, 99)[0])

    # Every unclaimed affection level is claimed at once, once.
    def test_affection(self):
        self.assertEqual(characters.claim_affection("a", HERO), (1, 3, {3: 5}))
        self.assertEqual(characters.claim_affection("a", HERO), (3, 3, {}))


# Weapon upgrades and refunds.
class WeaponsTest(unittest.TestCase):
    # A fresh account.
    def setUp(self):
        STORE.reset()

    # Books are kept when the weapon is unknown.
    def test_levels(self):
        self.assertEqual(weapons.upgrade("a", 1, [{"id": 1005, "count": 2}])["level"], 2)
        self.assertIsNone(weapons.upgrade("a", 99, [{"id": 1005, "count": 2}]))
        self.assertEqual(STORE.bag[1005], 98)    # only the real weapon's books went (the unknown one's went too)

    # Breakthroughs need coins and items and stop at the quality's maximum or where costs end.
    def test_breakthrough(self):
        STORE.res[COIN] = 0
        self.assertIn("insufficient", weapons.breakthrough("a", 1, STORE.get_instance("a", 1), CATALOG)[0])
        STORE.res[COIN] = 1000
        self.assertEqual(weapons.breakthrough("a", 1, STORE.get_instance("a", 1), CATALOG)[1]["break_lv"], 2)
        self.assertIn("already at max", weapons.breakthrough("a", 1, {"weapon_id": 10, "break_lv": 4}, CATALOG)[0])
        self.assertIn("no cost data", weapons.breakthrough("a", 1, {"weapon_id": 10, "break_lv": 3}, CATALOG)[0])

    # Copies add their synchronization, items count for qualities that take them, and nothing paid still gains one.
    def test_synchronize(self):
        weapon = STORE.get_instance("a", 3)
        STORE.weapons[4]["advance"] = 2
        refusal, result = weapons.synchronize("a", 3, weapon, 4, 1, CATALOG)
        self.assertEqual((result["level"], result["gained"], result["deleted"], STORE.res[32]), (4, 3, True, 2))
        self.assertIn("insufficient", weapons.synchronize("a", 3, weapon, None, 9, CATALOG)[0])
        self.assertEqual(weapons.synchronize("a", 1, STORE.get_instance("a", 1), None, 0, CATALOG)[1]["gained"], 1)
        refusal, result = weapons.synchronize_many("a", 3, STORE.get_instance("a", 3), [2, 99], 0, CATALOG)
        self.assertEqual((result["gained"], result["deleted"], result["level"]), (2, [2], 5))
        self.assertIn("insufficient", weapons.synchronize_many("a", 3, weapon, [], 9, CATALOG)[0])
        self.assertEqual(weapons.synchronize_many("a", 3, weapon, [], 1, CATALOG)[1]["paid_item"], 32)

    # Level costs span breakthroughs; unspent experience counts below the cap only; books cover any remainder.
    def test_costs(self):
        self.assertEqual(weapons.level_costs(1, 3), (3, 300))
        self.assertEqual(weapons.level_costs(2, 22), (22, 2200))
        self.assertEqual(weapons.break_costs(3), (300, {1010: 10}))
        books = {}
        weapons.add_books(5600 + 350 + 7, books)
        self.assertEqual(books, {1008: 1, 1006: 1, 1005: 1})
        weapons.add_books(0, books)
        self.assertEqual(weapons._experience_spent({"break_lv": 1, "lv": 20, "exp": 55})[1], 2000)
        self.assertEqual(weapons._experience_spent({"break_lv": 1, "lv": 1, "exp": 55})[1], 155)

    # Reforging refunds the shares and keeps synchronization.
    def test_reforge(self):
        STORE.weapons[1].update(lv=21, break_lv=2, advance=3)
        refund = weapons.reforge("a", 1, STORE.get_instance("a", 1), PRIVILEGES["weapon_reforge"])
        self.assertEqual((refund[1010], refund[COIN]), (4, 61))
        self.assertEqual((STORE.weapons[1]["lv"], STORE.weapons[1]["advance"]), (1, 3))

    # Salvaging refunds with the privilege; locked and equipped weapons are refunded but kept, as the old server did.
    def test_salvage(self):
        STORE.weapons[2].update(lv=3, break_lv=2)    # locked: it stays
        STORE.weapons[3].update(lv=3, break_lv=2)    # free: it goes, and only it is refunded
        refund, deleted = weapons.salvage("a", [1, 2, 3, 99], PRIVILEGES["weapon_disassembly"])
        self.assertEqual((deleted, refund[1010]), ([3], 2))
        self.assertIn(2, STORE.weapons)
        # Salvaging only the locked weapon pays nothing, however often it is asked (it paid every time).
        self.assertEqual(weapons.salvage("a", [2], PRIVILEGES["weapon_disassembly"]), ({}, []))
        self.assertEqual(weapons.salvage("a", [4], None), ({}, [4]))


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


# The messages, with pushes recorded by name.
class MessagesTest(unittest.TestCase):
    # A fresh account and a connection in the normal single-push mode.
    def setUp(self):
        STORE.reset()
        self.player = Player()
        self.router = self.connect(single_push=True)

    # A router for a progression feature with the push mode.
    def connect(self, single_push):
        record = lambda what: lambda *args, **kwargs: self.player.push(what, args)
        names = ("character", "character_update", "characters", "weapon", "weapon_update", "weapons", "bag", "items",
                 "resources", "resource")
        services = gate_module.ProgressionServices(
            weapon_catalog=CATALOG, single_push=single_push,
            **{"push_" + name: record(name) for name in names}, grant_items=record("grant"),
            sync_achievements=record("achievements"))
        router = Router()
        gate_module.Progression(self.player, services).register(router)
        return router

    # Sends one request and returns what was sent for it.
    def ask(self, name, body=None, router=None):
        self.player.events.clear()
        self.assertTrue((router or self.router).dispatch(Request(name, 1, 1, body if body is not None else {})))
        return self.player.sent()

    # Character messages push in the old order; refusals send nothing except potential's missing item.
    def test_characters(self):
        self.assertEqual(self.ask("c2gs_buddy_upgrade", {"id": HERO, "cost": [{"id": 1000, "count": 1}]}),
                         ["reply", "items", "achievements", "character"])
        self.assertEqual(self.ask("c2gs_buddy_break", {"id": HERO}), ["items", "resources", "character_update", "reply"])
        answer = self.player.events[-2][1]    # before the log line
        self.assertEqual((answer["oldlv"], answer["newlv"]), (1, 2))    # breakthrough numbers, as the old server sent
        self.assertEqual(self.ask("c2gs_buddy_advance", {"id": HERO}), ["character_update", "bag", "items", "reply"])
        self.assertEqual(self.ask("c2gs_buddy_advance", {"id": HERO}), ["reply"])
        STORE.progress["advance"] = 3
        self.assertEqual(self.ask("c2gs_buddy_advance", {"id": HERO}), [])
        self.assertEqual(self.ask("c2gs_buddy_talent_up_level", {"buddy_id": HERO}), ["character_update", "reply"])
        STORE.progress["talent_lv"] = 3
        refused = ["bag", "resources", "character", "reply"]    # a refused upgrade is answered and the screen's data resent
        self.assertEqual(self.ask("c2gs_buddy_talent_up_level", {"buddy_id": HERO}), refused)
        self.assertEqual(self.player.events[-1][1], {"errcode": gate_module.REFUSED})
        self.assertEqual(self.ask("c2gs_buddy_skill_upgrade", {"id": HERO, "sk_id": 7}),
                         ["items", "resources", "character_update", "reply"])
        self.assertEqual(self.ask("c2gs_buddy_skill_upgrade", {"id": HERO, "sk_id": 9}), refused)
        STORE.progress["break_lv"] = 3
        self.assertEqual(self.ask("c2gs_buddy_break", {"id": HERO}), refused)
        self.assertEqual(self.ask("c2gs_buddy_get_favor_level_award", {"buddy_id": HERO}), ["character", "grant", "reply"])
        self.assertEqual(self.ask("c2gs_buddy_get_favor_level_award", {}), ["reply"])
        with mock.patch.object(STORE, "get_buddy_favor", side_effect=RuntimeError):
            self.ask("c2gs_buddy_get_favor_level_award", {})
        self.assertEqual(self.player.events[-1], ("reply", {"errcode": 0, "gained_favor_award_level": 1}))

    # A character request without a whole-number id changes nothing and spends nothing.
    # It used to be saved as a character named "None", and the account could no longer log in.
    def test_character_requests_without_an_id_change_nothing(self):
        before = (dict(STORE.bag), dict(STORE.progress), dict(STORE.res))
        requests = (("c2gs_buddy_upgrade", {"cost": [{"id": 1000, "count": 1}]}), ("c2gs_buddy_break", {}),
                    ("c2gs_buddy_advance", {}), ("c2gs_buddy_talent_up_level", {}), ("c2gs_buddy_skill_upgrade", {"sk_id": 7}),
                    ("c2gs_buddy_upgrade", {"id": "7", "cost": [{"id": 1000, "count": 1}]}))
        for name, body in requests:
            self.assertEqual(self.ask(name, body), [], name)
        self.assertEqual((STORE.bag, STORE.progress, STORE.res), before)

    # Weapon messages push in the old order; unknown weapons get nothing.
    def test_weapons(self):
        self.assertEqual(self.ask("c2gs_equip_upgrade", {"uuid": 1, "cost": [{"id": 1005, "count": 1}]}),
                         ["reply", "items", "weapon"])
        self.assertEqual(self.ask("c2gs_equip_break", {"uuid": 1}), ["items", "resources", "weapon_update", "reply"])
        self.assertEqual(self.ask("c2gs_equip_advance", {"uuid": 3, "cost_item_count": 1}),
                         ["resources", "resource", "items", "weapon", "reply"])
        self.assertEqual(self.ask("c2gs_equip_advance", {"uuid": 3, "cost_equip_uuid": 4}), ["bag", "weapons", "reply"])
        self.assertEqual(self.ask("c2gs_equip_advance_list", {"uuid": 1}), ["bag", "weapons", "reply"])
        self.assertEqual(self.ask("c2gs_equip_lock", {"uuid": 1}), ["weapon_update", "reply"])
        self.assertEqual(self.ask("c2gs_wear_equip", {"buddy_id": HERO, "equip_uuid": 3}),
                         ["character_update", "weapon", "weapon", "reply"])
        self.assertEqual(self.ask("c2gs_wear_equip", {"buddy_id": 5, "equip_uuid": 3}), [])
        for name in ("c2gs_equip_upgrade", "c2gs_equip_break", "c2gs_equip_advance", "c2gs_equip_advance_list",
                     "c2gs_equip_lock", "c2gs_reshape_equip"):
            self.assertEqual(self.ask(name, {"uuid": 99}), [], name)
        self.assertEqual(self.ask("c2gs_equip_break", {"uuid": 2}), ["items", "resources", "weapon_update", "reply"])
        STORE.weapons[2]["break_lv"] = 4
        self.assertEqual(self.ask("c2gs_equip_break", {"uuid": 2}), [])
        self.assertEqual(self.ask("c2gs_equip_advance", {"uuid": 3, "cost_item_count": 99}), [])
        self.assertEqual(self.ask("c2gs_equip_advance_list", {"uuid": 3, "cost_item_count": 99}), [])

    # Reforge and salvage show the refund in the reward window.
    def test_refunds(self):
        STORE.weapons[3].update(lv=3)
        self.assertEqual(self.ask("c2gs_reshape_equip", {"uuid": 3, "newbie_privilege_id": 2}),
                         ["bag", "resources", "weapons", "reply", "gs2c_award_record"])
        self.assertEqual(self.ask("c2gs_reshape_equip", {"uuid": 3, "newbie_privilege_id": 9}), [])
        STORE.weapons[4].update(lv=3)
        self.assertEqual(self.ask("c2gs_decompose_equip", {"uuid_list": [4], "newbie_privilege_id": 3}),
                         ["reply", "bag", "resources", "gs2c_award_record", "weapons"])
        self.assertEqual(self.ask("c2gs_decompose_equip", {}), ["reply", "weapons"])

    # Without single pushes, whole lists are resent, and a used-up material always resends the bag.
    def test_whole_lists_and_failures(self):
        whole = self.connect(single_push=False)
        self.assertEqual(self.ask("c2gs_buddy_upgrade", {"id": HERO}, whole), ["reply", "bag", "characters", "character"])
        self.assertEqual(self.ask("c2gs_buddy_break", {"id": HERO}, whole)[0], "bag")
        self.assertEqual(self.ask("c2gs_equip_upgrade", {"uuid": 1}, whole), ["reply", "bag", "weapons"])
        self.assertEqual(self.ask("c2gs_wear_equip", {"buddy_id": HERO, "equip_uuid": 3}, whole),
                         ["characters", "character", "weapons", "reply"])
        STORE.bag[1005] = 1
        self.assertEqual(self.ask("c2gs_equip_upgrade", {"uuid": 1, "cost": [{"id": 1005, "count": 1}]}),
                         ["reply", "bag", "weapon"])
        with mock.patch.object(STORE, "get_instance", side_effect=RuntimeError("broken")):
            self.assertEqual(self.ask("c2gs_equip_lock", {"uuid": 1}), [])
        self.assertTrue(self.player.events[-1][1].endswith("broken"))


if __name__ == "__main__":
    unittest.main()
