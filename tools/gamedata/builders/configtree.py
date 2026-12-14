# What every Python builder reads the client's config through: the working folder written by clientconfig.py.
# The folder is named by the GAMEDATA_WORK variable, and the builders write below the folder named by GAMEDATA_ROOT (its `gate/` subfolder).
# build.py sets both when it runs a builder.
from typing import Any, Dict, Iterator, List, Tuple
import json
import os
import re
import subprocess
import tempfile

# The folder the config was extracted to (clientconfig.py).
WORK = os.environ.get("GAMEDATA_WORK", "")
# The folder that holds the `gate/` folder the builders write into.
ROOT = os.environ.get("GAMEDATA_ROOT", "")
# The Lua interpreter, as build.py found it.
LUA = os.environ.get("BEACON_LUA", "lua5.4")
# The script that prints a chunk's table as JSON.
DUMP_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dump_table.lua")
# The prefix the raw config bundle puts before every table name; the builders ask for a table by that name.
RAW_PREFIX = "assets/lua/xls/"
# The raw config folder that clientconfig.py writes directly under the raw subfolder, so its prefix is dropped.
FLAT_FOLDER = "tower/"
# A scratch folder for the files `lua` writes: one for the whole run.
TMP = tempfile.mkdtemp()
# A key of a Lua table that is a whole number, which a builder wants as a number.
NUMBER_KEY = re.compile(r"-?\d+$")


# The bytes of the raw config table `key` (a container path of the raw config bundle, such as "assets/lua/xls/tower/tower.txt").
def text(key: str) -> bytes:
    relative = key[len(RAW_PREFIX):]
    if relative.startswith(FLAT_FOLDER):
        relative = relative[len(FLAT_FOLDER):]
    with open(os.path.join(WORK, "raw", relative), "rb") as handle:
        return handle.read()


# Every file below the raw folder, as a path relative to it with forward slashes, found once.
# The working folder may sit on a drive that ignores case, so a name has to be looked up here to get the case the game has.
_RAW_NAMES: set = set()


# The set of the raw files (see _RAW_NAMES).
def raw_names() -> set:
    if not _RAW_NAMES:
        base = os.path.join(WORK, "raw")
        for root, _, names in os.walk(base):
            for name in names:
                _RAW_NAMES.add(os.path.relpath(os.path.join(root, name), base).replace(os.sep, "/"))
    return _RAW_NAMES


# Whether the raw config table `key` exists (the same names as `text`).
def has(key: str) -> bool:
    relative = key[len(RAW_PREFIX):]
    if relative.startswith(FLAT_FOLDER):
        relative = relative[len(FLAT_FOLDER):]
    return relative in raw_names()


# The raw config tables whose container path starts with `folder` (below the raw prefix), as (container path, bytes).
def raw_texts(folder: str) -> Iterator[Tuple[str, bytes]]:
    base = os.path.join(WORK, "raw")
    for root, _, names in os.walk(base):
        for name in sorted(names):
            path = os.path.join(root, name)
            relative = os.path.relpath(path, base).replace(os.sep, "/")
            if relative.startswith(folder):
                with open(path, "rb") as handle:
                    yield RAW_PREFIX + relative, handle.read()


# The bytes of the luaconfig chunk `name` ("XLS/commcfg/commcfg.lua"): Lua 5.4 bytecode, which `dofile` runs.
def cfg_chunk(name: str) -> bytes:
    with open(os.path.join(WORK, name), "rb") as handle:
        return handle.read()


# Runs the Lua script `body` over the chunks `files` (written to the scratch folder as f0.lua, f1.lua, ...; `@DIR` in the script is that folder).
# Returns the lines the script printed.
def lua(body: str, *files: bytes) -> List[str]:
    for index, data in enumerate(files):
        with open(os.path.join(TMP, "f%d.lua" % index), "wb") as handle:
            handle.write(data)
    script = os.path.join(TMP, "q.lua")
    with open(script, "w") as handle:
        handle.write(body.replace("@DIR", TMP.replace("\\", "/")))
    done = subprocess.run([LUA, script], capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError(done.stderr[:500])
    return [line for line in done.stdout.split("\n") if line]


# `value` with every key that is a whole number turned into a number, all the way down.
def number_keys(value: Any) -> Any:
    if isinstance(value, dict):
        return {(int(key) if NUMBER_KEY.match(key) else key): number_keys(item) for key, item in value.items()}
    return value


# The table of the luaconfig chunk `name` as Python values: every Lua table is a dict, and a key that is a whole number is a number.
# A list is a dict {1: ..., 2: ...}, which is how the builders' own parser of the decompiled text has always given it.
def load_table(name: str) -> Dict[Any, Any]:
    done = subprocess.run([LUA, DUMP_SCRIPT, os.path.join(WORK, name)], capture_output=True)
    if done.returncode != 0:
        raise RuntimeError("%s: %s" % (name, done.stderr.decode("utf-8", "replace")[:500]))
    return number_keys(json.loads(done.stdout.decode("utf-8", "replace")))
