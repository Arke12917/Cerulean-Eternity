# Tests of logging in (features/login, gate/login_session.py), starting characters and the reset watch.

import unittest
from unittest import mock

import support

AUTH = mock.Mock(ERR_BAD_PASSWORD=90002)    # stands in for gate/account_auth.py


# The refusals the account store raises.
class Limit(Exception):
    pass


# An account listed without its files.
class Missing(Exception):
    pass


STORE = mock.Mock()    # stands in for the account store
# Stands in for gate/account_store.py.
ACCOUNTS = support.stub("account_store", get_store=lambda: STORE, valid_name=lambda name: "\x01" not in name,
                        MAX_ONLINE=2, AccountLimitReached=Limit, AccountMissing=Missing)


# Stands in for state_store: one-time grants and characters.
class State(support.ProfileStore):
    # Nothing granted or owned.
    def reset(self):
        self.profiles, self.granted, self.owned, self.weapons = {}, set(), set(), {}

    # Grants once per name.
    def grant_res_once(self, account, name, item, amount):
        fresh = name not in self.granted
        self.granted.add(name)
        return fresh

    # The owned characters.
    def list_owned_buddy_ids(self, account):
        return list(self.owned)

    # Whether a character is owned.
    def is_buddy_owned(self, account, character):
        return character in self.owned

    # Gives a character.
    def unlock_buddy_with_starter_weapon(self, account, character, weapon):
        self.owned.add(character)
        self.weapons[len(self.weapons) + 1] = {"weapon_id": weapon}

    # The weapons.
    def list_instances(self, account):
        return dict(self.weapons)

    # Adds a weapon.
    def add_instance(self, account, weapon, owner):
        self.weapons[len(self.weapons) + 1] = {"weapon_id": weapon}
        return len(self.weapons)


