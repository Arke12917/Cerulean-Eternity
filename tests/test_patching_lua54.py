# Tests of the Lua 5.4 bytecode reader and writer (patching/lua54.py) and of keeping the game's own functions (patching/toolchain.py).
# The ones that need a real Lua 5.4 compiler are skipped where there is none.

import unittest

import support  # noqa: F401  (puts the repository folders on the import path)
from patching import lua54, toolchain

# A chunk with a nested function, a string, a float and an integer constant, and an upvalue.
SOURCE = "local scale = 2.5\nlocal function twice(n)\n  return n * 2 + scale\nend\nreturn twice(3), 'done'\n"


# The real programs, or None when they cannot be found here.
def _tools():
    try:
        return toolchain.Toolchain.find()
    except toolchain.ToolchainError:
        return None


class SizeTest(unittest.TestCase):
    # A size is written in groups of 7 bits, most significant first, and the last byte carries the 0x80 mark.
    def test_size_bytes(self):
        self.assertEqual(lua54._size_bytes(0), b"\x80")
        self.assertEqual(lua54._size_bytes(127), b"\xff")
        self.assertEqual(lua54._size_bytes(128), b"\x01\x80")
        self.assertEqual(lua54._size_bytes(300), b"\x02\xac")

    # Every size reads back as written, including the null string and an empty one.
    def test_sizes_and_strings_round_trip(self):
        for value in (0, 1, 127, 128, 16383, 16384, 2 ** 31):
            self.assertEqual(lua54._Reader(lua54._size_bytes(value)).size(), value)
        for text in (None, b"", b"abc"):
            self.assertEqual(lua54._Reader(lua54._string_bytes(text)).string(), text)

    # Bytes that are not a chunk of the game's Lua are refused with an error, and so are bytes cut short.
    def test_bad_chunk(self):
        with self.assertRaises(lua54.BytecodeError):
            lua54.parse(b"not a chunk")
        with self.assertRaises(lua54.BytecodeError):
            lua54.parse(lua54.HEADER + b"\x01")


class ChunkTest(unittest.TestCase):
    # A chunk compiled with and without debug information is read and written back as the same bytes, and its functions are found in listing order.
    def test_round_trip(self):
        tools = _tools()
        if tools is None:
            self.skipTest("Java, unluac.jar or a Lua 5.4 luac is not installed here")
        for strip in (False, True):
            data = tools.compile(SOURCE, "x/y.lua") if not strip else tools.strip(tools.compile(SOURCE, "x/y.lua"))
            chunk = lua54.parse(data)
            self.assertEqual(lua54.dump(chunk), data)
            self.assertEqual(len(lua54.functions(chunk)), 2)

    # Functions that an edit did not change are taken from the old chunk, and the one it changed from the new one.
    def test_keep_original(self):
        tools = _tools()
        if tools is None:
            self.skipTest("Java, unluac.jar or a Lua 5.4 luac is not installed here")
        two_functions = "function a()\n  return 1\nend\nfunction b()\n  return 2\nend\n"
        # `old` stands for the game's chunk, where `a` is not what a decompile of it would compile to.
        old = tools.compile(two_functions.replace("return 1", "return 9"), "m.lua")
        base = tools.compile(two_functions, "m.lua")
        mine = tools.compile(two_functions.replace("return 2", "return 3"), "m.lua")
        kept = tools.keep_original(old, base, mine)
        self.assertEqual(len(lua54.functions(lua54.parse(kept))), 3)
        listing = tools.listing(tools.strip(kept))
        self.assertIn("LOADI    	0 9", listing)
        self.assertIn("LOADI    	0 3", listing)
        self.assertNotIn("LOADI    	0 1", listing)
        self.assertNotIn("LOADI    	0 2", listing)

    # A stripped chunk has no upvalue names, so each function gets some; the main function's is the global table, and a nested one that
    # uses it takes the same name. A chunk that has names already is left as it is.
    def test_name_upvalues(self):
        tools = _tools()
        if tools is None:
            self.skipTest("Java, unluac.jar or a Lua 5.4 luac is not installed here")
        source = "local function f()\n  return print\nend\nreturn f()\n"
        stripped = lua54.parse(tools.strip(tools.compile(source, "u.lua")))
        self.assertTrue(lua54.name_upvalues(stripped))
        self.assertEqual(stripped.main.upvalue_names, [b"_ENV"])
        self.assertEqual(stripped.main.protos[0].upvalue_names, [b"_ENV"])
        self.assertFalse(lua54.name_upvalues(stripped))
        self.assertFalse(lua54.name_upvalues(lua54.parse(tools.compile(source, "u.lua"))))

    # A chunk that is plain Lua text is its own source, and is not decompiled.
    def test_text_chunk_is_its_own_source(self):
        tools = _tools()
        if tools is None:
            self.skipTest("Java, unluac.jar or a Lua 5.4 luac is not installed here")
        self.assertEqual(tools.decompile(b"return 1\n"), "return 1\n")
        self.assertEqual(tools.keep_original(b"return 1\n", b"x", b"mine"), b"mine")

    # Two tables written differently but equal when run are the same values; a table with another value is not.
    def test_same_values(self):
        tools = _tools()
        if tools is None:
            self.skipTest("Java, unluac.jar or a Lua 5.4 luac is not installed here")
        one = tools.compile("local t = {}\nt[1] = 'a'\nt.x = 2\nreturn t\n")
        same = tools.compile("return {'a', x = 2}\n")
        other = tools.compile("return {'a', x = 3}\n")
        result = tools.same_values(one, same)
        if result is None:
            self.skipTest("no Lua 5.4 interpreter is installed here")
        self.assertTrue(result)
        self.assertFalse(tools.same_values(one, other))


if __name__ == "__main__":
    unittest.main()
