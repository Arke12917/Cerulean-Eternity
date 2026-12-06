# The three outside programs a client patch needs, and one place that runs them.
# `unluac` (a Java program) turns a chunk's Lua 5.4 bytecode back into source.
# `luac5.4` turns the edited source into bytecode again, and `luac5.4 -l -l` lists a chunk's instructions.
# None of them is shipped here. Install Java, a Lua 5.4 `luac` and `unluac.jar`, or point the variables below at them.
from typing import List, Optional, Protocol, Tuple
import difflib
import os
import shutil
import subprocess
import tempfile

from patching import lua54, verify

# The environment variable that names the unluac jar, when it is not one of the places searched below.
UNLUAC_ENV = "BEACON_UNLUAC"
# The environment variable that names the Lua 5.4 compiler, when it is not on the path under one of LUAC_NAMES.
LUAC_ENV = "BEACON_LUAC"
# The names a Lua 5.4 compiler goes by on a path (Debian and Ubuntu call it luac5.4).
LUAC_NAMES = ("luac5.4", "luac54", "luac")
# The program that runs a chunk to compare its values, found next to the Lua 5.4 compiler, and the script that compares them.
LUA_NAMES = ("lua5.4", "lua54", "lua")
VALUES_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "values.lua")
# The script that prints the rows of a table chunk.
ROWS_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rows.lua")
# The places searched for the unluac jar when UNLUAC_ENV is not set: the home folder and the current folder.
UNLUAC_PLACES = ("~/unluac.jar", "./unluac.jar")
# What `luac -v` prints for the version the game's chunks use. The game's Lua is 5.4, and another version cannot load a chunk made for it.
LUAC_VERSION = "Lua 5.4"
# How source text is read and written when a byte is not valid UTF-8.
# It keeps every byte of a string literal through a decompile and a compile.
TEXT_ERRORS = "surrogateescape"
# The first bytes of every compiled Lua chunk; a chunk that does not start with them is plain Lua text.
LUA_SIGNATURE = b"\x1bLua"
# Whether a compiled chunk is stripped of its debug information (names and line numbers).
# The game's own chunks keep it, and so do the patched ones: the next patch's decompile then shows the same local names as the original's.
STRIP = False


# Raised when a program is missing, is the wrong version, or fails on a chunk.
class ToolchainError(RuntimeError):
    pass


# What the patch runner needs from the programs; a test gives it stand-ins.
class Tools(Protocol):
    # The Lua source of the bytecode chunk `bytecode`.
    def decompile(self, bytecode: bytes) -> str: ...

    # The bytecode chunk of the Lua `source`; `name` is the chunk's name in the pack.
    def compile(self, source: str, name: str = "chunk.lua") -> bytes: ...

    # The chunk `bytecode` without its debug information, so chunks compare by their instructions alone.
    def strip(self, bytecode: bytes) -> bytes: ...

    # The instruction listing (`luac -l -l`) of the bytecode chunk `bytecode`.
    def listing(self, bytecode: bytes) -> str: ...

    # `mine` with every function that `base` and `mine` have in common replaced by the same function of `old`; see Toolchain.keep_original.
    def keep_original(self, old: bytes, base: bytes, mine: bytes) -> bytes: ...

    # True when the two chunks, run, return equal values (data tables); False when not; None when it cannot be told here.
    def same_values(self, first: bytes, second: bytes) -> Optional[bool]: ...

    # The rows of a table chunk (see patching/rows.lua) as (key, value) pairs; a list value is its texts joined by commas.
    def table_rows(self, bytecode: bytes) -> List[Tuple[str, str]]: ...


# The command that is `luac` for Lua 5.4, from the variable or the path, or None when there is none.
def _find_luac() -> Optional[str]:
    candidates = [os.environ[LUAC_ENV]] if os.environ.get(LUAC_ENV) else [path for name in LUAC_NAMES for path in [shutil.which(name)] if path]
    for command in candidates:
        try:
            out = subprocess.run([command, "-v"], capture_output=True, text=True, timeout=30).stdout
        except OSError:
            continue
        if LUAC_VERSION in out:
            return command
    return None


