# Tests of the edit files for AssetBundles (patching/bundleedit.py), on plain dictionaries and lists, with no bundle opened.

import os
import unittest

import support  # noqa: F401  (puts the repository folders on the import path)
from patching import bundleedit, edits

# A tree like a MonoBehaviour's: a list of pairs and a nested dictionary.
OLD = {"m_Name": "ResourceConfig", "ResMap": [{"first": "A", "second": "pa"}, {"first": "B", "second": "pb"}, {"first": "C", "second": "pc"}],
       "Urls": ["u1", "u2"], "Extra": {"n": 1}}


class PathTest(unittest.TestCase):
    # A path is names and indexes.
    def test_split(self):
        self.assertEqual(bundleedit.split_path("ResMap[8761].first"), ["ResMap", 8761, "first"])
        self.assertEqual(bundleedit.split_path("a"), ["a"])
        with self.assertRaises(edits.EditError):
            bundleedit.split_path("a..b[")


class OpsTest(unittest.TestCase):
    # The edits made from two trees, applied to the first, give the second.
    def test_make_and_apply(self):
        new = {"m_Name": "ResourceConfig", "ResMap": [{"first": "A", "second": "pa"}, {"first": "B2", "second": "pb"}, {"first": "X", "second": "px"},
                                                       {"first": "C", "second": "pc"}, {"first": "D", "second": "pd"}],
               "Urls": ["u1", "u3"], "Extra": {"n": 2, "m": 3}}
        import copy
        ops = bundleedit.make_ops(copy.deepcopy(OLD), new)
        self.assertEqual(bundleedit.apply_ops(copy.deepcopy(OLD), ops), new)

    # A list that loses an item and a dictionary that loses a key are edited by `-`.
    def test_delete(self):
        import copy
        new = {"m_Name": "ResourceConfig", "ResMap": [{"first": "A", "second": "pa"}, {"first": "C", "second": "pc"}], "Urls": ["u1", "u2"]}
        ops = bundleedit.make_ops(copy.deepcopy(OLD), new)
        self.assertTrue(any(op.mark == "-" for op in ops))
        self.assertEqual(bundleedit.apply_ops(copy.deepcopy(OLD), ops), new)

    # An edit that does not fit the tree is refused.
    def test_refused(self):
        with self.assertRaises(edits.EditError):
            bundleedit.apply_ops({"a": [1]}, [bundleedit.FieldOp("=", "a[3]", 1)])
        with self.assertRaises(edits.EditError):
            bundleedit.apply_ops({"a": 1}, [bundleedit.FieldOp("+", "a", 2)])
        with self.assertRaises(edits.EditError):
            bundleedit.apply_ops({"a": 1}, [bundleedit.FieldOp("-", "b")])

    # Bytes survive JSON.
    def test_bytes(self):
        self.assertEqual(bundleedit.from_json(bundleedit.to_json({"x": [b"\x01\xff"]})), {"x": [b"\x01\xff"]})

    # UnityPy reads a (name, number) pair as a tuple: a value inside it is set by rebuilding the tuple, and the other items stay as they are.
    def test_tuple_pair(self):
        tree = {"m_Floats": [("_Cutoff", 0.5), ("_Mode", 3.0)], "m_Name": "m"}
        done = bundleedit.apply_ops(tree, [bundleedit.FieldOp("=", "m_Floats[1][1]", 1.0)])
        self.assertEqual(done, {"m_Floats": [("_Cutoff", 0.5), ("_Mode", 1.0)], "m_Name": "m"})
        self.assertIsInstance(done["m_Floats"][1], tuple)


class FileTest(unittest.TestCase):
    # A file is written and read back the same, with a field edit and a text hunk.
    def test_round_trip(self):
        patch = bundleedit.BundlePatch(4, "add a model", ["Why: the model never loaded."], [
            bundleedit.BundleEdit("8a38.ab", ("global", "ios"), [
                bundleedit.ObjectEdit(7, "MonoBehaviour", "ResourceConfig", [bundleedit.FieldOp("+", "ResMap[2]", {"first": "X", "second": "px"}),
                                                                           bundleedit.FieldOp("-", "Urls[1]")]),
                bundleedit.ObjectEdit(9, "TextAsset", "story_en", [], [edits.Hunk("k", [(" ", "a"), ("-", "b"), ("+", "c")])])])])
        self.assertEqual(bundleedit.parse(bundleedit.render(patch)), patch)

    # A file without a patch line is refused.
    def test_malformed(self):
        with self.assertRaises(edits.EditError):
            bundleedit.parse("title: x\nbundle: a.ab\n")


