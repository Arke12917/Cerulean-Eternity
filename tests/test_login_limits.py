# Tests of the login limits: the lock after wrong passwords and the accounts each address may make (features/login/throttle.py, admission.py).

import os
import tempfile
import unittest
from unittest import mock

import support

PUBLIC = "52.56.233.31"    # a public address: the limits apply to it
OTHER = "8.8.4.4"    # another public address
AUTH = mock.Mock(ERR_BAD_PASSWORD=90002)    # stands in for gate/account_auth.py
STORE = mock.Mock()    # stands in for the account store
ACCOUNTS = support.stub("account_store", get_store=lambda: STORE, valid_name=lambda name: True, MAX_ONLINE=30,
                        AccountLimitReached=Exception, AccountMissing=Exception)
STUBS = {"account_auth": AUTH, "account_store": ACCOUNTS}
MODULES = ["features.login." + name for name in ("rules", "admission", "throttle", "data")]
support.forget(*MODULES)
admission = support.import_with("features.login.admission", STUBS)    # imports the login rules and the throttle
throttle = admission.throttle
rules = admission.rules
support.forget(*MODULES)


# The wrong-password counter.
class LockoutTrackerTest(unittest.TestCase):
    # The failure that reaches the limit locks the key for the window; the lock then ends.
    def test_lock_and_expiry(self):
        tracker = throttle.LockoutTracker(5, 600.0)
        for second in range(4):
            tracker.record_failure("k", 100.0 + second)
            self.assertEqual(tracker.remaining("k", 100.0 + second), 0)
        tracker.record_failure("k", 104.0)
        self.assertEqual(tracker.remaining("k", 104.0), 600.0)
        self.assertEqual(tracker.remaining("k", 404.0), 300.0)
        self.assertEqual(tracker.remaining("k", 704.1), 0)

    # Failures further apart than the window do not add up.
    def test_old_failures_expire(self):
        tracker = throttle.LockoutTracker(3, 600.0)
        tracker.record_failure("k", 0.0)
        tracker.record_failure("k", 1.0)
        tracker.record_failure("k", 700.0)
        self.assertEqual(tracker.remaining("k", 700.0), 0)

    # A right password forgets the failures so far; other keys are not touched.
    def test_clear_and_other_keys(self):
        tracker = throttle.LockoutTracker(2, 600.0)
        tracker.record_failure("a", 0.0)
        tracker.clear("a")
        tracker.record_failure("a", 1.0)
        self.assertEqual(tracker.remaining("a", 1.0), 0)
        tracker.record_failure("a", 2.0)
        self.assertGreater(tracker.remaining("a", 2.0), 0)
        self.assertEqual(tracker.remaining("b", 2.0), 0)


