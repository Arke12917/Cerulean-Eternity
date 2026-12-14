# Reads the game's own config tables out of the player's client files and writes them to a folder, so the data builders can read them.
# The game keeps its config in two bundles.
# `luaconfig` is a Lua pack (see installer/packfile.py): each chunk is one table, compiled to Lua 5.4 bytecode, and `dofile` runs it.
# The raw config bundle is plain TextAssets holding Lua table text (the tower maps, the room scripts, the story and the language tables).
# Nothing is shipped here: the tables come from the files the player already has, and the folder written here is a scratch copy.
# Usage: python clientconfig.py <assets folder> <key file | apk | xapk | metadata> <out folder>
from typing import Dict, List, Optional, Tuple
import os
import sys

import UnityPy

# The installer's readers of the game's packs and of the pack key.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "installer"))
import luakey
from packfile import UNITYCN_KEY, Pack

# The file name of the luaconfig pack in the Global client (a hash of the bundle's name, as the game names every bundle).
LUACONFIG_BUNDLE = "eb6c803368441cf46b616f2008ca930c.ab"
# The file name of the raw config bundle in the Global client: the MD5 of "luarawconfig".
RAW_BUNDLE = "5d591fc0e0caccd96ce6d5299949ea85.ab"
# Where the raw config bundle keeps its tables, in the bundle's own container paths.
RAW_PREFIX = "assets/lua/xls/"
# The folders of the raw config that are written by default.
# `tower` (maps and rooms), `scene_logic` (each room's script) and `map` / `preload` are what the builders read.
# `multilingual` is written for the English table only (see RAW_ONLY_SUFFIX).
# `story` is left out: it is about 100 MB of text that no data file is built from.
RAW_FOLDERS = ("tower", "scene_logic", "map", "preload", "multilingual")
# The raw config folder written directly under the raw subfolder (`raw/tower.txt`, `raw/tower_map_connect/<map>.txt`), not below its own name.
# The builders were written against that layout, and the tower tables are the ones nearly every builder reads.
FLAT_FOLDER = "tower"
# The subfolder of the written folder that holds the luaconfig chunks, named as the game names them ("XLS/chapter/chapter_point.lua").
XLS_FOLDER = "XLS"
# The subfolder of the written folder that holds the raw config files, named as in the bundle below `assets/lua/xls/`.
RAW_FOLDER = "raw"
# For a raw config folder named here, only the files whose name ends with this are written.
# The language tables of the other languages are large, and the builders read the English one only.
RAW_ONLY_SUFFIX = {"multilingual": "_en.txt"}
# The key of the file `key_file` when it is a key (256 bytes of RC4 key) and not a client archive.
KEY_SIZE = 256


# The RC4 key of the Lua packs, from `source`: a file of the 256 key bytes, or the client's apk / xapk / global-metadata.dat to read it from.
# `pack_path` is the luaconfig pack, which the key found must decrypt (luakey checks that).
def read_key(source: str, pack_path: str) -> bytes:
    with open(source, "rb") as handle:
        data = handle.read()
    if len(data) == KEY_SIZE:
        return data
    with open(pack_path, "rb") as handle:
        key = luakey.find_key(luakey.read_metadata(data), handle.read())
    if key is None:
        raise SystemExit("no key in %s decrypts the luaconfig pack" % source)
    return key


# Writes every chunk of the luaconfig pack `pack_path` below `out_dir`/XLS_FOLDER; returns how many.
def write_chunks(pack_path: str, key: bytes, out_dir: str) -> int:
    count = 0
    for name, body in Pack(pack_path, key).chunks:
        target = os.path.join(out_dir, name.replace("/", os.sep))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as handle:
            handle.write(body)
        count += 1
    return count


# The text of one TextAsset of the raw config bundle as the bytes it holds.
# A string that is not valid UTF-8 is kept byte for byte (surrogateescape), as the other tools of this project do.
def text_bytes(asset) -> bytes:
    script = asset.read().m_Script
    return script.encode("utf-8", "surrogateescape") if isinstance(script, str) else bytes(script)


# Writes the raw config files of the folders `folders` below `out_dir`/RAW_FOLDER; returns how many.
def write_raw(bundle_path: str, out_dir: str, folders: Tuple[str, ...]) -> int:
    UnityPy.set_assetbundle_decrypt_key(UNITYCN_KEY)
    env = UnityPy.load(bundle_path)
    count = 0
    for container_path, asset in env.container.items():
        if not container_path.startswith(RAW_PREFIX):
            continue
        relative = container_path[len(RAW_PREFIX):]
        folder = relative.split("/")[0]
        if folder not in folders:
            continue
        if folder in RAW_ONLY_SUFFIX and not relative.lower().endswith(RAW_ONLY_SUFFIX[folder]):
            continue
        if folder == FLAT_FOLDER:
            relative = relative[len(FLAT_FOLDER) + 1:]
        target = os.path.join(out_dir, RAW_FOLDER, relative.replace("/", os.sep))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as handle:
            handle.write(text_bytes(asset))
        count += 1
    return count


# Writes the config of the client in `assets_dir` to `out_dir` (see the two functions above); returns the two counts.
def extract(assets_dir: str, key_source: str, out_dir: str, folders: Tuple[str, ...] = RAW_FOLDERS) -> Tuple[int, int]:
    pack = os.path.join(assets_dir, LUACONFIG_BUNDLE)
    key = read_key(key_source, pack)
    chunks = write_chunks(pack, key, out_dir)
    raws = write_raw(os.path.join(assets_dir, RAW_BUNDLE), out_dir, folders)
    return chunks, raws


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit("usage: python clientconfig.py <assets folder> <key file | apk | xapk | metadata> <out folder>")
    done = extract(sys.argv[1], sys.argv[2], sys.argv[3])
    print("luaconfig chunks: %d, raw config files: %d" % done)
