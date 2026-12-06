# Tests of the wardrobe (features/wardrobe), with made-up outfit and picture tables.

import contextlib
import io
import os
import unittest
from unittest import mock

import support
from core.router import Request, Router

# The made-up data files, by name.
TABLES = {
    "equip_fashion.json": {
        "11": {"sub_type": 1, "buddy_id": 7}, "12": {"sub_type": 2, "buddy_id": 8},
        "13": {"sub_type": 2, "buddy_id": 9, "is_hide": True}, "_note": {}, "14": {"sub_type": "x"}},
    "chartlet_ids.json": {"entries": [
        {"id": 100, "node_id": 5, "wired": True}, {"id": 101, "node_id": 6, "wired": True},
        {"id": 200, "node_id": None, "wired": False}]},
}
ROSTER = [    # character 7 has an extra outfit, 71; character 8 has only its default
    {"id": 7, "fashion_id": 70, "all_fashions": [70, 71]},
    {"id": 8, "fashion_id": 80},
]
CATALOG = {row["id"]: row for row in ROSTER}    # the same characters by id


# One made-up data file.
def read(path):
    return TABLES[os.path.basename(path)]


# Stands in for state_store: what is owned, worn, hung and placed.
class Store(support.ProfileStore):
    # A new account that has character 7.
    def reset(self):
        self.characters = [7]
        self.worn, self.weapons, self.scene, self.frames = {}, {}, 0, []
        self.owned, self.finished, self.extra, self.profile = [], [], [], {}

    # Whether the account has a character.
    def is_buddy_owned(self, account, character):
        return character in self.characters

    # The account's characters.
    def list_owned_buddy_ids(self, account):
        return list(self.characters)

    # Saves a worn character outfit.
    def set_worn_fashion(self, account, character, outfit):
        self.worn[character] = outfit

    # Worn weapon outfits by weapon kind.
    def get_worn_weapon_fashions(self, account):
        return dict(self.weapons)

    # Saves a worn weapon outfit.
    def set_worn_weapon_fashion(self, account, kind, skin):
        self.weapons[kind] = skin

    # The account's saved values.
    def load_profile(self, account):
        return {**self.profile, "owned_fashion_ids": list(self.owned)}

    # Saves account values.
    def update_profile(self, account, **values):
        self.profile.update(values)

    # Outfits bought or earned.
    def get_owned_fashion_ids(self, account):
        return list(self.owned)

    # The worn hub background.
    def get_worn_scene_fashion(self, account):
        return self.scene

    # Saves the hub background.
    def set_worn_scene_fashion(self, account, background):
        self.scene = background

    # Where the pictures hang.
    def get_chartlet_frames(self, account):
        return list(self.frames)

    # Saves where the pictures hang.
    def set_chartlet_frames(self, account, frames):
        self.frames = list(frames)

    # Finished story stages.
    def get_finished_node_ids(self, account):
        return list(self.finished)

    # Pictures given by rewards.
    def get_extra_chartlets(self, account):
        return list(self.extra)


STORE = Store()    # the saved account
STORE.reset()
# Stands in for the outfit ownership module: outfits are 70-99 (character), 11-19 (weapon) and 500 (background).
OUTFITS = support.stub(
    "outfits", is_outfit=lambda item: item == 500 or 11 <= item <= 19 or 70 <= item <= 99,
    kind=lambda item: "scene" if item == 500 else "weapon" if item < 20 else "buddy",
    buddy_outfits=lambda profile, row: [row["fashion_id"]] + [
        outfit for outfit in row.get("all_fashions", [])
        if outfit != row["fashion_id"] and outfit in profile["owned_fashion_ids"]],
    owns_weapon_skin=lambda profile, skin: skin in profile["owned_fashion_ids"])
OUTFITS.owned_by_account = lambda account, row: OUTFITS.buddy_outfits(STORE.load_profile(account), row)
OUTFITS.worn_by_account = lambda account, row: (
    STORE.worn.get(row["id"]) if STORE.worn.get(row["id"]) in OUTFITS.owned_by_account(account, row)
    else row["fashion_id"])