STATE = State()    # the saved account
STATE.reset()
CLOCK = [1000]     # the time, which tests move on
# What the real modules are replaced with.
STUBS = {"account_auth": AUTH, "account_store": ACCOUNTS, "state_store": STATE,
         "gamedata": support.stub("gamedata", table=lambda name: {21: [301, 302], 99: [303]}),
         "clock": support.stub("clock", time=lambda: CLOCK[0]),
         "features.inventory.data": support.stub("features.inventory.data", SEAL_OF_FATE=28),
         "features.multiverse.rules": support.stub("features.multiverse.rules", current_period=lambda now: now // 10),
         "features.roster.data": support.stub("features.roster.data", BACKPORTED={21, 22},
                                              STARTER_WEAPONS={1001001: 11, 1001015: 12, 21: 13},
                                              CHARACTERS=[{"id": 1001001}, {"id": 30}])}
# The modules under test, rebuilt around the stand-ins.
MODULES = ["features.login." + name for name in ("rules", "admission", "grants", "lists_gate")]
MODULES += ["features.roster.starters", "features.reset_watch.gate"]
STOOD_IN = [name for name in STUBS if name.startswith("features.")]    # the replaced feature modules
support.forget(*MODULES, *STOOD_IN)
admission = support.import_with("features.login.admission", STUBS)    # imports the login rules
grants = support.import_with("features.login.grants", STUBS)          # the one-time grants
lists_gate = support.import_with("features.login.lists_gate", STUBS)  # the login lists
starters = support.import_with("features.roster.starters", STUBS)     # starting characters
watch_module = support.import_with("features.reset_watch.gate", STUBS)    # the reset watch
rules = admission.rules    # the ones admission uses
support.forget(*MODULES, *STOOD_IN)


# What the login message says.
class RulesTest(unittest.TestCase):
    # Each build is recognised from its version or package.
    def test_channels(self):
        for version, package, channel in (("1 CNiOS", "", "ios"), ("1 GLiOS", "", "ios"),
                                          ("1 CNAndroid", "", "cn"), ("x", "com.blackbeacon.cn", "cn"),
                                          ("1 GLAndroid", "", "global"), ("x", "", "unknown")):
            self.assertEqual(rules.client_channel(version, package), channel, version)

    # The log never shows a whole password hash; refusals carry the error and address.
    def test_shape_and_refusal(self):
        self.assertIn("a hash", rules.password_shape("a" * 32))
        self.assertNotIn("a" * 32, rules.password_shape("a" * 32))
        self.assertIn("len=3", rules.password_shape("abc"))
        self.assertIn("len=None", rules.password_shape(None))
        body = rules.refusal(90004, "1.2.3.4")
        self.assertEqual((body["errcode"], body["ip"], body["server_dh_key"]), (90004, "1.2.3.4", ""))

    # A build whose files are of another patch set than the server names for it is refused; one it does not name is not checked.
    def test_res_version(self):
        stamps = {"global": "HY-1", "cn": "HY-2"}
        self.assertEqual(rules.res_version_error(stamps, "global", "HY-1"), 0)
        self.assertEqual(rules.res_version_error(stamps, "global", "2025/08/07 22:22:46"), 90008)
        self.assertEqual(rules.res_version_error(stamps, "cn", None), 90008)
        self.assertEqual(rules.res_version_error(stamps, "ios", "anything"), 0)
        self.assertEqual(rules.res_version_error({}, "global", "anything"), 0)


# Admitting accounts.
class AdmissionTest(unittest.TestCase):
    # A store with room and no accounts.
    def setUp(self):
        STORE.reset_mock(return_value=True, side_effect=True)
        STORE.exists.return_value, STORE.count.return_value, STORE.max_accounts = False, 0, 3
        AUTH.check_login.side_effect = None
        self.lines = []

    # New accounts need a usable name and room; existing ones pass.
    def test_name(self):
        self.assertEqual(admission.check_name("a", self.lines.append), 0)
        self.assertEqual(admission.check_name("a\x01", self.lines.append), 90006)
        STORE.count.return_value = 3
        self.assertEqual(admission.check_name("a", self.lines.append), 90004)
        STORE.exists.return_value = True
        self.assertEqual(admission.check_name("a\x01", self.lines.append), 0)

    # An unknown name is refused until the player confirmed a new account; an existing account never needs it.
    def test_new_account_confirmation(self):
        self.assertEqual(admission.check_new_account_confirmed("a", {}, self.lines.append), 90012)
        self.assertEqual(admission.check_new_account_confirmed("a", {"xign_cookie": "no"}, self.lines.append), 90012)
        self.assertEqual(admission.check_new_account_confirmed("a", {"xign_cookie": rules.CREATE_CONFIRMED}, self.lines.append), 0)
        STORE.exists.return_value = True
        self.assertEqual(admission.check_new_account_confirmed("a", {}, self.lines.append), 0)

    # The client opens its "create a new account?" question for the unknown-name refusal alone, so no other login refusal may share its number.
    def test_refusal_numbers_are_distinct(self):
        numbers = [rules.ACCOUNT_LIMIT_REACHED, rules.ACCOUNT_DATA_MISSING, rules.INVALID_NAME, rules.SERVER_BUSY, rules.FILES_OUT_OF_DATE,
                   rules.LOGIN_LOCKED, rules.ACCOUNT_NOT_FOUND, rules.ADDRESS_ACCOUNT_LIMIT]
        self.assertEqual(len(numbers), len(set(numbers)))
        self.assertEqual(rules.ADDRESS_ACCOUNT_LIMIT, 90010)

    # The password check's error is passed on; new passwords are noted.
    def test_password(self):
        AUTH.check_login.return_value = (True, 0, True)
        self.assertEqual(admission.check_password("a", "t", self.lines.append), 0)
        self.assertIn("password saved", self.lines[-1])
        for error, reason in ((90002, "wrong password"), (90003, "no password sent")):
            AUTH.check_login.return_value = (False, error, False)
            self.assertEqual(admission.check_password("a", None, self.lines.append), error)
            self.assertIn(reason, self.lines[-1])

    # The patch set check refuses from the build in the login message, and says why in the log.
    def test_res_version(self):
        body = {"client_version": "1.2.100.473 GLAndroid", "res_version": "old"}
        self.assertEqual(admission.check_res_version({}, body, self.lines.append), 0)
        self.assertEqual(admission.check_res_version({"global": "HY-1"}, body, self.lines.append), 90008)
        self.assertIn("global game files are 'old', the server expects 'HY-1'", self.lines[-1])
        self.assertEqual(admission.check_res_version({"global": "HY-1"}, dict(body, res_version="HY-1"), self.lines.append), 0)
        self.assertEqual(admission.check_res_version({"cn": "HY-1"}, body, self.lines.append), 0)

    # A full server refuses.
    def test_room(self):
        self.assertEqual(admission.check_room("a", 1, self.lines.append), 0)
        self.assertEqual(admission.check_room("a", 2, self.lines.append), 90007)

    # New accounts are created; a parallel creation is fine; limits and missing files refuse.
    def test_open(self):
        STORE.acquire.return_value = "account"
        self.assertEqual(admission.open_account("a", self.lines.append), (0, "account", True))
        STORE.create.side_effect = FileExistsError
        self.assertEqual(admission.open_account("a", self.lines.append), (0, "account", False))
        STORE.create.side_effect = Limit
        self.assertEqual(admission.open_account("a", self.lines.append), (90004, None, False))
        STORE.exists.return_value = True
        STORE.acquire.side_effect = Missing
        self.assertEqual(admission.open_account("a", self.lines.append), (90005, None, False))


# Grants, the lists and starting characters.
class ScreensAndStartersTest(unittest.TestCase):
    # Nothing granted or owned.
    def setUp(self):
        STATE.reset()
        self.player = support.RecordingPlayer()

    # Each gift is given once, sending the currencies after each.
    def test_grants(self):
        pushed = []
        grants.give_pending(self.player, lambda: pushed.append(True))
        grants.give_pending(self.player, lambda: pushed.append(True))
        self.assertEqual(len(pushed), len(grants.GIFTS))

    # Every step runs in order before the answer; the message is registered.
    def test_lists(self):
        order = []
        lists = lists_gate.LoginLists(self.player, lambda: [lambda: order.append(1), lambda: order.append(2)])
        lists._on_role_info(mock.Mock())
        self.assertEqual((order, self.player.sent()), ([1, 2], ["reply"]))
        router = mock.Mock()
        lists.register(router)
        self.assertEqual(router.add.call_args.args[0], "c2gs_roleinfo")

    # New accounts get the two starters; accounts with characters are left alone.
    def test_starters(self):
        starters.give_starters("a")
        self.assertEqual(STATE.owned, {1001001, 1001015})
        STATE.owned = {5}
        starters.give_starters("a")
        self.assertEqual(STATE.owned, {5})

    # Backported characters go only to test accounts, with their extra weapons once.
    def test_backported(self):
        starters.give_backported("a")
        self.assertEqual(STATE.owned, set())
        with mock.patch("builtins.print") as printed:
            starters.give_full_roster("a")
            starters.give_backported("a", force=True)
        self.assertEqual(STATE.owned, {1001001, 21})
        self.assertEqual(sorted(w["weapon_id"] for w in STATE.weapons.values()), [11, 13, 301, 302])
        self.assertTrue(any("no blue weapon" in str(call) for call in printed.call_args_list))


# The reset watch.
class ResetWatchTest(unittest.TestCase):
    # A watch whose refreshes are counted.
    def setUp(self):
        CLOCK[0] = 1000
        self.player = support.RecordingPlayer()
        self.refreshed = []
        self.connected = [True, False]
        self.watch = watch_module.ResetWatch(self.player, watch_module.WatchServices(
            connected=lambda: self.connected.pop(0), new_day=lambda: self.refreshed.append("day"),
            new_period=lambda: self.refreshed.append("period")))

    # Only changes refresh; a failed refresh counts as seen.
    def test_check(self):
        self.watch._seen = watch_module._marks()
        self.watch._check()
        self.assertEqual(self.refreshed, [])
        CLOCK[0] = 1000 + 86400
        self.watch._check()
        self.assertEqual(self.refreshed, ["day", "period"])
        self.watch._services = self.watch._services._replace(new_period=mock.Mock(side_effect=KeyError("x")))
        CLOCK[0] += 10
        with self.assertRaises(KeyError):
            self.watch._check()
        self.watch._check()
        self.assertEqual(self.refreshed, ["day", "period"])

    # One watch per logged-in connection, which stops when the player leaves and logs failures.
    def test_start(self):
        with mock.patch.object(watch_module.threading, "Thread") as thread:
            self.player.account_id = ""
            self.watch.start()
            self.player.account_id = "a"
            self.watch.start()
            self.watch.start()
        self.assertEqual(thread.call_count, 1)
        sleeps = []
        with mock.patch.object(watch_module, "clock", mock.Mock(sleep=sleeps.append, time=lambda: CLOCK[0])), \
                mock.patch.object(self.watch, "_check", side_effect=OSError("bad")):
            self.watch._watch()
        self.assertEqual(sleeps, [watch_module.CHECK_SECONDS])
        self.assertIn("reset watch failed", self.player.lines()[-1])


if __name__ == "__main__":
    unittest.main()
