# Finds, for every `new` row of a recipe, how much of it is reused game content.
# A new row is a served bundle with no same-named file in the player's pools.
# Pass 1 loads each new bundle and lists its objects (type, raw size, SHA-1 of the raw bytes, name).
# Pass 2 walks every bundle of the player's pools and records, per new row, two things.
# `same` are the objects that exist byte for byte in a pool bundle, with the source bundle.
# `named` are the objects whose pool counterpart has the same type and name but other bytes (a resized or edited copy).
# The decision rule (user, 2026-12-05): reused and resized game assets are REBUILT from the player's files.
# Largely modified or authored art is SHIPPED.
# A pass over all pools takes a while and is not cached.
# Run it where UnityPy is installed (WSL here).
# Usage: python new_row_sources.py <recipe.json> --target <global|ios> --out new_row_sources.json
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple
import argparse
import collections
import hashlib
import json
import os
import sys
import time
import zipfile

import UnityPy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import devpaths

UnityPy.set_assetbundle_decrypt_key(bytes.fromhex(devpaths.UNITY_KEY_HEX))

# The object types that have a name worth matching by, as an edited copy of a game object keeps its name.
NAMED = ("Texture2D", "Sprite", "Material", "GameObject", "TextAsset", "AnimationClip", "Mesh", "AudioClip", "Shader", "AnimatorController", "Avatar")
# How many bundles are scanned between two progress lines.
PROGRESS_EVERY = 200
# How many characters of a bundle name label its source.
LABEL_CHARS = 12
# The pools of each target: the folders, and the zip files with the folder inside each.
# The Global scan covers the Global files, the CN files and the CN APK.
# The iOS scan covers the Global iOS device files, the CN files, the CN APK and the CN IPA.
POOLS: Dict[str, Dict[str, Any]] = {
    "global": {
        "served": devpaths.OVERLAY + "/",
        "dirs": [("global_files", devpaths.GLOBAL_FILES), ("cn_files", devpaths.CN_FILES)],
        "zips": [("cn_apk", devpaths.CN_APK, devpaths.INLINE)],
    },
    "ios": {
        "served": devpaths.IOS_SERVED + "/",
        "dirs": [("ios_device", devpaths.IOS_DEVICE), ("cn_files", devpaths.CN_FILES)],
        "zips": [("cn_apk", devpaths.CN_APK, devpaths.INLINE), ("ios_ipa", devpaths.IOS_IPA, devpaths.IOS_IPA_PREFIX)],
    },
}


# The name of a Unity object, or "" when it cannot be read cheaply.
def peek(obj: Any) -> str:
    try:
        return obj.peek_name() or ""
    except Exception:
        return ""


# The objects of the bundle `data` (a path or bytes).
def objects(data: Any) -> Iterator[Any]:
    yield from UnityPy.load(data).objects


# What pass 1 learns about the new rows.
# That is the objects by (size, SHA-1) and by (type, name), the result skeleton, and every object size.
class NewObjects:
    # Reads the objects of every new bundle `rows` under the served folder `served`.
    def __init__(self, rows: Dict[str, Dict[str, Any]], served: str) -> None:
        self.by_hash: Dict[Tuple[int, bytes], List[Tuple[str, int, str, int]]] = {}    # (size, SHA-1) -> [(row, path id, type, size)].
        self.by_name: Dict[Tuple[str, str], List[Tuple[str, int, str, int]]] = collections.defaultdict(list)    # (type, name) -> the same tuples.
        self.sizes: Set[int] = set()    # Every object size, so a pool object of another size is skipped without hashing it.
        self.result: Dict[str, Dict[str, Any]] = {}    # Per row, the counts that pass 2 fills in.
        for name, row in rows.items():
            self.result[name] = {"size": row["size"], "objects": 0, "bytes": 0, "same": 0, "same_bytes": 0, "named": 0, "named_bytes": 0, "sources": {}, "named_sources": {}}
            for obj in objects(served + name):
                self.add(name, obj)

    # Records one object of new row `name`.
    def add(self, name: str, obj: Any) -> None:
        raw = obj.get_raw_data()
        kind = obj.type.name
        self.result[name]["objects"] += 1
        self.result[name]["bytes"] += len(raw)
        self.by_hash.setdefault((len(raw), hashlib.sha1(raw).digest()), []).append((name, obj.path_id, kind, len(raw)))
        self.sizes.add(len(raw))
        title = peek(obj) if kind in NAMED else ""
        if title:
            self.by_name[(kind, title)].append((name, obj.path_id, kind, len(raw)))


