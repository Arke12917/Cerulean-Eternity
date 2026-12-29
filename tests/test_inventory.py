# Tests of the inventory (features/inventory), with a made-up bag table.

import unittest
from unittest import mock

import support

# A weapon, a picture frame picture and an outfit, with ids above the currencies like the game's.
WEAPON, PICTURE, OUTFIT = 2010700, 990800, 3000900
WEAPONS = {WEAPON: {"buddy_id": 7}}    # the one weapon, belonging to character 7
PICTURES = {PICTURE}                    # the one picture frame picture
MARK = 980001                       # an Ancient Mark
# Made-up bags: weapons from 2010700 (2 slots) and materials 1000-1999 (2 slots).
BAG_TABLE = {"types": [{"id_begin": WEAPON, "id_end": WEAPON + 99, "award_type": 2, "max_grid": 2},
                       {"id_begin": 1000, "id_end": 1999, "award_type": 3, "max_grid": 2}]}


# Made-up stack sizes: item 1002 holds 10 to a slot, every other item has the default size.
STACK_TABLE = {"sizes": {"1002": 10}}


# Stands in for state_store: currencies, the bag, weapons, outfits and pictures.
class Store(support.ProfileStore):
    # A new account with one material.
    def reset(self):
        self.res, self.bag, self.weapons, self.outfits, self.pictures, self.seeded = {2: 5}, {1000: 3}, {}, [], [], None
        self.owned = set()    # the characters the account owns

    # Whether the account owns a character.
    def is_buddy_owned(self, account, character):
        return character in self.owned

    # Currencies.
    def get_res_amounts(self, account):
        return dict(self.res)

    # Changes a currency.
    def add_res_amount(self, account, item, count):
        self.res[item] = self.res.get(item, 0) + count

    # Bag entries, keyed by number like the real store.
    def get_bag_items(self, account):
        return {item: {"uuid": item + 1, "count": count} for item, count in self.bag.items()}

    # Adds to the bag.
    def add_bag_item(self, account, item, count):
        self.bag[item] = self.bag.get(item, 0) + count

    # Takes from the bag.
    def consume_bag_item(self, account, item, count):
        self.bag[item] -= count

    # Remembers the starting books asked for.
    def ensure_bag_items_seeded(self, account, items, count):
        self.seeded = (items, count)

    # Weapons.
    def list_instances(self, account):
        return dict(self.weapons)

    # Adds a weapon and returns its number.
    def add_instance(self, account, weapon, owner):
        uuid = len(self.weapons) + 1
        self.weapons[uuid] = (weapon, owner)
        return uuid

    # Adds an outfit.
    def add_owned_fashion(self, account, outfit):
        self.outfits.append(outfit)

    # Adds a picture; False if held.
    def add_extra_chartlet(self, account, picture):
        if picture in self.pictures:
            return False
        self.pictures.append(picture)
        return True


AVATAR_TABLE = {"avatars": {"5": 900, "6": 901}}    # made-up: avatar 5 shows character 900, avatar 6 shows character 901
PLACEHOLDER_TABLE = {"items": [1000, 1004, 1005, 1009]}    # made-up developer placeholder items (the game's real ones are these ids)
STORE = Store()    # the saved account
STORE.reset()
STUBS = {    # what the real modules are replaced with
    "gamedata": support.stub("gamedata", DATA_DIR="data", read_json=lambda path: STACK_TABLE if "stack" in path else BAG_TABLE,
                             table=lambda name: [5, 6], read_data_or_warn=lambda name, effect, **kwargs: (
                                 PLACEHOLDER_TABLE if name == "placeholder_items.json" else AVATAR_TABLE)),
    "state_store": STORE, "clock": support.stub("clock", time=lambda: 1000), "features.seer_level.seer": support.stub("seer", EXP_ITEM=1),
    "features.wardrobe.outfits": support.stub("outfits", is_outfit=lambda item: item == OUTFIT)}
