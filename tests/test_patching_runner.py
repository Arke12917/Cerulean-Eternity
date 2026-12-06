# Tests of the patch runner (patching/runner.py) and the isolation check (patching/verify.py).
# They use stand-in tools and made-up chunks.

import hashlib
import os
import tempfile
import unittest

import support  # noqa: F401  (puts the repository folders on the import path)
from patching import edits, runner, verify

# What a stand-in compile puts in front of the source.
# The stand-in decompile uses it to tell compiled chunks from the original ones.
MARK = b"BC:"


# Stands in for the three programs.
# A "compiled" chunk is the source with MARK in front, and its listing has one function per `function` line.
class FakeTools:
    # How many times each program ran, so a test can see the chunk was decompiled again for every patch.
    def __init__(self):
        self.decompiled = 0

    # The source of a chunk: a compiled one loses MARK, the original is its own source.
    def decompile(self, bytecode):
        self.decompiled += 1
        return self._source(bytecode)

    # The source inside a chunk, without counting it as a decompile.
    def _source(self, bytecode):
        return (bytecode[len(MARK):] if bytecode.startswith(MARK) else bytecode).decode()

    # The "compiled" chunk of a source.
    def compile(self, source, name="chunk.lua"):
        return MARK + source.encode()

    # The stand-in chunks are used as they are.
    def keep_original(self, old, base, mine):
        return mine

    # The stand-in chunks have no debug information to remove.
    def strip(self, bytecode):
        return bytecode

    # A listing that prints the main function and then each source function, from its `function` line on.
    # Each function header has a different address.
    def listing(self, bytecode):
        out = ["main <?:0,0> (1 instructions at 0x1)"]
        count = 0
        for line in self._source(bytecode).split("\n"):
            if line.startswith("function"):
                count += 1
                out.append(f"function <?:0,0> (1 instructions at 0x{count + 1:x})")
            if count and line:
                out.append(line)
        return "\n".join(out)


ORIGINAL = b"function a()\n  return 1\nend\nfunction b()\n  return 2\nend\n"
CHUNKS = [("one.lua", ORIGINAL), ("two.lua", b"x = 1\n")]


# A patch with one block and one hunk.
def make_patch(number, chunk, old, new, targets=edits.TARGETS, pack="luagame"):
    block = edits.ChunkEdit(chunk, targets, [edits.Hunk("h", [("-", old), ("+", new)])])
    return edits.PatchFile(number, f"patch {number}", pack, [], [block])


class RunnerTest(unittest.TestCase):
    # Patches are applied in the order given.
    # The second is applied to what the first left: it looks for the line the first wrote.
    def test_stack_in_order(self):
        tools = FakeTools()
        first = make_patch(1, "one.lua", "  return 1", "  return 10")
        second = make_patch(2, "one.lua", "  return 10", "  return 11")
        chunks, done = runner.apply_patches(CHUNKS, [first, second], "global", "luagame", tools)
        self.assertEqual(chunks[0][1], MARK + ORIGINAL.replace(b"return 1", b"return 11"))
        self.assertEqual([step.patch for step in done], [1, 2])
        self.assertEqual(tools.decompiled, 2)
        self.assertEqual(chunks[1], CHUNKS[1])

    # A patch that expects the result of a later one does not apply: order matters.
    def test_wrong_order_fails(self):
        first = make_patch(1, "one.lua", "  return 1", "  return 10")
        second = make_patch(2, "one.lua", "  return 10", "  return 11")
        with self.assertRaisesRegex(edits.EditError, "patch 2, chunk one.lua"):
            runner.apply_patches(CHUNKS, [second, first], "global", "luagame", FakeTools())

    # A block for other clients, and a patch for another pack, are skipped.
    def test_targets_and_packs(self):
        for_cn = make_patch(1, "one.lua", "  return 1", "  return 10", targets=("cn",))
        for_other_pack = make_patch(2, "one.lua", "  return 1", "  return 20", pack="luaconfig")
        chunks, done = runner.apply_patches(CHUNKS, [for_cn, for_other_pack], "global", "luagame", FakeTools())
        self.assertEqual((chunks, done), (CHUNKS, []))
        chunks, done = runner.apply_patches(CHUNKS, [for_cn], "cn", "luagame", FakeTools())
        self.assertEqual(len(done), 1)

    # What a step records: the new chunk's md5 in upper case, the hunks, and only the changed function in the comparison.
    def test_record(self):
        chunks, done = runner.apply_patches(CHUNKS, [make_patch(3, "one.lua", "  return 2", "  return 3")], "ios", "luagame", FakeTools())
        step = done[0]
        self.assertEqual(step.md5, hashlib.md5(chunks[0][1]).hexdigest().upper())
        self.assertEqual((step.patch, step.chunk, step.hunks), (3, "one.lua", 1))
        self.assertEqual((step.isolation.changed, step.isolation.new_total), ([2], 3))

    # A patch that removes a chunk takes it out of the pack and records that.
    def test_remove_chunk(self):
        patch = edits.PatchFile(5, "drop", "luagame", [], [edits.ChunkEdit("two.lua", edits.TARGETS, [], True)])
        chunks, done = runner.apply_patches(CHUNKS, [patch], "global", "luagame", FakeTools())
        self.assertEqual([name for name, _ in chunks], ["one.lua"])
        self.assertEqual((done[0].chunk, done[0].isolation), ("two.lua", None))

    # A patch for a chunk the pack does not have is refused with the patch's number.
    def test_missing_chunk(self):
        with self.assertRaisesRegex(edits.EditError, "patch 4: the pack has no chunk 'gone.lua'"):
            runner.apply_patches(CHUNKS, [make_patch(4, "gone.lua", "a", "b")], "global", "luagame", FakeTools())