# Pass 2: looks for the new rows' objects in the pool bundles.
class Scanner:
    # `known` is what pass 1 found.
    def __init__(self, known: NewObjects) -> None:
        self.known = known    # The new rows' objects.
        self.matched: Set[Tuple[str, int]] = set()    # (row, path id) of every object found byte for byte somewhere.
        self.named_hit: Dict[Tuple[str, int], Tuple[str, int]] = {}    # (row, path id) -> (source, size) of a same-named object.
        self.seen = 0    # How many pool bundles were scanned.
        self.started = time.time()    # When the scan began, for the progress line.

    # Counts a pool object whose bytes equal new objects of the rows: marks each one matched and adds its size to the source.
    def match_same(self, label: str, name: str, raw: bytes) -> bool:
        hits = self.known.by_hash.get((len(raw), hashlib.sha1(raw).digest()))
        for row, path_id, _, size in hits or ():
            if (row, path_id) not in self.matched:
                self.matched.add((row, path_id))
                self.known.result[row]["same"] += 1
                self.known.result[row]["same_bytes"] += size
            sources = self.known.result[row]["sources"]
            sources[label + ":" + name[:LABEL_CHARS]] = sources.get(label + ":" + name[:LABEL_CHARS], 0) + size
        return bool(hits)

    # Looks at one pool object: a byte-for-byte match first, else a same-type same-name match.
    def look(self, label: str, name: str, obj: Any) -> None:
        if obj.byte_size in self.known.sizes and self.match_same(label, name, obj.get_raw_data()):
            return
        if obj.type.name in NAMED:
            for row, path_id, _, size in self.known.by_name.get((obj.type.name, peek(obj)), ()):
                if (row, path_id) not in self.matched and (row, path_id) not in self.named_hit:
                    self.named_hit[(row, path_id)] = (label + ":" + name[:LABEL_CHARS], size)

    # Scans one pool bundle `data` called `name` in pool `label`; an unreadable bundle is skipped.
    def scan(self, label: str, name: str, data: Any) -> None:
        try:
            for obj in objects(data):
                self.look(label, name, obj)
        except Exception:
            pass
        self.seen += 1
        if self.seen % PROGRESS_EVERY == 0:
            print("scanned %d bundles, %.0fs, matched %d" % (self.seen, time.time() - self.started, len(self.matched)), flush=True)

    # Adds the same-name matches that no byte-for-byte match covers to the result.
    def finish(self) -> None:
        for (row, path_id), (source, size) in self.named_hit.items():
            if (row, path_id) not in self.matched:
                self.known.result[row]["named"] += 1
                self.known.result[row]["named_bytes"] += size
                sources = self.known.result[row]["named_sources"]
                sources[source] = sources.get(source, 0) + size


# Scans every bundle of the folder and zip pools of `pools` with `scanner`.
def scan_pools(scanner: Scanner, pools: Dict[str, Any]) -> None:
    for label, folder in pools["dirs"]:
        for found, _, names in os.walk(devpaths.local(folder)):
            for file_name in sorted(names):
                if file_name.endswith(".ab"):
                    scanner.scan(label, file_name, os.path.join(found, file_name))
    for label, path, prefix in pools["zips"]:
        archive = zipfile.ZipFile(devpaths.local(path))
        for info in archive.infolist():
            if info.filename.startswith(prefix) and info.filename.endswith(".ab"):
                scanner.scan(label, info.filename.split("/")[-1], archive.read(info))


# Writes {new row: reuse counts} for the recipe named on the command line.
def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="How much of each new bundle is reused game content")
    parser.add_argument("recipe")
    parser.add_argument("--target", required=True, choices=sorted(POOLS))
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    with open(args.recipe) as handle:
        recipe = json.load(handle)
    rows = {n: r for n, r in recipe.items() if r["action"] == "new" and n.endswith(".ab")}
    pools = POOLS[args.target]
    known = NewObjects(rows, devpaths.local(pools["served"]))
    print("new rows %d, objects %d" % (len(rows), sum(r["objects"] for r in known.result.values())), flush=True)
    scanner = Scanner(known)
    scan_pools(scanner, pools)
    scanner.finish()
    with open(args.out, "w") as handle:
        json.dump(known.result, handle)
    print("done", time.time() - scanner.started, flush=True)


if __name__ == "__main__":
    main()