class ShippedPatchTest(unittest.TestCase):
    # Every edit file in patches/assetbundle can be read, and its number is the one in its name.
    def test_files_parse(self):
        folder = os.path.join(support.ROOT, "patches", "assetbundle")
        names = sorted(name for name in os.listdir(folder) if name.endswith(bundleedit.EXTENSION))
        self.assertTrue(names)
        for name in names:
            with open(os.path.join(folder, name), encoding="utf-8") as handle:
                patch = bundleedit.parse(handle.read())
            self.assertEqual(patch.number, int(name.split("_")[0]), name)

    # The veil patch, on a material shaped like Black Florence's (an alpha-blended one with a property list of pairs), gives the cut-out set-up.
    def test_veil_cutout(self):
        folder = os.path.join(support.ROOT, "patches", "assetbundle")
        with open(os.path.join(folder, "005_florence_veil_cutout.abpatch"), encoding="utf-8") as handle:
            patch = bundleedit.parse(handle.read())
        self.assertEqual(patch.bundles[0].targets, ("global", "cn", "ios"))
        floats = [("_Prop%d" % index, 0.0) for index in range(117)]
        floats[19], floats[70], floats[91] = ("_DstBlend", 10.0), ("_Mode", 3.0), ("_SrcBlend", 5.0)
        material = {"m_Name": "H1001029body6", "m_ValidKeywords": ["_ALPHABLEND_ON", "_ALPHACLIP", "_BUMPMAP", "_SHADOW_RECEIVE"],
                    "m_CustomRenderQueue": 3000, "stringTagMap": [("QUEUE", "Geometry"), ("RenderType", "Transparent")],
                    "m_SavedProperties": {"m_Floats": floats}}
        done = bundleedit.apply_ops(material, patch.bundles[0].objects[0].ops)
        self.assertEqual(done["m_ValidKeywords"], ["_ALPHACLIP", "_BUMPMAP", "_SHADOW_RECEIVE"])
        self.assertEqual(done["m_CustomRenderQueue"], 2450)
        self.assertEqual(done["stringTagMap"][1], ("RenderType", "TransparentCutout"))
        got = dict(done["m_SavedProperties"]["m_Floats"])
        self.assertEqual((got["_Mode"], got["_SrcBlend"], got["_DstBlend"]), (1.0, 1.0, 0.0))


class TextEditTest(unittest.TestCase):
    # The four text edits are written and read back the same, with the base hash and the line operations.
    def test_round_trip_texts(self):
        delta = [("=", 2), ("-", 1), ("+", "new line"), ("+", ""), ("=", 3)]
        patch = bundleedit.BundlePatch(6, "t", ["why"], [bundleedit.BundleEdit("x.ab", ("global",), [], [
            bundleedit.TextEdit("assets/a/1.txt", "edit", "", "ab", delta), bundleedit.TextEdit("assets/a/2.txt", "take", "", "cd", []),
            bundleedit.TextEdit("assets/a/ 3 x.txt", "copy", "", "ef", delta), bundleedit.TextEdit("assets/a/4.txt", "add", "line1\nline2\n")])])
        self.assertEqual(bundleedit.parse(bundleedit.render(patch)), patch)

    # A delta made from two texts applied to the first gives the second, quotes nothing of the first, and refuses another base.
    def test_delta(self):
        old, new = "a\nb\nc\nd\n", "a\nB\nc\nd\ne\n"
        edit = bundleedit.TextEdit("p/x.txt", "edit", "", bundleedit.text_hash(old), bundleedit.make_delta(old, new))
        self.assertEqual(bundleedit.apply_delta(old, edit), new)
        self.assertEqual([v for m, v in edit.delta if m == "+"], ["B", "e"])
        with self.assertRaises(edits.EditError):
            bundleedit.apply_delta(old + "x", edit)

    # The name of a TextAsset is the file name of its path without the ending.
    def test_text_name(self):
        self.assertEqual(bundleedit.text_name("assets/lua/xls/x/22990101.txt"), "22990101")


if __name__ == "__main__":
    unittest.main()
