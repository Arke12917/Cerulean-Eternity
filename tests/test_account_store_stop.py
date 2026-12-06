# Tests that stopping the account store waits for a write in progress (account_store.AccountStore.shutdown).

import json
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

import support  # noqa: F401  (puts the server code on the import path)
import account_store


# The made-up writes that wait before they write a profile, as a slow disk does; other files are written at once.
class SlowDisk:
    # `real` is the function that really writes a file; `delay` is how long a profile write waits first.
    def __init__(self, real, delay):
        self.real = real    # the function that really writes a file
        self.delay = delay    # seconds a profile write waits first
        self.started = threading.Event()    # set when the first profile write begins

    # Waits first when the file is a profile, then writes.
    def __call__(self, path, text, fsync=False):
        if os.sep + "profiles" + os.sep in path:
            self.started.set()
            time.sleep(self.delay)
        self.real(path, text, fsync)


# The tests of stopping the store.
class ShutdownTest(unittest.TestCase):
    # Makes a store in a new folder with one account whose profile changed and is not written yet.
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = account_store.AccountStore(base=folder.name, max_accounts=10, server_id=3)
        self.account = self.store.create("ann")
        self.account.profile["last_logout_time"] = 99
        self.store.mark("ann", "profile")
        self.profile_path = self.store._profile_path(self.account.uuid)

    # The profile as it is on disk.
    def saved_profile(self):
        with open(self.profile_path, encoding="utf-8") as handle:
            return json.load(handle)["profile"]

    # A stop while another thread is in the middle of writing a change keeps that change.
    # It used to end before the write finished.
    def test_stop_waits_for_a_write_in_progress(self):
        disk = SlowDisk(account_store._write_atomic, 0.4)
        with mock.patch.object(account_store, "_write_atomic", disk):
            writer = threading.Thread(target=self.store.flush_dirty)
            writer.start()
            self.assertTrue(disk.started.wait(5))
            self.store.shutdown()
            self.assertEqual(self.saved_profile().get("last_logout_time"), 99)
            writer.join()

    # A stop with the writer thread running writes what changed and ends the thread.
    def test_stop_writes_what_changed(self):
        self.store.start_flusher()
        self.account.profile["last_logout_time"] = 100
        self.store.mark("ann", "profile")
        self.store.shutdown()
        self.assertEqual(self.saved_profile().get("last_logout_time"), 100)
        self.assertFalse(self.store._thread.is_alive())
        self.assertFalse(os.path.exists(self.store.lock_path))

    # The changed mark of an index is taken off before its text is made, so a failed write leaves it marked.
    def test_failed_index_write_stays_marked(self):
        self.store._index_dirty = True
        with mock.patch.object(account_store, "_write_atomic", side_effect=OSError("full")):
            with self.assertRaises(OSError):
                self.store._persist_index()
        self.assertTrue(self.store._index_dirty)


if __name__ == "__main__":
    unittest.main()
