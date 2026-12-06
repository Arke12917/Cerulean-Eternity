# Tests of the edit files of client patches (patching/edits.py), with made-up Lua.

import unittest

import support  # noqa: F401  (puts the repository folders on the import path)
from patching import edits

# A small decompiled chunk: two functions, and one line that appears twice.
SOURCE = "\n".join([
    "local M = {}",
    "function M:open(id)",
    "  local n = 0",
    "  if id then",
    "    n = n + 1",
    "  end",
    "  return n",
    "end",
    "function M:close(id)",
    "  local n = 0",
    "  if id then",
    "    n = n - 1",
    "  end",
    "  return n",
    "end",
    "return M",
    "",
])

# An edit file with two chunk blocks, the second for one client only.
FILE = """# Counts up by two.
# Root cause: it counted by one.
patch: 7
title: count by two
chunk: first/chunk.lua
@@ open
   local n = 0
   if id then
-    n = n + 1
+    n = n + 2
   end
chunk: other/chunk.lua
targets: cn
@@ nothing
 a
-b
+c
"""


class ParseTest(unittest.TestCase):
    # The header, the comment, the clients and the hunks of a file are read; a block without `targets:` takes the patch's.
    def test_parse(self):
        patch = edits.parse(FILE)
        self.assertEqual((patch.number, patch.title, patch.pack), (7, "count by two", "luagame"))
        self.assertEqual(patch.comment, ["Counts up by two.", "Root cause: it counted by one."])
        first, second = patch.edits
        self.assertEqual((first.chunk, first.targets), ("first/chunk.lua", edits.TARGETS))
        self.assertEqual((second.chunk, second.targets), ("other/chunk.lua", ("cn",)))
        self.assertEqual(first.hunks[0].label, "open")
        self.assertEqual(first.hunks[0].old_lines()[2], "    n = n + 1")
        self.assertEqual(first.hunks[0].new_lines()[2], "    n = n + 2")

    # Writing a parsed file out and reading it again gives the same file.
    def test_render_round_trip(self):
        patch = edits.parse(FILE)
        self.assertEqual(edits.parse(edits.render(patch)), patch)

    # A truly empty line inside a hunk is a blank unchanged line, and the blank lines between blocks are not part of any hunk.
    def test_blank_lines(self):
        patch = edits.parse("patch: 1\nchunk: c\n@@ x\n a\n\n-b\n+d\n\n\nchunk: e\n@@ y\n-p\n+q\n")
        self.assertEqual(patch.edits[0].hunks[0].lines, [(" ", "a"), (" ", ""), ("-", "b"), ("+", "d")])
        self.assertEqual(len(patch.edits), 2)

    # A block can take a chunk out of the pack, and writing it out and reading it again keeps that; a block that does both that and edits is refused.
    def test_remove_chunk(self):
        patch = edits.parse("patch: 2\nchunk: gone.lua\nremove-chunk\n")
        self.assertTrue(patch.edits[0].remove)
        self.assertEqual(edits.parse(edits.render(patch)), patch)
        with self.assertRaises(edits.EditError):
            edits.parse("patch: 2\nchunk: gone.lua\nremove-chunk\n@@ h\n-a\n")

    # A block can add a chunk (one hunk of added lines) or ask for a read without local names, and both survive a round trip.
    def test_new_chunk_and_strip_names(self):
        text = "patch: 3\ntitle: t\nchunk: new.lua\nnew-chunk\n@@ source\n+local a = 1\n+return a\nchunk: old.lua\nstrip-names\n@@ h\n-x\n+y\n"
        parsed = edits.parse(text)
        self.assertEqual((parsed.edits[0].new, parsed.edits[0].stripped), (True, False))
        self.assertEqual((parsed.edits[1].new, parsed.edits[1].stripped), (False, True))
        self.assertEqual(edits.render(parsed), text)

    # A new chunk with a removed or unchanged line in it is refused, and so is one that is also read without names.
    def test_new_chunk_errors(self):
        with self.assertRaisesRegex(edits.EditError, "added lines only"):
            edits.parse("patch: 3\nchunk: n.lua\nnew-chunk\n@@ s\n+a\n-b\n")
        with self.assertRaisesRegex(edits.EditError, "nothing to decompile"):
            edits.parse("patch: 3\nchunk: n.lua\nnew-chunk\nstrip-names\n@@ s\n+a\n")

    # A file without a patch number, a hunk line without a mark, an unknown client and a block without a hunk are all refused.
    def test_malformed(self):
        for text in ("title: x\nchunk: c\n@@ h\n-a\n", "patch: 1\nchunk: c\n@@ h\nxa\n", "patch: 1\ntargets: pc\nchunk: c\n@@ h\n-a\n",
                     "patch: 1\nchunk: c\n", "patch: 1\n@@ h\n-a\n"):
            with self.assertRaises(edits.EditError, msg=text):
                edits.parse(text)