# The path of the unluac jar, from the variable or the places searched, or None when there is none.
def _find_unluac() -> Optional[str]:
    candidates = [os.environ[UNLUAC_ENV]] if os.environ.get(UNLUAC_ENV) else list(UNLUAC_PLACES)
    for place in candidates:
        path = os.path.expanduser(place)
        if os.path.isfile(path):
            return path
    return None


# The programs, found once.
class Toolchain:
    # Keeps the paths of Java, the unluac jar and the Lua 5.4 compiler.
    def __init__(self, java: str, unluac: str, luac: str) -> None:
        self.java = java    # The Java command that runs unluac.
        self.unluac = unluac    # The path of the unluac jar.
        self.luac = luac    # The Lua 5.4 compiler command.

    # Finds the three programs, or raises a ToolchainError that says which one is missing and how to give it.
    @staticmethod
    def find() -> "Toolchain":
        java = shutil.which("java")
        unluac = _find_unluac()
        luac = _find_luac()
        missing = [text for text, found in (("Java (the `java` command)", java),
                                            (f"unluac.jar (set {UNLUAC_ENV}, or put it in your home folder)", unluac),
                                            (f"a Lua 5.4 luac (set {LUAC_ENV}, or install luac5.4)", luac)) if not found]
        if missing or not (java and unluac and luac):
            raise ToolchainError("missing: " + "; ".join(missing))
        return Toolchain(java, unluac, luac)

    # Runs `command` (in the folder `cwd`, if one is given), and returns its output bytes; a failure raises a ToolchainError with the end of its error text.
    def _run(self, command: List[str], cwd: Optional[str] = None) -> bytes:
        done = subprocess.run(command, capture_output=True, cwd=cwd)
        if done.returncode != 0:
            raise ToolchainError(f"{os.path.basename(command[0])} failed ({done.returncode}): " + done.stderr.decode("utf-8", "replace")[-400:])
        return done.stdout

    # The Lua source of the bytecode chunk `bytecode`.
    # A chunk that is plain Lua text (some packs hold hand-made ones) is its own source and is returned as it is.
    # A chunk without upvalue names (made with `luac -s`) is given some first, because unluac stops on it otherwise.
    def decompile(self, bytecode: bytes) -> str:
        if not bytecode.startswith(LUA_SIGNATURE):
            return bytecode.decode("utf-8", TEXT_ERRORS)
        chunk = lua54.parse(bytecode)
        if lua54.name_upvalues(chunk):
            bytecode = lua54.dump(chunk)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "chunk.luac")
            with open(path, "wb") as handle:
                handle.write(bytecode)
            return self._run([self.java, "-jar", self.unluac, path]).decode("utf-8", TEXT_ERRORS)

    # The bytecode chunk of the Lua `source`, compiled with STRIP.
    # `name` is the chunk's name in the pack; it is what the chunk records as its source, so the same source always compiles to the same bytes.
    def compile(self, source: str, name: str = "chunk.lua") -> bytes:
        with tempfile.TemporaryDirectory() as folder:
            src = os.path.join(folder, *name.split("/"))
            os.makedirs(os.path.dirname(src), exist_ok=True)
            with open(src, "wb") as handle:
                handle.write(source.encode("utf-8", TEXT_ERRORS))
            self._run([self.luac] + (["-s"] if STRIP else []) + ["-o", "out.luac", name], cwd=folder)
            with open(os.path.join(folder, "out.luac"), "rb") as handle:
                return handle.read()

    # The bytecode chunk `bytecode` with its debug information (names and line numbers) removed, as `luac -s` writes it.
    # Two chunks with the same instructions are byte for byte the same once stripped, which is how a patched chunk is compared with one built elsewhere.
    def strip(self, bytecode: bytes) -> bytes:
        with tempfile.TemporaryDirectory() as folder:
            src, out = os.path.join(folder, "chunk.luac"), os.path.join(folder, "stripped.luac")
            with open(src, "wb") as handle:
                handle.write(bytecode)
            self._run([self.luac, "-s", "-o", out, src])
            with open(out, "rb") as handle:
                return handle.read()

    # The chunk `mine` (compiled from an edited decompile) with the game's own bytes put back in every function the edit did not change.
    # `old` is the chunk before the edit, and `base` is the unedited decompile compiled again.
    # A function that has the same instructions in `base` and `mine` was not changed by the edit.
    # Its bytes in `mine` come from a decompile that may have read it differently from the game's own code, so they are replaced with its bytes in `old`.
    # When `old` and `base` do not have the same number of functions they cannot be matched, and `mine` is returned as it is.
    # So it is when `old` is plain Lua text: it has no bytes of the game's to keep.
    def keep_original(self, old: bytes, base: bytes, mine: bytes) -> bytes:
        if not old.startswith(LUA_SIGNATURE):
            return mine
        old_chunk, base_chunk, mine_chunk = lua54.parse(old), lua54.parse(base), lua54.parse(mine)
        old_functions, base_functions, mine_functions = lua54.functions(old_chunk), lua54.functions(base_chunk), lua54.functions(mine_chunk)
        base_listing = verify.split_functions(self.listing(self.strip(base)))
        mine_listing = verify.split_functions(self.listing(self.strip(mine)))
        if len(old_functions) != len(base_functions) or len(base_listing) != len(base_functions) or len(mine_listing) != len(mine_functions):
            return mine
        matcher = difflib.SequenceMatcher(None, base_listing, mine_listing, autojunk=False)
        for tag, base_start, base_end, mine_start, _mine_end in matcher.get_opcodes():
            if tag != "equal":
                continue
            for offset in range(base_end - base_start):
                try:
                    lua54.copy_body(mine_functions[mine_start + offset], old_functions[base_start + offset])
                except lua54.BytecodeError:
                    continue
        return lua54.dump(mine_chunk)

    # The instruction listing (`luac -l -l`) of the bytecode chunk `bytecode`.
    def listing(self, bytecode: bytes) -> str:
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "chunk.luac")
            with open(path, "wb") as handle:
                handle.write(bytecode)
            # -p stops luac from also writing a `luac.out` file into the folder it is run from.
            return self._run([self.luac, "-p", "-l", "-l", path]).decode("utf-8", "replace")

    # The command of a Lua 5.4 interpreter, or None when there is none on the path.
    @staticmethod
    def _lua() -> Optional[str]:
        for name in LUA_NAMES:
            found = shutil.which(name)
            if found and "5.4" in subprocess.run([found, "-v"], capture_output=True, text=True).stdout:
                return found
        return None

    # Runs the Lua script `script` with the chunks `datas` written to files as its arguments; returns what it prints.
    def _run_lua(self, script: str, datas: List[bytes]) -> str:
        lua = self._lua()
        if lua is None:
            raise ToolchainError("a Lua 5.4 interpreter (lua5.4) is not installed")
        with tempfile.TemporaryDirectory() as folder:
            paths = []
            for number, data in enumerate(datas):
                paths.append(os.path.join(folder, f"{number}.luac"))
                with open(paths[-1], "wb") as handle:
                    handle.write(data)
            return self._run([lua, script] + paths).decode("utf-8", "replace")

    # True when the two chunks, run by a Lua 5.4 interpreter, return equal values; False when they do not (or one does not run); None when
    # there is no interpreter. For a data table this is what counts: two builds of the same table can differ in their instructions.
    def same_values(self, first: bytes, second: bytes) -> Optional[bool]:
        if self._lua() is None:
            return None
        return self._run_lua(VALUES_SCRIPT, [first, second]).strip() == "EQUAL"

    # The rows of a table chunk as (key, value) pairs, sorted; a list value is its texts joined by commas.
    def table_rows(self, bytecode: bytes) -> List[Tuple[str, str]]:
        rows = []
        for line in self._run_lua(ROWS_SCRIPT, [bytecode]).splitlines():
            if line:
                key, _, value = line.partition("\t")
                rows.append((key, value))
        return rows