STUBS = {    # what the real modules are replaced with
    "gamedata": support.stub("gamedata", DATA_DIR="data", read_json=read), "state_store": STORE, "features.wardrobe.outfits": OUTFITS}
MODULES = ["features.wardrobe." + name for name in ("data", "rules", "gate")]    # rebuilt around the stand-ins
support.forget(*MODULES)
wardrobe_gate = support.import_with("features.wardrobe.gate", STUBS)    # imports the rules and tables
rules, data = wardrobe_gate.rules, wardrobe_gate.rules.data    # the ones the gate uses
support.forget(*MODULES)    # others must not find these


# The tables and rules.
class RulesTest(unittest.TestCase):
    # A new account.
    def setUp(self):
        STORE.reset()

    # Hidden weapon outfits are kept but not shown for their character; unreadable rows are skipped.
    def test_tables(self):
        self.assertEqual(sorted(data.WEAPON_SKINS), [11, 12, 13])
        self.assertEqual(data.SKIN_BY_CHARACTER, {7: {"id": 11, "sub_type": 1}, 8: {"id": 12, "sub_type": 2}})
        self.assertEqual((data.PICTURE_STAGES, data.UNLINKED_PICTURES, data.ALL_PICTURES),
                         ({100: 5, 101: 6}, {200}, {100, 101, 200}))

    # An owned character lists its default and owned outfits; an unowned one only the bought ones.
    def test_character_outfits(self):
        self.assertEqual(rules.outfit_entry("a", CATALOG, 7),
                         {"id": 7, "fashions": [{"id": 70, "is_read": True}], "wearing_id": 70})
        self.assertIsNone(rules.outfit_entry("a", CATALOG, 8))
        self.assertIsNone(rules.outfit_entry("a", CATALOG, 99))
        STORE.characters, STORE.owned = [], [71]
        self.assertEqual(rules.outfit_entry("a", CATALOG, 7), {"id": 7, "fashions": [{"id": 71, "is_read": True}]})
        STORE.worn = {7: 71}
        self.assertEqual(rules.outfit_entry("a", CATALOG, 7)["wearing_id"], 71)
        self.assertEqual((rules.worn_outfit("a", CATALOG, 7), rules.worn_outfit("a", CATALOG, 99)), (71, 0))

    # A weapon outfit shows only while it is the character's listed one, worn and owned.
    def test_weapon_outfits(self):
        self.assertFalse(rules.wear_weapon_skin("a", 11, True))
        self.assertFalse(rules.wear_weapon_skin("a", 99, False))
        self.assertTrue(rules.wear_weapon_skin("a", 11, False))
        STORE.owned = [11, 13]
        self.assertEqual(rules.worn_weapon_skin("a", 7), 0)
        self.assertTrue(rules.wear_weapon_skin("a", 11, True))
        self.assertEqual((rules.worn_weapon_skin("a", 7), rules.worn_weapon_skin("a", 99)), (11, 0))
        self.assertEqual(rules.weapon_skin_entries("a"), [{"id": 11, "is_wear": True}])
        STORE.owned = []
        self.assertEqual(rules.worn_weapon_skin("a", 7), 0)

    # Owned items of every kind count; anything that is not an outfit does not.
    def test_all_owned(self):
        STORE.owned = [11, 500]
        self.assertTrue(rules.all_owned("a", ROSTER, [70, 11, 500]))
        for items in ([], [70, 71], [70, 3]):
            self.assertFalse(rules.all_owned("a", ROSTER, items), items)

    # Backgrounds must be owned to show as worn; pictures come from finished stages and rewards.
    def test_hub_items(self):
        with mock.patch.object(data, "HUB_BACKGROUNDS", (500,)):
            STORE.scene = 500
            self.assertEqual(rules.backgrounds("a"), ([], 0))
            STORE.owned = [500]
            self.assertEqual(rules.backgrounds("a"), ([500], 500))
        STORE.finished, STORE.extra = [5], [200, 100]
        self.assertEqual(rules.owned_pictures("a"), [100, 200])

    # Sent fields replace saved ones; a pinned record sent as 0 or empty is removed.
    def test_hub_character(self):
        self.assertEqual(rules.hub_character("a"), data.DEFAULT_HUB_CHARACTER)
        rules.save_hub_character("a", {"buddy_id": 8, "px": 0, "py": None, "infiniter_id": 3, "boss_fight_id": 4})
        saved = rules.save_hub_character("a", {"boss_fight_id": 0, "infiniter_id": None})
        self.assertEqual(saved, {"buddy_id": 8, "px": 0})
        self.assertEqual(rules.hub_character("a"), {**data.DEFAULT_HUB_CHARACTER, "buddy_id": 8, "px": 0})

    # Missing tables leave the lists empty with warnings.
    def test_unreadable(self):
        broken = support.stub("gamedata", DATA_DIR="data", read_json=mock.Mock(side_effect=OSError("missing")))
        support.forget(*MODULES)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            empty = support.import_with("features.wardrobe.data", {**STUBS, "gamedata": broken})
        support.forget(*MODULES)
        self.assertEqual((empty.WEAPON_SKINS, empty.SKIN_BY_CHARACTER, empty.ALL_PICTURES), ({}, {}, set()))
        self.assertEqual(output.getvalue().count("WARNING"), 2)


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