class NewChunkTest(unittest.TestCase):
    # A new-chunk block adds the chunk compiled from its source, at the end of the pack, and a second one of the same name is refused.
    def test_new_chunk(self):
        block = edits.ChunkEdit("new.lua", edits.TARGETS, [edits.Hunk("source", [("+", "x = 5"), ("+", "return x")])], new=True)
        patch = edits.PatchFile(1, "add", "luagame", [], [block])
        chunks, done = runner.apply_patches(CHUNKS, [patch], "global", "luagame", FakeTools())
        self.assertEqual(chunks[-1], ("new.lua", MARK + b"x = 5" + chr(10).encode() + b"return x"))
        self.assertEqual((done[0].chunk, done[0].isolation), ("new.lua", None))
        with self.assertRaisesRegex(edits.EditError, "already has a chunk"):
            runner.apply_patches(chunks, [patch], "global", "luagame", FakeTools())

    # A strip-names block decompiles the stripped chunk, so the stand-in strip is seen to run once.
    def test_strip_names(self):
        tools = FakeTools()
        calls = []
        tools.strip = lambda body: calls.append(1) or body
        block = edits.ChunkEdit("one.lua", edits.TARGETS, [edits.Hunk("h", [("-", "  return 1"), ("+", "  return 9")])], stripped=True)
        runner.apply_patches(CHUNKS, [edits.PatchFile(1, "t", "luagame", [], [block])], "global", "luagame", tools)
        self.assertGreaterEqual(len(calls), 1)


