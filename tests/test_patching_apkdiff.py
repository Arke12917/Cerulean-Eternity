# Tests of the app comparison files (patching/apkdiff.py), on text only: the decoding with aapt2 is not run.

import unittest

import support  # noqa: F401  (puts the repository folders on the import path)
from patching import apkdiff, edits


class ApkDiffTest(unittest.TestCase):
    # A file is written and read back the same, with every kind of line.
    def test_round_trip(self):
        patch = apkdiff.ApkDiff(1, "t", ["why"], ("cn",), ("a.b", "c.d"))
        patch.sections["manifest"].added = ["  E: uses-permission"]
        patch.sections["manifest"].removed = ["  A: old"]
        patch.sections["files"].changed = ["classes.dex"]
        self.assertEqual(apkdiff.parse(apkdiff.render(patch)), patch)

    # A file without a patch line, and a line under no section, are refused.
    def test_malformed(self):
        with self.assertRaises(edits.EditError):
            apkdiff.parse("title: x\n")
        with self.assertRaises(edits.EditError):
            apkdiff.parse("patch: 1\n+ stray\n")

    # The lines only one side has are found, and equal lines are not.
    def test_line_changes(self):
        added, removed = apkdiff._line_changes(["a", "b", "c"], ["a", "x", "c", "d"])
        self.assertEqual((added, removed), (["x", "d"], ["b"]))


if __name__ == "__main__":
    unittest.main()
