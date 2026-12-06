# Tests of the rows of the two asset index tables (patching/asset_index.py), with made-up rows and a stand-in for the Lua programs.

import unittest

import support  # noqa: F401  (puts the repository folders on the import path)
from patching import asset_index, edits

ASSETS = "BundleRef/assettobundle.lua"
DEPS = "BundleRef/bundle_deps.lua"


# A stand-in for the tools: a chunk is its own rows, written as "key<tab>value" lines, and a compile keeps the source text.
class FakeTools:
    # The rows of a chunk made by `compile` (the source is kept as the bytes).
    def table_rows(self, bytecode):
        return [tuple(line.split("\t", 1)) for line in bytecode.decode().split("\n") if line]

    # The source as the chunk; the tests read it back to see what was written.
    def compile(self, source, name="chunk.lua"):
        return source.encode()


class RowsTest(unittest.TestCase):
    # A changed row is a `-` line and then a `+` line; an added and a removed row are one line each; an equal row is not listed.
    def test_make_lines(self):
        old = {"a": "1", "b": "2", "c": "3"}
        new = {"a": "1", "b": "9", "d": "4"}
        self.assertEqual(asset_index.make_lines(old, new),
                         [("-", "b", "2"), ("+", "b", "9"), ("-", "c", "3"), ("+", "d", "4")])

    # The lines applied to the old rows give the new rows.
    def test_apply_lines(self):
        old = {"a": "1", "b": "2", "c": "3"}
        new = {"a": "1", "b": "9", "d": "4"}
        self.assertEqual(asset_index.apply_lines(old, asset_index.make_lines(old, new), ASSETS), new)

    # A `-` line that does not match the row, and a `+` line for a row that exists, are refused.
    def test_apply_refuses_mismatch(self):
        with self.assertRaisesRegex(edits.EditError, "expects"):
            asset_index.apply_lines({"a": "1"}, [("-", "a", "2")], ASSETS)
        with self.assertRaisesRegex(edits.EditError, "already exists"):
            asset_index.apply_lines({"a": "1"}, [("+", "a", "2")], ASSETS)

    # A file of rows is written and read back the same, and a line it cannot read, or a chunk that is not an index, is refused.
    def test_render_parse(self):
        blocks = {ASSETS: [("-", "p/x.png", "b1.ab"), ("+", "p/x.png", "b2.ab")], DEPS: [("+", "b2.ab", "d1.ab,shader.ab")]}
        self.assertEqual(asset_index.parse(asset_index.render(["why"], blocks)), blocks)
        with self.assertRaises(edits.EditError):
            asset_index.parse("chunk: other.lua\n")
        with self.assertRaises(edits.EditError):
            asset_index.parse("chunk: " + ASSETS + "\nnonsense\n")

    # The source of a table has one row per key, in key order, and a list value is a Lua list.
    def test_render_source(self):
        self.assertEqual(asset_index.render_source({"b": "2.ab", "a": "1.ab"}, ASSETS),
                         'return {\n  ["a"] = "1.ab",\n  ["b"] = "2.ab",\n}\n')
        self.assertIn('["x.ab"] = {"d1.ab", "shader.ab"},', asset_index.render_source({"x.ab": "d1.ab,shader.ab"}, DEPS))
        self.assertIn('["y.ab"] = {},', asset_index.render_source({"y.ab": ""}, DEPS))

    # Made from two packs and applied to the first, the file gives the second's rows; chunks it does not name are left alone.
    def test_make_file_and_apply(self):
        old = [(ASSETS, b"a\t1.ab\nb\t2.ab\n"), ("other.lua", b"x")]
        new = [(ASSETS, b"a\t1.ab\nb\t3.ab\nc\t4.ab\n"), ("other.lua", b"x")]
        text = asset_index.make_file(old, new, FakeTools(), ["test"])
        result = dict(asset_index.apply_file(old, text, FakeTools()))
        self.assertEqual(result["other.lua"], b"x")
        self.assertIn(b'["b"] = "3.ab"', result[ASSETS])
        self.assertIn(b'["c"] = "4.ab"', result[ASSETS])


if __name__ == "__main__":
    unittest.main()