# The messages and pushes.
class MessagesTest(unittest.TestCase):
    # A new account and a connection with the wardrobe.
    def setUp(self):
        STORE.reset()
        self.player, self.router = Player(), Router()
        self.wardrobe = wardrobe_gate.Wardrobe(self.player, CATALOG, ROSTER)
        self.wardrobe.register(self.router)

    # Sends one request and returns what was sent for it.
    def ask(self, name, body=None):
        self.player.events.clear()
        self.assertTrue(self.router.dispatch(Request(name, 1, 1, body if body is not None else {})))
        return self.player.sent()

    # An accepted outfit sends the character's outfits after the answer; a refused one only answers.
    def test_outfit(self):
        STORE.owned = [71]
        sent = self.ask("c2gs_change_buddy_fashion", {"buddy_id": 7, "id": 71})
        self.assertEqual(sent, ["reply", "gs2c_buddy_fashion_info"])
        self.assertEqual((self.player.first("reply"), STORE.worn), ({"errcode": 0}, {7: 71}))
        for body in ({"buddy_id": 7, "id": 99}, {"buddy_id": 99, "id": 71}, {}):
            self.assertEqual(self.ask("c2gs_change_buddy_fashion", body), ["reply"], body)
            self.assertEqual(self.player.first("reply"), {"errcode": wardrobe_gate.REFUSED})
        with mock.patch.object(STORE, "set_worn_fashion", side_effect=RuntimeError("broken")):
            self.assertEqual(self.ask("c2gs_change_buddy_fashion", {"buddy_id": 7, "id": 71}), ["reply"])
        self.assertEqual(self.player.first("reply"), {"errcode": wardrobe_gate.REFUSED})
        with mock.patch.object(self.wardrobe, "push_character_outfit", side_effect=RuntimeError("broken")):
            self.assertEqual(self.ask("c2gs_change_buddy_fashion", {"buddy_id": 7, "id": 71}), ["reply"])

    # A weapon outfit change is echoed; taking off nothing is refused.
    def test_weapon_outfit(self):
        STORE.owned = [11]
        sent = self.ask("c2gs_change_equip_fashion", {"id": 11, "is_wear": True})
        self.assertEqual(sent, ["reply", "gs2c_equip_fashion_update"])
        self.assertEqual(self.player.first("gs2c_equip_fashion_update"), {"equip_fashion": {"id": 11, "is_wear": True}})
        self.assertEqual(self.ask("c2gs_change_equip_fashion", {"id": 12, "is_wear": True}), ["reply"])
        self.assertEqual(self.player.first("reply"), {"errcode": wardrobe_gate.REFUSED})
        with mock.patch.object(STORE, "set_worn_weapon_fashion", side_effect=RuntimeError("broken")):
            self.assertEqual(self.ask("c2gs_change_equip_fashion", {"id": 11, "is_wear": True}), ["reply"])
        with mock.patch.object(rules, "wear_weapon_skin", return_value=True):
            self.assertEqual(self.ask("c2gs_change_equip_fashion", {}), ["reply"])
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        self.assertEqual(self.ask("c2gs_change_equip_fashion", {"id": 11}), ["reply"])

    # The other screens always answer "success", even after a failure; pictures are echoed first.
    def test_other_screens(self):
        self.assertEqual(self.ask("c2gs_set_buddy_spine_info", {"buddy_spine_info": {"px": 5}}), ["reply"])
        STORE.owned = [500]
        with mock.patch.object(data, "HUB_BACKGROUNDS", (500, 501)):
            self.assertEqual(self.ask("c2gs_main_scene_wear_fashion", {"fashion_id": 500}), ["reply"])
            self.assertEqual(self.ask("c2gs_main_scene_wear_fashion", {}), ["reply"])
            self.assertEqual(STORE.scene, 500)
            # A background the account does not own is not saved, and the real list is sent again.
            self.assertEqual(self.ask("c2gs_main_scene_wear_fashion", {"fashion_id": 501}),
                             ["gs2c_main_scene_fashion_list", "reply"])
            self.assertEqual(STORE.scene, 500)
        STORE.extra = [100]    # a picture given by a reward
        # Only owned pictures are kept: 100 is owned, 999 is not.
        self.assertEqual(self.ask("c2gs_chartlet_up", {"chartlet_frames": [{"id": 100, "frame_id": 1}, {"id": 999, "frame_id": 2}]}),
                         ["gs2c_chartlet_frame_update", "reply"])
        self.assertEqual(STORE.frames, [{"id": 100, "frame_id": 1}])
        for name in ("c2gs_read_buddy_fashion", "c2gs_batch_read_buddy_fashion", "c2gs_main_scene_fashion_click_red"):
            self.assertEqual(self.ask(name), ["reply"])
        for name, method, body in (("c2gs_set_buddy_spine_info", "update_profile", {}),
                                   ("c2gs_main_scene_wear_fashion", "set_worn_scene_fashion", {"fashion_id": 1}),
                                   ("c2gs_chartlet_up", "set_chartlet_frames", {})):
            with mock.patch.object(STORE, method, side_effect=RuntimeError("broken")),                     mock.patch.object(rules, "backgrounds", return_value=([1], 0)):    # background 1 is owned here
                self.assertEqual(self.ask(name, body), ["reply"], name)
            self.assertEqual(self.player.first("reply"), {"errcode": 0})

    # New outfits send their characters, then the weapon and background lists.
    def test_new_outfits(self):
        STORE.owned = [71, 11, 500]
        self.wardrobe.push_new_outfits([71, 11, 500])
        self.assertEqual(self.player.sent(),
                         ["gs2c_buddy_fashion_info", "gs2c_equip_fashion_list", "gs2c_main_scene_fashion_list"])
        self.player.events.clear()
        STORE.characters = []
        self.wardrobe.push_new_outfits([80])
        self.assertEqual(self.player.sent(), [])
        with mock.patch.object(self.wardrobe, "push_character_outfit", side_effect=RuntimeError("broken")):
            self.wardrobe.push_new_outfits([71])
        self.assertIn("failed", self.player.events[-1][1])

    # The login lists, in the game's layout; each logs instead of raising.
    def test_login_lists(self):
        STORE.finished, STORE.owned = [5], [71]
        pushes = (self.wardrobe.push_character_outfits, self.wardrobe.push_weapon_skins,
                  self.wardrobe.push_backgrounds, self.wardrobe.push_hub_character, self.wardrobe.push_pictures)
        for push in pushes:
            push()
        self.assertEqual(len(self.player.sent()), 5)
        self.assertEqual([entry["id"] for entry in self.player.first("gs2c_buddy_fashion_list")["buddy_fashions"]], [7])
        self.assertEqual(self.player.first("gs2c_chartlet_list"), {"chartlets": [100], "chartlet_frames": []})
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        self.player.events.clear()
        for push in pushes:
            push()
        self.assertEqual(sum("failed" in text for _kind, text in self.player.events), 5)

    # Other features ask the wardrobe about the connection's account.
    def test_questions(self):
        self.assertEqual(self.wardrobe.worn(7), 70)
        self.assertTrue(self.wardrobe.all_owned([70]))
        self.assertEqual(self.wardrobe.owned_pictures(), [])


if __name__ == "__main__":
    unittest.main()
