# Tests of the player card (features/player_card), with made-up title and card tables.

import unittest
from unittest import mock

import support
from core.router import Request, Router

# Titles and cards of the made-up tables; the account owns all of them but the last of each.
TITLES = [910000, 910001, 910002]
CARDS = [940000, 941001, 941002]    # three of each are enough to have one the account does not own
# Stands in for the achievement module: it owns everything except the last title and card.
ACHIEVEMENTS = support.stub("features.achievements.rules", load=lambda account: {}, owned_titles=lambda state, every: every[:-1],
                            owned_cards=lambda state, every: every[:-1])
GAMEDATA = support.stub("gamedata", table=lambda name: TITLES if name == "title_ids" else CARDS)    # the two tables
STORE = support.ProfileStore()    # stands in for the saved accounts
# The real rules and gate side, each given the stand-ins it imports.
support.forget("features.achievements.rules", "features.player_card.rules")    # so the stand-in above is the one imported
rules = support.import_with("features.player_card.rules", {"features.achievements.rules": ACHIEVEMENTS, "gamedata": GAMEDATA})    # real rules
FLUSHES = mock.Mock()    # stands in for the account store, which renaming writes to disk at once
card_gate = support.import_with("features.player_card.gate", {    # tested with the rules
    "state_store": STORE, "account_store": support.stub("account_store", get_store=lambda: FLUSHES)})


# The rules of the card.
class RulesTest(unittest.TestCase):
    # 29 February counts, impossible dates do not.
    def test_birthdays(self):
        for date in ((2, 29), (1, 1), (12, 31)):
            self.assertTrue(rules.is_valid_birthday(*date))
        for date in ((2, 30), (0, 1), (13, 1), (4, 31), (5, 0)):
            self.assertFalse(rules.is_valid_birthday(*date))

    # The list always covers the drawn slots, grows for higher ones, and never changes the one passed in.
    def test_support_slots(self):
        original = [5]
        self.assertEqual(rules.with_assist(original, 2, 9), [5, 9, 0])
        self.assertEqual(rules.with_assist([], 5, 9), [0, 0, 0, 0, 9])
        self.assertEqual(rules.with_assist([1, 2, 3, 4], 1, 0), [0, 2, 3, 4])
        self.assertEqual(original, [5])

    # New accounts wear the plain title; a saved title the player does not own shows as none.
    def test_title_list(self):
        body, worn = rules.title_list([910000, 910001], {})
        self.assertEqual((worn, [entry["status"] for entry in body["titles"]]), (910001, [0, 1]))
        self.assertEqual(rules.title_list([910000], {"worn_title": 910002})[1], rules.NO_TITLE)

    # A card that is no longer owned falls back to the first owned one.
    def test_business_card_in_use(self):
        self.assertEqual(rules.business_cards([1, 2], {"using_card": 2})["using"], 2)
        self.assertEqual(rules.business_cards([1, 2], {"using_card": 9})["using"], 1)
        self.assertEqual(rules.business_cards([], {"using_card": 9})["using"], rules.NO_CARD)

    # A player who set nothing still gets a main-screen character and a full set of support slots.
    def test_a_new_account(self):
        info = rules.player_info({})
        self.assertEqual((info["board_id"], info["birth_month"], info["quotation"]), (rules.DEFAULT_BOARD_BUDDY, 0, ""))
        self.assertEqual(rules.shown_characters({})["assist_buddy_list"], [0, 0, 0])


# A stand-in connection that records what the card does, in order.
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


# The messages, with a stand-in connection.
LOCKED_AVATAR = 9    # an avatar the made-up account has not unlocked; every other avatar is open to it


