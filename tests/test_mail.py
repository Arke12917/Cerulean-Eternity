# Tests of the mailbox (features/mail), with made-up templates and storage.

import time
import unittest
from unittest import mock

import support
from core.router import Request, Router


# A made-up row of the mail table with what the rules read.
# The arguments are what tests vary: items, lifetime in seconds (0 = forever) and title.
def template(attachments=(), duration=0, title="Title"):
    texts = {"EN": "text"}
    return {"title": {"EN": title, "CN": "CN " + title}, "content": texts, "sender": texts, "honorific": texts, "face_id": 1,
            "duration": duration, "attachments": [list(item) for item in attachments]}


# A made-up mail table. 9 and 6 stand in for the real birthday and full-bag mails, so they are the numbers the code uses.
# 2 stands for any mail without items, and 50 for a mail that expires after 60 seconds.
DATA = {"birthday_template": 9, "templates": {"9": template([(100, 1)]), "6": template(), "2": template(), "50": template(duration=60)}}
STORE = support.ProfileStore()    # stands in for the saved accounts
rules = support.import_with("features.mail.rules", {"state_store": STORE}, DATA)    # the real mail rules, reading the made-up table
from features.mail.gate import Mailbox  # noqa: E402 - must come after the rules module has its made-up data

NOW = 1_800_000_000    # the moment the tests happen at (Unix seconds); any fixed time works


# A date in the form the birthday rules take; midday, so that no day boundary matters.
def day(year, month, day_of_month):
    return time.struct_time((year, month, day_of_month, 12, 0, 0, 0, 0, -1))


# features/mail/rules.py, with no server around it.
class RulesTest(unittest.TestCase):
    # Starts each test with no saved accounts, so that tests cannot affect each other.
    def setUp(self):
        STORE.profiles.clear()

    # Only on the day, once, and again the next year.
    def test_birthday_mail_once_a_year(self):
        self.assertIsNone(rules.send_birthday_if_due("a", NOW, day(2026, 11, 9)))
        STORE.update_profile("a", birth_month=11, birth_day=9)
        self.assertIsNone(rules.send_birthday_if_due("a", NOW, day(2026, 11, 8)))
        self.assertEqual(rules.send_birthday_if_due("a", NOW, day(2026, 11, 9))["uuid"], 1)
        self.assertIsNone(rules.send_birthday_if_due("a", NOW, day(2026, 11, 9)))
        self.assertEqual(rules.send_birthday_if_due("a", NOW, day(2027, 11, 9))["uuid"], 2)

    # A 29 February birthday must not be skipped in other years.
    def test_leap_day_birthday(self):
        self.assertTrue(rules.is_birthday(2, 29, day(2027, 2, 28)))
        self.assertFalse(rules.is_birthday(2, 29, day(2027, 3, 1)))
        self.assertTrue(rules.is_birthday(2, 29, day(2028, 2, 29)))
        self.assertFalse(rules.is_birthday(2, 29, day(2028, 2, 28)))
        self.assertFalse(rules.is_birthday(0, 0, day(2028, 2, 28)))

    # No way of reading or claiming a mail again may give its items twice.
    def test_items_are_given_once(self):
        rules.send_template("a", 9, NOW)
        rules.send_template("a", 6, NOW, attachments=[(7, 3)])
        self.assertEqual(rules.pending_attachments("a", 1, NOW), [(100, 1)])
        self.assertEqual(rules.read("a", 1, NOW), (rules.OK, [(100, 1)]))
        self.assertEqual(rules.read("a", 1, NOW), (rules.OK, []))
        self.assertEqual(rules.read("a", 99, NOW), (rules.NOT_FOUND, []))
        self.assertEqual(rules.claim_all("a", [1, 2, 2, 99], NOW), ([2], [(7, 3)]))
        self.assertEqual(rules.pending_attachments("a", 2, NOW), [])

    # "Claim all" must leave a text-only mail unread.
    def test_mails_without_items_are_not_claimed(self):
        rules.send_template("a", 2, NOW)
        self.assertEqual(rules.claim_all("a", [1], NOW), ([], []))
        self.assertFalse(rules.list_payload("a", NOW)["mail_list"][0]["read"])

    # "Delete read" removes only what the player has read and not starred.
    def test_delete_keeps_important_and_unread_mails(self):
        for _ in range(3):
            rules.send_template("a", 9, NOW)
        rules.read("a", 1, NOW)
        rules.read("a", 2, NOW)
        self.assertEqual(rules.toggle_important("a", 1, NOW), (rules.OK, True))
        self.assertEqual(rules.toggle_important("a", 99, NOW), (rules.NOT_FOUND, False))
        self.assertEqual(rules.delete_read("a", NOW), [2])
        self.assertEqual([mail["uuid"] for mail in rules.list_payload("a", NOW)["mail_list"]], [1, 3])

    # Checks the last second of a mail's life, and a template that does not exist.
    def test_expired_mail_disappears_and_unknown_templates_are_refused(self):
        rules.send_template("a", 50, NOW)
        self.assertEqual(len(rules.list_payload("a", NOW + 59)["mail_list"]), 1)
        self.assertEqual(rules.list_payload("a", NOW + 60)["mail_list"], [])
        self.assertIsNone(rules.send_template("a", 12345, NOW))

    # A language without its own text must still show the mail.
    def test_language_falls_back_to_english(self):
        mail = rules.send_template("a", 9, NOW)
        self.assertEqual(rules.render(mail, "CN")["title"], "CN Title")
        self.assertEqual(rules.render(mail, "JP")["title"], "Title")


