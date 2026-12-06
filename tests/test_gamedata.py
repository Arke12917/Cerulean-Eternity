# Tests of reading the game's data files (gate/gamedata): the one reader that warns instead of failing.

import io
import os
import unittest
from contextlib import redirect_stdout
from unittest import mock

import support  # noqa: F401 - sets the import paths
import gamedata


# The tests of the reader that gives None and a warning when a file cannot be read.
class ReadDataOrWarnTest(unittest.TestCase):
    # A file that reads gives its contents, and nothing is printed.
    def test_reads_the_file(self):
        out = io.StringIO()
        with mock.patch.object(gamedata, "read_json", return_value={"a": 1}) as read, redirect_stdout(out):
            self.assertEqual(gamedata.read_data_or_warn("t.json", "the table is empty"), {"a": 1})
        read.assert_called_once_with(os.path.join(gamedata.DATA_DIR, "t.json"))
        self.assertEqual(out.getvalue(), "")

    # A file that cannot be read gives None and a warning with the tag, the path, the error and what stops working.
    def test_warns_when_it_cannot_read(self):
        out = io.StringIO()
        with mock.patch.object(gamedata, "read_json", side_effect=OSError("missing")), redirect_stdout(out):
            self.assertIsNone(gamedata.read_data_or_warn("t.json", "the table is empty"))
        path = os.path.join(gamedata.DATA_DIR, "t.json")
        self.assertEqual(out.getvalue(), f"[gate] WARNING: could not load {path}: missing; the table is empty\n")

    # The fight server gives its own tag, and the warning can be flushed at once.
    def test_tag_and_flush(self):
        with mock.patch.object(gamedata, "read_json", side_effect=ValueError("bad")), mock.patch("builtins.print") as printed:
            gamedata.read_data_or_warn("t.json", "no rooms", tag="[fs]", flush=True)
        self.assertTrue(printed.call_args.args[0].startswith("[fs] WARNING: could not load "))
        self.assertEqual(printed.call_args.kwargs, {"flush": True})


if __name__ == "__main__":
    unittest.main()