class PlayerCardTest(unittest.TestCase):
    # A fresh card with its messages registered, and a record of the calls into other features.
    def setUp(self):
        STORE.profiles.clear()
        self.player, self.router, self.calls = Player(), Router(), []
        card = card_gate.PlayerCard(self.player, lambda ids: self.calls.append(("achievements", ids)),
                                    lambda: self.calls.append(("birthday", len(self.player.events))),
                                    lambda avatar: avatar != LOCKED_AVATAR)
        card.register(self.router)
        self.card = card

    # Sends one request and returns its answer.
    def ask(self, name, **body):
        self.assertTrue(self.router.dispatch(Request(name, 1, 1, body)))
        return next(detail for kind, detail in reversed(self.player.events) if kind == "reply")

    # What the account has saved.
    def saved(self):
        return STORE.load_profile("a")

    # Each choice is saved, and the answer is always "success".
    def test_choices_are_saved(self):
        for name, body, field, value in (
                ("c2gs_set_face_id", {"face_id": 5}, "face_id", 5), ("c2gs_appoint_show_buddy", {}, "appoint_buddy_list", []),
                ("c2gs_set_quotation", {"quotation": ""}, "quotation", ""), ("c2gs_set_board_id", {"id": 7}, "board_id", 7),
                ("c2gs_title_wear", {"title_id": 910000}, "worn_title", 910000), ("c2gs_title_take_off", {}, "worn_title", 0),
                ("c2gs_business_card_wear", {"business_card": 941001}, "using_card", 941001)):
            self.assertEqual(self.ask(name, **body), {"errcode": 0})
            self.assertEqual(self.saved()[field], value, name)

    # Empty or unowned choices change nothing, yet still answer "success".
    def test_refused_choices_are_not_saved(self):
        for name, body in (("c2gs_set_face_id", {}), ("c2gs_set_face_id", {"face_id": LOCKED_AVATAR}), ("c2gs_set_board_id", {"id": 0}), ("c2gs_title_wear", {"title_id": 910002}),
                           ("c2gs_title_wear", {}), ("c2gs_business_card_wear", {"business_card": 941002}),
                           ("c2gs_set_assist_buddy", {"index": 0, "buddy_id": 1})):
            self.assertEqual(self.ask(name, **body), {"errcode": 0})
        self.assertEqual(self.saved(), {})
        self.assertEqual(self.calls, [])

    # A support slot also re-checks its achievement.
    def test_support_slot(self):
        self.ask("c2gs_set_assist_buddy", index=2, buddy_id=9)
        self.assertEqual(self.saved()["assist_buddy_list"], [0, 9, 0])
        self.assertEqual(self.calls, [("achievements", {rules.ASSIST_ACHIEVEMENT})])

    # The birthday mail is checked only after a valid date was answered.
    def test_birthday(self):
        self.assertEqual(self.ask("c2gs_set_birthday", birth_month=2, birth_day=30), {"errcode": rules.INVALID_BIRTHDAY})
        self.assertEqual(self.calls, [])
        self.assertEqual(self.ask("c2gs_set_birthday", birth_month=3, birth_day=4), {"errcode": 0})
        self.assertEqual(self.calls[0][0], "birthday")
        self.assertIn(("reply", {"errcode": 0}), self.player.events[:self.calls[0][1]])

    # A failing save still answers; a failing title list does not; failing login messages are only logged.
    def test_failures_are_logged(self):
        with mock.patch.object(STORE, "update_profile", side_effect=RuntimeError("broken")):
            self.assertEqual(self.ask("c2gs_set_face_id", face_id=1), {"errcode": 0})
        answered = len([1 for kind, _detail in self.player.events if kind == "reply"])
        with mock.patch.object(STORE, "load_profile", side_effect=RuntimeError("broken")):
            self.router.dispatch(Request("c2gs_title_list", 1, 1, {}))
            self.card.push_player_info()
            self.card.push_shown_characters()
            self.card.push_business_cards()
        self.assertEqual(len([1 for kind, _detail in self.player.events if kind == "reply"]), answered)
        self.assertFalse([kind for kind, _detail in self.player.events if kind.startswith("gs2c_")])

    # The login messages carry the saved card.
    def test_login_messages(self):
        self.card.push_player_info()
        self.card.push_shown_characters()
        self.card.push_business_cards()
        self.assertEqual([kind for kind, _detail in self.player.events if kind.startswith("gs2c_")],
                         ["gs2c_player_info", "gs2c_buddy_show_info", "gs2c_business_cards"])



# Renaming.
class RenameTest(unittest.TestCase):
    # A new account and its card.
    def setUp(self):
        STORE.profiles = {}
        FLUSHES.reset_mock()
        self.player = support.RecordingPlayer()
        self.card = card_gate.PlayerCard(self.player, lambda conditions: None, lambda: None, lambda avatar: True)

    # Names are tidied; empty, too long and control character names are refused.
    def test_names(self):
        self.assertEqual(rules.tidy_name("  New   Name "), "New Name")
        self.assertEqual(rules.tidy_name(None), "")
        for name, valid in (("a", True), ("x" * 24, True), ("x" * 25, False), ("", False), ("bad", False)):
            self.assertEqual(rules.is_valid_name(name), valid, repr(name))

    # Only the profile screen's rename is counted; both are written to disk at once.
    def test_rename(self):
        self.card._on_rename(mock.Mock(body={"new_name": " Greg "}))
        self.card._on_story_rename(mock.Mock(body={"new_name": " Seer  One "}))
        self.assertEqual(STORE.profiles["a"], {"nickname": "Seer One", "rename_cnt": 1})
        replies = [detail for kind, detail in self.player.events if kind == "reply"]
        self.assertEqual(replies, [{"errcode": 0}, {"errcode": 0, "new_name": "Seer One"}])
        self.assertEqual(FLUSHES.flush_now.call_count, 2)

    # A refused name saves nothing; the story's answer still carries the tidied text.
    def test_refused(self):
        self.card._on_rename(mock.Mock(body={}))
        self.card._on_story_rename(mock.Mock(body={"new_name": "  " + "x" * 25}))
        replies = [detail for kind, detail in self.player.events if kind == "reply"]
        self.assertEqual(replies, [{"errcode": 1}, {"errcode": 1, "new_name": "x" * 25}])
        self.assertEqual((STORE.profiles, FLUSHES.flush_now.call_count), ({}, 0))


if __name__ == "__main__":
    unittest.main()