MODULES = ["features.inventory." + name for name in ("data", "rules", "gate")]    # rebuilt around the stand-ins
support.forget(*MODULES)
inventory_gate = support.import_with("features.inventory.gate", STUBS)    # imports the rules and table
rules, data = inventory_gate.rules, inventory_gate.data    # the ones the gate uses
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

    # Shown currencies are overridden by saved ones; the Clarity bonus is added.
    def test_currencies(self):
        self.assertEqual(rules.currencies("a", 0), {4: 4999, 2: 5})
        self.assertEqual(rules.currencies("a", 10)[4], 5009)

    # Changed currencies use their id as the entry id; missing bag items are left out.
    def test_changed_entries(self):
        entries = rules.changed_entries("a", [2, 1000, 1001, 3], 5)
        self.assertEqual([(entry["id"], entry["uuid"], entry["count"]) for entry in entries],
                         [(2, 2, 5), (1000, 1001, 3), (3, 3, 0)])

    # Items the bags cannot hold go to the mail; weapons count one slot each.
    def test_overflow(self):
        fit, over = rules.split_overflow("a", [(OUTFIT, 1), (2, 5), (PICTURE, 1), (MARK, 2), (5000, 1), (1001, 0),
                                               (1001, 2)], WEAPONS, PICTURES)
        self.assertEqual((over, len(fit)), ([], 7))
        self.assertEqual(rules.split_overflow("a", [(WEAPON, 3)], WEAPONS, PICTURES), ([(WEAPON, 2)], [(WEAPON, 1)]))
        STORE.weapons = {1: 1, 2: 2}
        self.assertEqual(rules.split_overflow("a", [(WEAPON, 1)], WEAPONS, PICTURES), ([], [(WEAPON, 1)]))

    # More of an item the player already holds always fits, also with the bag full: it only fills the stack it has.
    # It was mailed instead, because the held item was looked up by text while the bag's keys are numbers.
    def test_held_item_stacks_in_a_full_bag(self):
        STORE.bag = {1000: 3, 1001: 1}
        self.assertEqual(rules.split_overflow("a", [(1000, 1)], WEAPONS, PICTURES), ([(1000, 1)], []))
        # A third kind has no slot left and is mailed.
        self.assertEqual(rules.split_overflow("a", [(1003, 1)], WEAPONS, PICTURES), ([], [(1003, 1)]))
        # Two entries of one new kind share the slot the first one takes.
        STORE.bag = {1000: 3}
        self.assertEqual(rules.split_overflow("a", [(1001, 1), (1001, 2)], WEAPONS, PICTURES), ([(1001, 1), (1001, 2)], []))

    # An item whose stack is small takes a new slot when its stack is full: 1002 holds 10 to a slot, with 2 slots free.
    def test_small_stacks_take_more_slots(self):
        STORE.bag = {1002: 8}
        # 2 more fill the stack it has. Of 22, 2 fill it and the one free slot takes 10 more; 10 are mailed.
        self.assertEqual(rules.split_overflow("a", [(1002, 2)], WEAPONS, PICTURES), ([(1002, 2)], []))
        self.assertEqual(rules.split_overflow("a", [(1002, 22)], WEAPONS, PICTURES), ([(1002, 12)], [(1002, 10)]))
        STORE.bag = {1002: 10, 1000: 1}    # one full stack and another material: the bag's 2 slots are used
        self.assertEqual(rules.split_overflow("a", [(1002, 1)], WEAPONS, PICTURES), ([], [(1002, 1)]))

    # An unreadable bag table limits nothing.
    def test_unreadable(self):
        broken = support.stub("gamedata", DATA_DIR="data", read_json=mock.Mock(side_effect=OSError("missing")),
                              table=lambda name: [], read_data_or_warn=lambda name, effect, **kwargs: None)
        name = "features.inventory.data"
        support.forget(name)
        empty = support.import_with(name, {"gamedata": broken})
        support.forget(name)
        self.assertEqual((empty.BAGS, empty.bag_for(WEAPON)), ([], None))