# A stand-in connection that records what the mailbox does, in order.
class Player:
    account_id = "a"              # any logged-in account; the tests need only one
    client_channel = "global"     # the English game, the usual case

    # Starts with nothing recorded and room in the bag.
    def __init__(self):
        self.events = []          # what the mailbox did as (kind, detail), kept in order because order matters
        self.full = False         # True makes the bag refuse every item; off until a test needs a full bag

    # Records a log line.
    def log(self, text):
        self.events.append(("log", text))

    # Records a message sent to the game; the name is enough for these tests.
    def push(self, name, body):
        self.events.append(("push", name))

    # Records an answer with its contents, which tests check.
    def reply(self, request, body):
        self.events.append(("reply", body))

    # Records the items given.
    def grant(self, items):
        self.events.append(("grant", list(items)))

    # Stands in for the bag check: all of `items` fit, or none when `full`.
    def split(self, items):
        return ([], items) if self.full else (items, [])

    # What happened without the details, for checking order.
    def kinds(self):
        return [kind for kind, _detail in self.events]


# features/mail/gate.py, with a stand-in connection.
class MailboxTest(unittest.TestCase):
    # A fresh mailbox with its messages registered, set up as a connection does it.
    def setUp(self):
        STORE.profiles.clear()
        self.player = Player()
        self.mailbox = Mailbox(self.player, self.player.grant, self.player.split)
        self.router = Router()
        self.mailbox.register(self.router)

    # Sends the request `name` through the router and returns the answer, checking that the mailbox took it.
    def ask(self, name, **body):
        self.assertTrue(self.router.dispatch(Request(name, 1, 1, body)))
        return next(detail for kind, detail in reversed(self.player.events) if kind == "reply")

    # A birthday mail due while connected is announced with the notice; errors are only logged.
    def test_birthday_while_connected(self):
        with mock.patch.object(self.mailbox, "send_birthday_if_due", return_value=None):
            self.mailbox.announce_birthday_today()
        self.assertEqual([kind for kind, _detail in self.player.events if kind != "log"], [])
        with mock.patch.object(self.mailbox, "send_birthday_if_due", return_value="mail"), \
                mock.patch.object(self.mailbox, "announce", side_effect=KeyError("x")):
            self.mailbox.announce_birthday_today()
        self.assertTrue(any("gs2c_brith_day_notice" in str(detail) for _kind, detail in self.player.events))
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        self.mailbox.push_birthday_notice()
        self.assertIn("failed", self.player.events[-1][1])

    # The order of sends is part of how the server behaves.
    def test_the_answer_is_sent_before_the_items_are_given(self):
        rules.send_template("a", 9, NOW)
        self.assertEqual(self.ask("c2gs_mail_read", uuid=1), {"errcode": 0, "uuid": 1, "read": True})
        self.assertEqual(self.player.kinds(), ["reply", "grant", "log"])

    # Neither claim button may use up a mail whose items do not fit.
    # The answer is 1071 (BAG_NOT_ENOUGHT), the code the game shows "Insufficient backpack space" for.
    def test_a_full_bag_leaves_mails_unread(self):
        rules.send_template("a", 9, NOW)
        self.player.full = True
        self.assertEqual(self.ask("c2gs_mail_read", uuid=1), {"errcode": 1071, "uuid": 1, "read": False})
        self.assertEqual(self.ask("c2gs_mail_get_all", uuid_list=[1]), {"errcode": 0, "mail_got_list": []})
        self.assertNotIn("grant", self.player.kinds())

    # Claim all, star and delete, each answering in its own form.
    def test_other_requests(self):
        rules.send_template("a", 9, NOW)
        self.assertEqual(self.ask("c2gs_mail_get_all", uuid_list=[1]), {"errcode": 0, "mail_got_list": [1]})
        self.assertEqual(self.ask("c2gs_mail_important", uuid=1), {"errcode": 0, "uuid": 1, "important": True})
        self.assertEqual(self.ask("c2gs_mail_delete_read"), {"uuid_list": []})

    # Items that did not fit must end up in a mail.
    def test_overflow_is_mailed_and_announced(self):
        self.mailbox.send_overflow([(7, 3)])
        self.assertEqual(self.player.kinds(), ["push", "log"])
        self.assertEqual(rules.pending_attachments("a", 1, 2**31), [(7, 3)])

    # Every game version, and none yet, picks the right language.
    def test_only_the_chinese_game_gets_chinese_mail(self):
        for channel, language in (("cn", "CN"), ("global", "EN"), ("ios", "EN"), ("unknown", "EN"), (None, "EN")):
            self.player.client_channel = channel
            self.assertEqual(self.mailbox.language, language)

    # With an empty account name the mailbox must stay silent.
    def test_nothing_is_sent_without_an_account(self):
        self.player.account_id = ""
        self.mailbox.push_list()
        self.assertIsNone(self.mailbox.send_birthday_if_due())
        self.assertEqual(self.player.events, [])

    # The error handlers, which the live scenarios cannot trigger.
    def test_failures_are_logged_and_do_not_stop_the_connection(self):
        # Stands in for any step that raises.
        def broken(*_args):
            raise RuntimeError("broken")

        self.player.push = broken
        self.mailbox.push_list()
        self.mailbox.send_overflow([(7, 3)])
        STORE.profiles["a"] = {"birth_month": "not a number"}
        self.assertIsNone(self.mailbox.send_birthday_if_due())
        self.assertEqual(self.player.kinds(), ["log", "log", "log"])
        with self.assertRaises(RuntimeError):                       # the caller decides what a failed announcement means
            self.mailbox.announce({"uuid": 1, "template": 9, "create_time": NOW})


if __name__ == "__main__":
    unittest.main()
