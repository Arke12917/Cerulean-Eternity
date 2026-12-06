# Tests of gate/saved_fields.py on a stand-in store (no game data needed):  python -m unittest discover tests

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "gate"))
import account_store  # noqa: E402
from saved_fields import SavedDict, SavedIds, SavedRecord  # noqa: E402


# Stands in for the store's view of all profiles, and counts the saves.
class Store(dict):
    saves = 0    # how many times the data was saved; starts at none so tests can count writes

    # The real view schedules a write to disk here; this one only counts it.
    def _commit(self):
        self.saves += 1


# Gives every test an empty stand-in store.
class SavedFieldTest(unittest.TestCase):
    # Swaps the stand-in in, and restores the real function afterwards so other tests are unaffected.
    def setUp(self):
        self.store = Store()
        original = account_store.profiles_view
        account_store.profiles_view = lambda: self.store
        self.addCleanup(setattr, account_store, "profiles_view", original)


# Saved lists of ids.
class SavedIdsTest(SavedFieldTest):
    # Looking up an account must never create one.
    def test_reading_a_missing_account_gives_empty_and_creates_nothing(self):
        ids = SavedIds("claimed")
        self.assertEqual(ids.listed("1"), [])
        self.assertEqual(ids.as_set("1"), set())
        self.assertEqual(self.store, {})

    # A repeated claim must not write again.
    def test_claim_stores_numbers_sorted_and_saves_only_new_ones(self):
        ids = SavedIds("claimed")
        ids.claim("1", "30")
        ids.claim(1, 4)
        ids.claim("1", 30)
        self.assertEqual(ids.listed("1"), [4, 30])
        self.assertEqual(self.store.saves, 2)

    # The ways mark() differs from claim().
    def test_mark_keeps_the_value_as_given_and_saves_every_time(self):
        ids = SavedIds("read")
        ids.mark("1", "b")
        ids.mark("1", "a")
        ids.mark("1", "a")
        self.assertEqual(ids.listed("1"), ["a", "b"])
        self.assertEqual(self.store.saves, 3)

    # Changing a result must not change the save.
    def test_the_returned_list_is_a_copy(self):
        ids = SavedIds("read")
        ids.mark("1", 5)
        ids.listed("1").append(6)
        self.assertEqual(ids.listed("1"), [5])


# Saved tables.
class SavedDictTest(SavedFieldTest):
    # Pins down which changes to a result reach the save.
    def test_copy_is_shallow(self):
        self.store["1"] = {"vars": {"a": {"n": 1}}}
        copy = SavedDict("vars").shallow_copy("1")
        copy["b"] = 2
        copy["a"]["n"] = 9
        self.assertEqual(self.store["1"]["vars"], {"a": {"n": 9}})


# Whole saved records.
class SavedRecordTest(SavedFieldTest):
    # A record changes only through replace().
    def test_copy_is_independent_and_replace_saves(self):
        record = SavedRecord("pass")
        self.assertEqual(record.deep_copy("1"), {})
        record.replace("1", {"levels": [1, 2]})
        copy = record.deep_copy("1")
        copy["levels"].append(3)
        self.assertEqual(record.deep_copy("1"), {"levels": [1, 2]})
        self.assertEqual(self.store.saves, 1)


if __name__ == "__main__":
    unittest.main()
