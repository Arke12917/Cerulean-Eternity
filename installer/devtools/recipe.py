# The per-file recipe of an installer output: where the installer gets each file from, using only what the player supplies.
# For every row of the target's manifest (the file list its server serves) the recipe says one of three things.
# `copy`: the bytes already exist in one of the player's pools (same md5 and size), so the installer copies them.
# `patch`: a file of the same name exists in a pool but the bytes differ, so the installer rebuilds it from that base.
# `new`: neither, so the installer must ship the file (hand-made art) or build it some other way.
# The pools are the player's inputs.
# They are the Global device files, the Global XAPK's inline bundles, the CN device files and the CN APK's inline bundles.
# Files patched in place on this machine are read from their pristine copies, so a pool equals what a player really has.
# The hashes of the pools are cached by path, size and time, because hashing 17 GB takes minutes.
# Usage: python recipe.py <global|cn|ios> [--out recipe_X.json] [--cache recipe_cache.json]
from typing import Any, Dict, IO, List, Optional, Tuple
import argparse
import hashlib
import json
import os
import time
import zipfile

import devpaths

# One pool of the player's inputs: (name, "dir" or "zip", path, and for a zip the folder inside it).
Pool = Tuple[Any, ...]
# What a pool scan returns: file name -> (size, md5, where the bytes are).
Scan = Dict[str, Tuple[int, str, str]]
# The inputs each target has and the rows it must produce.
# `global_pools` are the pools of the target's own game: its originals win as a delta base over the CN files of the same name.
TARGETS: Dict[str, Dict[str, Any]] = {}


# The JSON file at `path`, read as UTF-8 with or without a byte order mark.
def load_json(path: str) -> Any:
    with open(path, encoding="utf-8-sig") as handle:
        return json.load(handle)


# The Global rows: the Global manifest overlaid with the overlay's rows, which is what our Global server serves.
def target_global() -> Dict[str, Any]:
    rows = dict(load_json(devpaths.local(devpaths.GLOBAL_FILES) + "/update_version_md5")["Versions"])
    rows.update(load_json(devpaths.local(devpaths.OVERLAY) + "/update_version_md5.overlay.json")["Versions"])
    return rows


# The hybrid iOS rows: the manifest of the iOS server's root.
def target_ios() -> Dict[str, Any]:
    return load_json(devpaths.local(devpaths.IOS_SERVED) + "/update_version_md5")["Versions"]


# The CN rows: the manifest of the CN server's root (device files, the APK's inline bundles, our patched and added files).
def target_cn() -> Dict[str, Any]:
    return load_json(devpaths.local(devpaths.CN_SERVED) + "/update_version_md5")["Versions"]


TARGETS.update({
    "ios": {
        "pools": [("ios_ipa", "zip", devpaths.IOS_IPA, devpaths.IOS_IPA_PREFIX), ("ios_device", "dir", devpaths.IOS_DEVICE),
                  ("cn_files", "dir", devpaths.CN_FILES), ("cn_apk", "zip", devpaths.CN_APK)],
        "global_pools": ("ios_device",),
        "rows": target_ios,
    },
    "cn": {
        "pools": [("cn_files", "dir", devpaths.CN_FILES), ("cn_apk", "zip", devpaths.CN_APK)],
        "global_pools": (),
        "rows": target_cn,
    },
    "global": {
        "pools": [("global_files", "dir", devpaths.GLOBAL_FILES), ("global_pack", "zip", devpaths.GLOBAL_PACK),
                  ("cn_files", "dir", devpaths.CN_FILES), ("cn_apk", "zip", devpaths.CN_APK)],
        "global_pools": ("global_files", "global_pack"),
        "rows": target_global,
    },
})


# The upper-case MD5 of everything readable from `handle`, read one megabyte at a time.
def md5_stream(handle: IO[bytes]) -> str:
    digest = hashlib.md5()
    for chunk in iter(lambda: handle.read(1 << 20), b""):
        digest.update(chunk)
    return digest.hexdigest().upper()


# The scan entry of one file in a folder pool: (size, md5, path), hashing it only when its size or time changed.
# `cached` is the pool's part of the cache.
# A Global file patched in place here is read from its pristine copy, since a player has the untouched bytes.
def scan_dir_file(pool: str, path: str, name: str, cached: Dict[str, Any]) -> Tuple[int, str, str]:
    stat = os.stat(path)
    key = [stat.st_size, stat.st_mtime_ns]
    entry = cached.get(name)
    if not entry or entry[0] != key:
        pristine = devpaths.local(devpaths.GLOBAL_PRISTINE) + "/" + name + ".PRISTINE"
        source = pristine if pool == "global_files" and os.path.exists(pristine) else path
        with open(source, "rb") as handle:
            entry = [key, md5_stream(handle), source]
        cached[name] = entry
    return os.path.getsize(entry[2]), entry[1], entry[2]


# The scan entry of one member of a zip pool, hashing it only when its size or CRC changed.
def scan_zip_member(archive: zipfile.ZipFile, path: str, info: zipfile.ZipInfo, name: str, cached: Dict[str, Any]) -> Tuple[int, str, str]:
    key = [info.file_size, info.CRC]
    entry = cached.get(name)
    if not entry or entry[0] != key:
        with archive.open(info) as handle:
            entry = [key, md5_stream(handle), path + "!" + info.filename]
        cached[name] = entry
    return info.file_size, entry[1], entry[2]