# The record of accounts per address.
class AddressAccountsTest(unittest.TestCase):
    # An address has room until it made its limit, and the record survives a restart (a new object on the same file).
    def test_limit_and_persistence(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.json")
            first = throttle.AddressAccounts(path, 2)
            self.assertTrue(first.has_room("k"))
            first.record("k", "one")
            first.record("k", "two")
            self.assertFalse(first.has_room("k"))
            self.assertTrue(first.has_room("other"))
            self.assertFalse(throttle.AddressAccounts(path, 2).has_room("k"))


# The checks the login makes with them.
class AdmissionLimitsTest(unittest.TestCase):
    # Fresh counters and a store without accounts, with its files in a scratch folder.
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        STORE.reset_mock(return_value=True, side_effect=True)
        STORE.exists.return_value, STORE.base = False, self.folder.name
        throttle.LOCKS = throttle.LockoutTracker(throttle.data.MAX_FAILED_LOGINS, throttle.data.LOCKOUT_SECONDS)
        throttle._ADDRESS_ACCOUNTS = None
        self.lines = []

    # Wrong passwords of the same account lock it, from any address; the lock names error 90009 and ends after ten minutes.
    def test_account_lock(self):
        with mock.patch.object(admission.time, "monotonic", return_value=1000.0):
            for _ in range(5):
                self.assertEqual(admission.check_lockout("a", PUBLIC, (), self.lines.append), 0)
                admission.note_login_result("a", PUBLIC, (), AUTH.ERR_BAD_PASSWORD)
            self.assertEqual(admission.check_lockout("a", OTHER, (), self.lines.append), rules.LOGIN_LOCKED)
        with mock.patch.object(admission.time, "monotonic", return_value=1000.0 + throttle.data.LOCKOUT_SECONDS + 1):
            self.assertEqual(admission.check_lockout("a", OTHER, (), self.lines.append), 0)

    # Wrong passwords from one address lock every account at that address, but not other addresses.
    def test_address_lock(self):
        with mock.patch.object(admission.time, "monotonic", return_value=1000.0):
            for number in range(5):
                admission.note_login_result("victim%d" % number, PUBLIC, (), AUTH.ERR_BAD_PASSWORD)
            self.assertEqual(admission.check_lockout("fresh", PUBLIC, (), self.lines.append), rules.LOGIN_LOCKED)
            self.assertEqual(admission.check_lockout("fresh", OTHER, (), self.lines.append), 0)

    # A right password in between clears the account's count, so the lock needs five wrong ones in a row.
    # The address count is not cleared (an attacker could log into an account of their own between guesses), so a private address stands in here.
    def test_success_resets_the_account(self):
        with mock.patch.object(admission.time, "monotonic", return_value=1000.0):
            for _ in range(4):
                admission.note_login_result("a", "192.168.0.7", (), AUTH.ERR_BAD_PASSWORD)
            admission.note_login_result("a", "192.168.0.7", (), 0)
            admission.note_login_result("a", "192.168.0.7", (), AUTH.ERR_BAD_PASSWORD)
            self.assertEqual(admission.check_lockout("a", "192.168.0.7", (), self.lines.append), 0)

    # Other refusals (a bad name, a full server) do not count as wrong passwords.
    def test_other_errors_do_not_count(self):
        with mock.patch.object(admission.time, "monotonic", return_value=1000.0):
            for _ in range(10):
                admission.note_login_result("a", PUBLIC, (), rules.INVALID_NAME)
            self.assertEqual(admission.check_lockout("a", PUBLIC, (), self.lines.append), 0)

    # A listed address is never locked by its own wrong passwords (the account still is), and private addresses are never locked.
    def test_unlimited_addresses(self):
        with mock.patch.object(admission.time, "monotonic", return_value=1000.0):
            for number in range(6):
                admission.note_login_result("who%d" % number, PUBLIC, {PUBLIC}, AUTH.ERR_BAD_PASSWORD)
                admission.note_login_result("lan%d" % number, "192.168.0.7", (), AUTH.ERR_BAD_PASSWORD)
            self.assertEqual(admission.check_lockout("fresh", PUBLIC, {PUBLIC}, self.lines.append), 0)
            self.assertEqual(admission.check_lockout("fresh", "192.168.0.7", (), self.lines.append), 0)

    # An address may make five accounts; the sixth is refused with 90010, for good; accounts that exist are not counted.
    def test_accounts_per_address(self):
        for number in range(5):
            self.assertEqual(admission.check_address_accounts("n%d" % number, PUBLIC, (), self.lines.append), 0)
            admission.note_new_account("n%d" % number, PUBLIC, ())
        self.assertEqual(admission.check_address_accounts("n5", PUBLIC, (), self.lines.append), rules.ADDRESS_ACCOUNT_LIMIT)
        self.assertEqual(admission.check_address_accounts("n5", OTHER, (), self.lines.append), 0)
        STORE.exists.return_value = True
        self.assertEqual(admission.check_address_accounts("n0", PUBLIC, (), self.lines.append), 0)

    # Listed and private addresses make as many accounts as they like and are not recorded.
    def test_unlimited_accounts(self):
        for number in range(8):
            admission.note_new_account("l%d" % number, PUBLIC, {PUBLIC})
            admission.note_new_account("p%d" % number, "192.168.0.7", ())
            self.assertEqual(admission.check_address_accounts("x", PUBLIC, {PUBLIC}, self.lines.append), 0)
            self.assertEqual(admission.check_address_accounts("x", "192.168.0.7", (), self.lines.append), 0)
        self.assertFalse(os.path.exists(os.path.join(self.folder.name, throttle.data.ADDRESS_ACCOUNTS_FILE)))


if __name__ == "__main__":
    unittest.main()
