# Tests of the native library edit files (patching/nativepatch.py), on small made-up byte strings.

import unittest

import support  # noqa: F401  (puts the repository folders on the import path)
from patching import edits, nativepatch


class NativeTest(unittest.TestCase):
    # `make` finds each run of different bytes, joining runs that are close, and `apply` turns the old bytes into the new.
    def test_make_and_apply(self):
        old = bytes(range(64))
        new = bytearray(old)
        new[10:14] = b"\xaa\xbb\xcc\xdd"
        new[40] = 0
        changes = nativepatch.make(old, bytes(new))
        self.assertEqual([c.offset for c in changes], [10, 40])
        self.assertEqual(nativepatch.apply(old, changes), bytes(new))

    # A place whose bytes are not the expected ones stops the patch.
    def test_apply_refuses_other_build(self):
        change = nativepatch.Change(2, b"\x01\x02", b"\x00\x00")
        with self.assertRaisesRegex(edits.EditError, "expects"):
            nativepatch.apply(b"\x00" * 8, [change])

    # A file is written and read back the same; lengths that differ and a file without blocks are refused.
    def test_render_parse(self):
        patch = nativepatch.NativePatch(3, "t", ["why"], [nativepatch.LibraryEdit("lib/x.so", ("global",), [nativepatch.Change(0x10, b"\x01\x02", b"\x03\x04", "note")])])
        self.assertEqual(nativepatch.parse(nativepatch.render(patch)), patch)
        with self.assertRaises(edits.EditError):
            nativepatch.parse("patch: 1\nfile: a.so\nat 0x1 0102 -> 03\n")
        with self.assertRaises(edits.EditError):
            nativepatch.parse("title: x\n")


if __name__ == "__main__":
    unittest.main()
