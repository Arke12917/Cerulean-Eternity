# Tests of the smali edit files (patching/smalipatch.py), on a made-up class text, without baksmali or smali.

import unittest

import support  # noqa: F401  (puts the repository folders on the import path)
from patching import edits, smalipatch

CLASS = """.class public Lp/A;
.super Ljava/lang/Object;

.method public f(I)I
    .registers 3

    .line 1
    add-int/lit8 v0, p1, 0x1

    return v0
.end method

.method public g()V
    .registers 1

    return-void
.end method
"""
EDIT = smalipatch.MethodEdit("Lp/A;", ".method public f(I)I", [".registers 2", "", "const/4 v0, 0x0", "", "return v0"])


class SmaliTest(unittest.TestCase):
    # The named method gets the new body and the others are left alone.
    def test_replace(self):
        out = smalipatch.replace_method(CLASS, EDIT)
        self.assertIn("    const/4 v0, 0x0", out)
        self.assertNotIn("add-int/lit8", out)
        self.assertIn(".method public g()V\n    .registers 1\n\n    return-void\n.end method", out)

    # A method that is not there, and one that is there twice, are refused.
    def test_refused(self):
        with self.assertRaises(edits.EditError):
            smalipatch.replace_method(CLASS, smalipatch.MethodEdit("Lp/A;", ".method public h()V", []))
        with self.assertRaises(edits.EditError):
            smalipatch.replace_method(CLASS + CLASS, EDIT)

    # A file is written and read back the same.
    def test_render_parse(self):
        patch = smalipatch.SmaliPatch(5, "t", ["why"], [smalipatch.DexEdit("classes4.dex", ("global",), [EDIT])])
        self.assertEqual(smalipatch.parse(smalipatch.render(patch)), patch)
        with self.assertRaises(edits.EditError):
            smalipatch.parse("patch: 1\ndex: a.dex\nclass: Lp/A;\nmethod: .method f()V\n.registers 1\n")

    # An insert puts its lines after the one instruction, and only there; the instruction must be found exactly once.
    def test_insert(self):
        edit = smalipatch.MethodEdit("Lp/A;", ".method public f(I)I", ["invoke-static {p0}, Lq/B;->go()V"], "add-int/lit8 v0, p1, 0x1")
        out = smalipatch.replace_method(CLASS, edit)
        self.assertIn("add-int/lit8 v0, p1, 0x1\n\n    invoke-static {p0}, Lq/B;->go()V\n\n    return v0", out)
        patch = smalipatch.SmaliPatch(7, "t", [], [smalipatch.DexEdit("classes2.dex", ("global",), [edit])])
        self.assertEqual(smalipatch.parse(smalipatch.render(patch)), patch)
        with self.assertRaises(edits.EditError):
            smalipatch.replace_method(CLASS, smalipatch.MethodEdit("Lp/A;", ".method public f(I)I", ["x"], "nothing like this"))

    # The class path in the disassembled tree.
    def test_class_file(self):
        self.assertTrue(smalipatch.class_file("root", "Lp/q/A;").endswith("A.smali"))
        with self.assertRaises(edits.EditError):
            smalipatch.class_file("root", "p/A")


if __name__ == "__main__":
    unittest.main()