# {file name: (size, md5, where)} for one pool.
# `cache` is the whole hash cache; this pool's part is updated in place.
def scan_pool(name: str, kind: str, path: str, cache: Dict[str, Any], prefix: str = devpaths.INLINE) -> Scan:
    path = devpaths.local(path)
    cached = cache.setdefault(name, {})
    found: Scan = {}
    if kind == "dir":
        for folder, _, names in os.walk(path):
            for file_name in names:
                if file_name.endswith(devpaths.MEDIA):
                    found[file_name] = scan_dir_file(name, os.path.join(folder, file_name).replace("\\", "/"), file_name, cached)
        return found
    archive = zipfile.ZipFile(path)
    for info in archive.infolist():
        if info.filename.startswith(prefix) and not info.is_dir():
            found[info.filename[len(prefix):]] = scan_zip_member(archive, path, info, info.filename[len(prefix):], cached)
    return found


# The delta-base candidates of file `name`: every pool that has a file of this name, the target's own game first.
# The cheapest one is picked later by the measuring tool.
# E.g. the hybrid iOS root serves the Android-format icon bundle, so the player's iOS file of that name is a useless base.
def base_candidates(cfg: Dict[str, Any], pools: Dict[str, Scan], name: str) -> List[Dict[str, Any]]:
    order = list(cfg["global_pools"]) + [p[0] for p in cfg["pools"] if p[0] not in cfg["global_pools"]]
    return [{"pool": p, "md5": pools[p][name][1], "size": pools[p][name][0]} for p in order if name in pools[p]]


# The recipe row of one manifest row `name`, given `by_md5` (the pool each distinct file is found in first).
def recipe_row(cfg: Dict[str, Any], pools: Dict[str, Scan], by_md5: Dict[Tuple[str, int], Tuple[str, str, str]], name: str, row: Dict[str, Any]) -> Dict[str, Any]:
    md5, size = row["Md5"].upper(), row["Size"]
    hit = by_md5.get((md5, size))
    if hit:
        return {"action": "copy", "md5": md5, "size": size, "pool": hit[0], "locator": hit[2].replace(devpaths.local(devpaths.DEV_ROOT), "<D>")}
    cands = base_candidates(cfg, pools, name)
    if not cands:
        return {"action": "new", "md5": md5, "size": size}
    first = cands[0]
    return {"action": "patch", "md5": md5, "size": size, "base_pool": first["pool"], "base_md5": first["md5"], "base_size": first["size"], "bases": cands}


# The recipe of `target`: {file name: row} for every media row of its manifest.
# `cache_path` is the hash cache file.
def build(target: str, cache_path: str) -> Dict[str, Dict[str, Any]]:
    cfg = TARGETS[target]
    cache = load_json(cache_path) if os.path.exists(cache_path) else {}
    pools: Dict[str, Scan] = {}
    for name, kind, path, *prefix in cfg["pools"]:
        started = time.time()
        pools[name] = scan_pool(name, kind, path, cache, *prefix)
        print("pool %-13s %5d files %6.2f GB  (%.0fs)" % (name, len(pools[name]), sum(v[0] for v in pools[name].values()) / 1e9, time.time() - started), flush=True)
        with open(cache_path, "w") as handle:
            json.dump(cache, handle)
    by_md5: Dict[Tuple[str, int], Tuple[str, str, str]] = {}
    for name in tuple(cfg["global_pools"]) + tuple(p[0] for p in cfg["pools"] if p[0] not in cfg["global_pools"]):
        for file_name, (size, md5, where) in pools[name].items():
            by_md5.setdefault((md5, size), (name, file_name, where))
    return {n: recipe_row(cfg, pools, by_md5, n, r) for n, r in cfg["rows"]().items() if n.endswith(devpaths.MEDIA)}


# Prints how many rows of each kind the recipe has, and how big the biggest patch rows are.
def print_tally(target: str, recipe: Dict[str, Dict[str, Any]]) -> None:
    tally: Dict[str, List[int]] = {}
    for row in recipe.values():
        kind = row["action"] + (":" + row["pool"] if row["action"] == "copy" else "")
        entry = tally.setdefault(kind, [0, 0])
        entry[0] += 1
        entry[1] += row["size"]
    print("target %s: %d rows" % (target, len(recipe)))
    for kind, (count, size) in sorted(tally.items()):
        print("  %-22s %6d files %8.3f GB" % (kind, count, size / 1e9))
    patches = sorted(((n, r["size"]) for n, r in recipe.items() if r["action"] == "patch"), key=lambda x: -x[1])
    print("  patch rows (%d): largest %s" % (len(patches), patches[:5]))


# Prints which `new` rows the custom-asset list at `path` knows, so a new row nobody listed stands out.
def print_custom(recipe: Dict[str, Dict[str, Any]], path: str) -> None:
    custom = {r["file"] for r in load_json(path)["files"]}
    leftovers = [n for n, r in recipe.items() if r["action"] == "new"]
    unlisted = [n for n in leftovers if n not in custom]
    print("  new rows: %d, listed in the custom asset list: %d, NOT listed: %d" % (len(leftovers), len(leftovers) - len(unlisted), len(unlisted)))
    print("  first unlisted:", unlisted[:8])


# Builds the recipe of the target named on the command line and writes it as JSON.
def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Build the per-file recipe of an installer target")
    parser.add_argument("target", choices=sorted(TARGETS))
    parser.add_argument("--out", help="the recipe file (default recipe_<target>.json)")
    parser.add_argument("--cache", default="recipe_cache.json", help="the hash cache file")
    parser.add_argument("--custom", help="the custom asset list (custom-assets-manifest.json) to check the `new` rows against")
    args = parser.parse_args(argv)
    recipe = build(args.target, args.cache)
    with open(args.out or "recipe_%s.json" % args.target, "w") as handle:
        json.dump(recipe, handle, indent=0)
    print_tally(args.target, recipe)
    if args.custom:
        print_custom(recipe, args.custom)


if __name__ == "__main__":
    main()