class FixesTest(unittest.TestCase):
    # The fixes file of a folder gives its hunks by chunk name, and a folder without one gives none.
    def test_load_fixes(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(runner.load_fixes(folder), {})
            with open(os.path.join(folder, runner.FIXES_FILE), "w", encoding="utf-8") as handle:
                handle.write("patch: 0\nchunk: one.lua\n@@ a\n-  return 1\n+  return 7\n")
            fixes = runner.load_fixes(folder)
            self.assertEqual(list(fixes), ["one.lua"])
            self.assertEqual(len(fixes["one.lua"]), 1)

    # A fix changes the source a patch is written against, but only for the chunk it names.
    def test_decompile_applies_fixes(self):
        fixes = {"one.lua": [edits.Hunk("a", [("-", "  return 1"), ("+", "  return 7")])]}
        self.assertIn("return 7", runner.decompile(FakeTools(), ORIGINAL, "one.lua", fixes))
        self.assertIn("return 1", runner.decompile(FakeTools(), ORIGINAL, "two.lua", fixes))

    # A patch is applied to the fixed source, so it can name the lines a fix wrote.
    def test_patch_sees_fixed_source(self):
        fixes = {"one.lua": [edits.Hunk("a", [("-", "  return 1"), ("+", "  return 7")])]}
        patch = make_patch(1, "one.lua", "  return 7", "  return 8")
        chunks, _done = runner.apply_patches(CHUNKS, [patch], "global", "luagame", FakeTools(), fixes)
        self.assertIn(b"return 8", chunks[0][1])


class FolderTest(unittest.TestCase):
    # Edit files are read from a folder in the order of their numbers, whatever their names, and other files are ignored.
    def test_load_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            for name, number in (("b_second.luapatch", 2), ("a_third.luapatch", 3), ("c_first.luapatch", 1)):
                with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
                    handle.write(f"patch: {number}\nchunk: c.lua\n@@ h\n-a\n+b\n")
            with open(os.path.join(folder, "notes.txt"), "w", encoding="utf-8") as handle:
                handle.write("not a patch")
            self.assertEqual([patch.number for patch in runner.load_folder(folder)], [1, 2, 3])

    # Two files with one number, and a file with a mistake in it, are refused with the file's name.
    def test_load_folder_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("a.luapatch", "b.luapatch"):
                with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
                    handle.write("patch: 1\nchunk: c.lua\n@@ h\n-a\n")
            with self.assertRaisesRegex(edits.EditError, "b.luapatch: the patch number 1 is used twice"):
                runner.load_folder(folder)
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "bad.luapatch"), "w", encoding="utf-8") as handle:
                handle.write("title: no number\n")
            with self.assertRaisesRegex(edits.EditError, "bad.luapatch"):
                runner.load_folder(folder)


class VerifyTest(unittest.TestCase):
    # Listings that differ only in their addresses are the same, and a changed function is found by its position.
    def test_compare(self):
        old = "main <?:0,0> (1 instructions at 0x10)\n  LOADK\nfunction <?:0,0> (2 instructions at 0x20)\n  RETURN\nfunction <?:0,0> (2 instructions at 0x30)\n  CALL\n"
        new = old.replace("0x10", "0x99").replace("  CALL", "  TAILCALL")
        result = verify.compare(old, new)
        self.assertEqual((result.changed, result.old_total, result.new_total, result.aligned()), ([2], 3, 3, True))
        self.assertEqual(verify.compare(old, old.replace("0x20", "0x21")).changed, [])

    # An address printed anywhere in a function's listing (a CLOSURE comment, the constants line) does not count as a change.
    def test_addresses_everywhere(self):
        old = "main <?:0,0> (2 instructions at 0xaaa)\n  CLOSURE 0 0 ; 0xbbb\nconstants (0) for 0xaaa:\nfunction <?:1,3> (1 instructions at 0xbbb)\nupvalues (0) for 0xbbb:\n"
        new = old.replace("0xaaa", "0x111").replace("0xbbb", "0x222")
        self.assertEqual(verify.compare(old, new).changed, [])

    # A patch that adds lines to one function moves the line range in the header of every function after it.
    # That is not a change of those functions.
    def test_line_ranges_do_not_count(self):
        old = "main <?:0,0> (1 instructions at 0x1)\nfunction <?:1,3> (2 instructions at 0x2)\n  RETURN\nfunction <?:5,9> (2 instructions at 0x3)\n  CALL\n"
        new = "main <?:0,0> (1 instructions at 0x1)\nfunction <?:1,9> (4 instructions at 0x2)\n  RETURN\n  RETURN\nfunction <?:11,15> (2 instructions at 0x3)\n  CALL\n"
        self.assertEqual(verify.compare(old, new).changed, [1])

    # A function added by a patch is a changed position, and the result says the positions no longer line up.
    def test_added_function(self):
        old = "main <?:0,0> (1 instructions at 0x1)\nfunction <?:0,0> (1 instructions at 0x2)\n"
        new = old + "function <?:0,0> (1 instructions at 0x3)\n"
        result = verify.compare(old, new)
        self.assertEqual((result.changed, result.aligned()), ([2], False))


if __name__ == "__main__":
    unittest.main()
