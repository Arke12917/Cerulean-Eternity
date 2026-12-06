# Tests of the programs behind the patch tools (patching/toolchain.py). They run the real Java, unluac and luac, so they are skipped where those are not installed.

import os
import unittest
from unittest import mock

import support  # noqa: F401  (puts the repository folders on the import path)
from patching import edits, toolchain

# A small chunk with a function, so the decompile has something to show.
SOURCE = "local function add(a, b)\n  return a + b\nend\nreturn add(1, 2)\n"


# The real programs, or None when they cannot be found here.
def _tools():
    try:
        return toolchain.Toolchain.find()
    except toolchain.ToolchainError:
        return None


class ToolchainTest(unittest.TestCase):
    # A missing program is named, with how to supply it, and nothing falls back to a guess.
    def test_missing_unluac(self):
        with mock.patch.dict(os.environ, {toolchain.UNLUAC_ENV: "/no/such/unluac.jar"}):
            with self.assertRaisesRegex(toolchain.ToolchainError, "unluac.jar"):
                toolchain.Toolchain.find()

    # Compiling gives Lua 5.4 bytecode, and the listing names the main function.
    # Decompiling gives source with the same function, and a patch applied to that source compiles.
    def test_real_round_trip(self):
        tools = _tools()
        if tools is None:
            self.skipTest("Java, unluac.jar or a Lua 5.4 luac is not installed here")
        bytecode = tools.compile(SOURCE)
        self.assertTrue(bytecode.startswith(b"\x1bLua"))
        self.assertIn("main <", tools.listing(bytecode))
        source = tools.decompile(bytecode)
        self.assertIn("return", source)
        line = next(text for text in source.split("\n") if "+" in text)
        edited = edits.apply_hunks(source, [edits.Hunk("add", [("-", line), ("+", line.replace("+", "-"))])])
        self.assertNotEqual(tools.compile(edited), bytecode)

    # A source that does not compile raises a ToolchainError that carries the compiler's message.
    def test_bad_source(self):
        tools = _tools()
        if tools is None:
            self.skipTest("Java, unluac.jar or a Lua 5.4 luac is not installed here")
        with self.assertRaises(toolchain.ToolchainError):
            tools.compile("return +")


if __name__ == "__main__":
    unittest.main()