# The connection side.
class InventoryTest(unittest.TestCase):
    # A new account and an inventory whose services are recorded.
    def setUp(self):
        STORE.reset()
        self.player = Player()
        self.characters = {}    # character item -> what giving it returns, for the made-up character grant
        record = lambda what: lambda *args: self.player.push(what, args)
        self.give_character = lambda item: self.characters.get(item)
        self.inventory = inventory_gate.Inventory(self.player, inventory_gate.InventoryServices(
            weapon_catalog=WEAPONS, pictures=PICTURES, sync_seer=record("seer"), sync_spent=record("spent"),
            mail_overflow=record("mail"), grant_marks=record("marks"), push_weapons=record("weapons"),
            push_outfits=record("outfits"), push_achievements=record("achievements"), draw_characters=self.drawn,
            give_character=self.give_character, push_new_characters=record("new characters")))

    # The characters the made-up draws give; none, so every avatar is free unless a test says otherwise.
    drawn = frozenset()

    # An avatar of a character that draws give is only listed (and only usable) once the account owns that character;
    # avatars of other characters, or of none, are always there. Before, every account had every avatar.
    def test_avatars_follow_owned_characters(self):
        drawn = frozenset({900})
        self.assertEqual(rules.unlocked_avatars("a", drawn), [6])
        STORE.owned.add(900)
        self.assertEqual(rules.unlocked_avatars("a", drawn), [5, 6])
        STORE.owned.clear()
        self.inventory = inventory_gate.Inventory(self.player, self.inventory._services._replace(draw_characters=drawn))
        self.assertEqual((self.inventory.owns_avatar(5), self.inventory.owns_avatar(6)), (False, True))
        self.inventory.push_avatars()
        self.assertEqual([a["uuid"] for a in self.player.first("gs2c_bag_items")["item_list"]], [11000002])

    # The bag screen seeds the starting books and lists what is held, without the developer placeholder items
    # ("Don't put items in"), which new accounts used to be given and older ones still hold.
    def test_screens(self):
        STORE.bag = {1000: 3, 1001: 0, 1002: 2, 1009: 1}
        self.inventory.push_bag()
        self.assertEqual(STORE.seeded, ([1001, 1002, 1003, 1006, 1007, 1008], 30))
        self.assertEqual([entry["id"] for entry in self.player.first("gs2c_bag_items")["item_list"]], [1002])
        self.player.events.clear()
        self.inventory.push_avatars()
        self.assertEqual([a["uuid"] for a in self.player.first("gs2c_bag_items")["item_list"]], [11000001, 11000002])
        self.player.events.clear()
        self.inventory.push_currencies()
        self.assertEqual(self.player.sent(), ["gs2c_res_list", "seer"])

    # A picture frame picture that an older server left in a bag is not listed: the game has no item for it and its bag list fails.
    def test_picture_in_the_bag_is_not_listed(self):
        STORE.bag = {1002: 2, PICTURE: 1}
        self.inventory.push_bag()
        self.assertEqual([entry["id"] for entry in self.player.first("gs2c_bag_items")["item_list"]], [1002])

    # Single currency updates handle experience, Seal of Fate and the Clarity bonus.
    def test_currency_updates(self):
        self.inventory.push_currency(1)
        self.inventory.push_currency(28)
        self.inventory.clarity_bonus = 5
        self.inventory.push_currency(4)
        self.assertEqual(self.player.sent(),
                         ["seer", "spent", "gs2c_res_update", "seer", "gs2c_res_update", "seer"])
        updates = [detail["count"] for kind, detail in self.player.events if kind == "gs2c_res_update"]
        self.assertEqual(updates, [0, 5004])
        self.player.account_id = ""
        self.player.events.clear()
        self.inventory.push_currency(2)
        self.assertEqual(self.player.sent(), [])

    # Added Clarity adds up.
    def test_clarity_bonus(self):
        self.assertEqual((self.inventory.add_clarity_bonus(80), self.inventory.add_clarity_bonus(80)), (80, 160))

    # Item updates send nothing when nothing is listed or found.
    def test_item_updates(self):
        for items in ([], [1500]):
            self.inventory.push_changes(items)
        self.assertEqual(self.player.sent(), [])
        self.inventory.push_changes([1000])
        self.assertEqual(self.player.sent(), ["gs2c_items_update"])

    # A used-up bag entry is deleted on the game once; the game's full list leaves it in its other maps, and the level-up
    # screen then still counted the books. It is told again only after the item came back and ran out a second time.
    def test_used_up_entries_are_deleted(self):
        STORE.bag = {1002: 0, 1003: 4, 1000: 3}
        self.inventory.push_bag()
        deleted = lambda: [detail["uuid"] for kind, detail in self.player.events if kind == "gs2c_item_delete"]
        self.assertEqual(sorted(deleted()), [1001, 1003])    # the used-up 1002 and the placeholder 1000
        self.inventory.push_bag()
        self.inventory.push_changes([1002])
        self.assertEqual(len(deleted()), 2)
        self.assertEqual(self.player.first("gs2c_item_delete")["reason"], "item_used_up")
        STORE.bag[1002] = 2
        self.inventory.push_changes([1002])
        self.assertEqual(self.player.sent()[-1], "gs2c_items_update")
        STORE.bag[1002] = 0
        self.inventory.push_changes([1002, 1003])
        self.assertEqual((len(deleted()), self.player.sent()[-1]), (3, "gs2c_items_update"))    # 1003 still held

    # Every kind of reward is saved and its screens sent, in the game's order, with one reward window.
    def test_grant(self):
        given = self.inventory.grant([(OUTFIT, 1), (MARK, 2), (PICTURE, 1), (PICTURE, 1), (WEAPON, 2), (2, 10), (1001, 4),
                                      (3, 0)], source_system_id=7)
        self.assertEqual(len(given), 8)
        self.assertEqual((STORE.outfits, STORE.pictures, len(STORE.weapons)), ([OUTFIT], [PICTURE], 2))
        self.assertEqual(self.player.sent(), [
            "marks", "gs2c_res_list", "seer", "gs2c_res_update", "seer", "gs2c_bag_items", "gs2c_item_delete",
            "weapons", "outfits", "achievements", "gs2c_chartlet_update", "gs2c_award_record", "seer"])
        window = self.player.first("gs2c_award_record")
        self.assertEqual((window["source_system_id"], window["award_list"][-1]["uuid"]), (7, 2))

    # A character reward is given as a character (never kept in the bag): a new one sends the character screens and
    # avatars, a duplicate sends the bag and currencies for its form and marks.
    def test_grant_characters(self):
        self.characters = {1001900: (True, None), 1001901: (False, (20001, 1, 10))}
        self.inventory.grant([(1001900, 1)])
        self.assertEqual(self.player.sent(), ["weapons", "new characters", "gs2c_award_record", "seer"])
        self.player.events.clear()
        self.inventory.grant([(1001901, 2)])
        self.assertEqual(self.player.sent()[:3], ["gs2c_res_list", "seer", "gs2c_bag_items"])
        self.assertNotIn(1001901, STORE.bag)

    # A character an older server kept in the bag becomes a real character; the bag list no longer holds it.
    def test_bag_characters_are_converted(self):
        given = []
        self.characters = {1001900: (True, None)}
        self.give_character = lambda item: given.append(item) or self.characters.get(item)
        STORE.bag = {1000: 3, 1001900: 2}
        self.inventory = inventory_gate.Inventory(self.player, self.inventory._services._replace(give_character=self.give_character))
        self.inventory.push_bag()
        self.assertEqual((STORE.bag[1001900], given.count(1001900)), (0, 2))
        self.assertEqual([entry["id"] for entry in self.player.first("gs2c_bag_items")["item_list"] if entry["id"] > 1000000], [])
        self.assertIn("new characters", self.player.sent())

    # Quiet grants show no window; full bags mail the rest; empty grants do nothing.
    def test_grant_edges(self):
        STORE.weapons = {1: 1, 2: 2}
        self.assertEqual(self.inventory.grant([(WEAPON, 1)]), [])
        self.assertEqual(self.player.sent(), ["mail"])
        self.player.events.clear()
        self.inventory.grant([(1000, 1)], popup=False)
        self.assertNotIn("gs2c_award_record", self.player.sent())
        self.assertEqual(self.inventory.grant([]), [])
        self.player.account_id = ""
        self.assertEqual(self.inventory.grant([(2, 1)]), [(2, 1)])

    # Screens and reward windows log errors instead of raising.
    def test_errors(self):
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        self.inventory._services = self.inventory._services._replace(sync_seer=lambda: None, push_achievements=lambda c: None)
        for push in (self.inventory.push_bag, self.inventory.push_avatars, self.inventory.push_currencies):
            self.player.events.clear()
            push()
            self.assertIn("failed", self.player.events[-1][1])
        self.player.events.clear()
        self.inventory.push_currency(2)
        self.inventory.push_changes([1000])
        self.inventory._send_changes([], {"marks": [], "currency": False, "bag": False, "weapons": [], "outfits": [],
                                          "pictures": [PICTURE], "characters": False})
        self.inventory.grant([(1001, 1)])
        self.assertEqual(sum("failed" in text for _kind, text in self.player.events), 5)


if __name__ == "__main__":
    unittest.main()