class ApplyTest(unittest.TestCase):
    # A hunk is found by its lines and replaces them wherever they are.
    # The other function, which has similar lines, is left alone.
    def test_apply(self):
        patch = edits.parse(FILE)
        hunk = patch.edits[0].hunks[0]
        result = edits.apply_hunks(SOURCE, [hunk])
        self.assertIn("    n = n + 2", result)
        self.assertIn("    n = n - 1", result)
        self.assertEqual(result.count("n = n + 1"), 0)

    # A hunk that matches in two places is refused, and so is one that matches nowhere, with a message that says which.
    def test_ambiguous_and_missing(self):
        both = edits.Hunk("close or open", [(" ", "  local n = 0"), (" ", "  if id then")])
        with self.assertRaisesRegex(edits.EditError, "2 places"):
            edits.apply_hunks(SOURCE, [both])
        gone = edits.Hunk("gone", [("-", "  local m = 0"), ("+", "  local m = 1")])
        with self.assertRaisesRegex(edits.EditError, "nowhere"):
            edits.apply_hunks(SOURCE, [gone])

    # Trailing white space does not stop a hunk from matching, but indentation does.
    def test_white_space(self):
        padded = SOURCE.replace("return M\n", "return M   \n")
        hunk = edits.Hunk("end", [("-", "return M"), ("+", "return nil")])
        self.assertIn("return nil", edits.apply_hunks(padded, [hunk]))
        with self.assertRaises(edits.EditError):
            edits.apply_hunks(SOURCE, [edits.Hunk("indent", [("-", "    local n = 0")])])

    # A fix is applied where it matches, skipped where it matches nowhere, and refused where it matches in two places.
    def test_fixes(self):
        fix = edits.Hunk("close", [("-", "    n = n - 1"), ("+", "    n = n - 5")])
        self.assertIn("n = n - 5", edits.apply_fixes(SOURCE, [fix]))
        gone = edits.Hunk("gone", [("-", "  local m = 0"), ("+", "  local m = 1")])
        self.assertEqual(edits.apply_fixes(SOURCE, [gone]), SOURCE)
        twice = edits.Hunk("twice", [("-", "  local n = 0")])
        with self.assertRaisesRegex(edits.EditError, "2 places"):
            edits.apply_fixes(SOURCE, [twice])

    # A hunk with only added lines has nothing to be placed by and is refused.
    def test_only_added_lines(self):
        with self.assertRaises(edits.EditError):
            edits.apply_hunks(SOURCE, [edits.Hunk("none", [("+", "x")])])


class MakeTest(unittest.TestCase):
    # The hunks made from an edited copy reproduce it exactly, carry the name of the function they are in, and are small.
    def test_make_reproduces(self):
        new = SOURCE.replace("n = n - 1", "n = n - 2")
        hunks = edits.make_hunks(SOURCE, new)
        self.assertEqual(edits.apply_hunks(SOURCE, hunks), new)
        self.assertEqual(len(hunks), 1)
        self.assertEqual(hunks[0].label, "M:close")
        self.assertEqual(sum(1 for mark, _ in hunks[0].lines if mark != " "), 2)

    # A change in a line that appears twice gets more unchanged lines around it, until it matches in one place only.
    def test_make_widens_context(self):
        new = SOURCE.replace("  local n = 0", "  local n = 5", 1)
        hunks = edits.make_hunks(SOURCE, new)
        self.assertEqual(edits.apply_hunks(SOURCE, hunks), new)
        self.assertGreater(len(hunks[0].lines), 2)

    # Two separate changes become two hunks, and an unchanged source gives none.
    def test_make_two_changes(self):
        new = SOURCE.replace("n = n - 1", "n = n - 2").replace("local M = {}", "local M = {x = 1}")
        hunks = edits.make_hunks(SOURCE, new)
        self.assertEqual(len(hunks), 2)
        self.assertEqual(edits.apply_hunks(SOURCE, hunks), new)
        self.assertEqual(edits.make_hunks(SOURCE, SOURCE), [])

    # A big data table, whose `},` lines repeat thousands of times, is diffed quickly and still reproduced exactly: a row changed, one
    # inserted, one removed.
    def test_make_big_table(self):
        rows = [f"  [{n}] = {{\n    id = {n},\n    name = \"row {n}\"\n  }}," for n in range(4000)]
        old = "return {\n" + "\n".join(rows) + "\n}\n"
        changed = list(rows)
        changed[10] = changed[10].replace("row 10", "renamed")
        del changed[2000]
        changed.insert(3000, "  [99999] = {\n    id = 99999\n  },")
        new = "return {\n" + "\n".join(changed) + "\n}\n"
        hunks = edits.make_hunks(old, new)
        self.assertEqual(len(hunks), 3)
        self.assertEqual(edits.apply_hunks(old, hunks), new)


if __name__ == "__main__":
    unittest.main()
