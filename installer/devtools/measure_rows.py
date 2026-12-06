# Measures how much information turns the player's base bundle into our served bundle, for every `patch` row of a recipe.
# A Unity bundle holds serialized objects (path id to raw bytes) and stream files (.resS, .resource).
# Base and served bundle are compared object by object.
# What has to be shipped is the objects and stream files that are new or whose bytes differ.
# They can be shipped as a delta against the base object.
# Everything else is taken from the player's base file by reference.
# Per row the result lists the objects total, identical, changed, new and removed.
# It also lists the bytes to ship and the stream file differences.
# It keeps the base pool that is cheapest, which build_payload.py then uses.
# Run it where UnityPy is installed (WSL here).
# Usage: python measure_rows.py <recipe.json> --target <global|cn|ios> [--out measure.json]
from typing import Any, Dict, List, Optional, Tuple
import argparse
import json
import os
import sys
import zlib

import UnityPy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import chunkdelta

import build_payload
import devpaths

UnityPy.set_assetbundle_decrypt_key(bytes.fromhex(devpaths.UNITY_KEY_HEX))

# The zlib level used to estimate what a changed object costs when stored compressed.
ESTIMATE_LEVEL = 6
# An object bigger than this is estimated by compressing it, because the pure-Python delta is too slow on it.
MAX_DELTA_OBJECT = 6_000_000
# A stream file bigger than this is estimated texture by texture instead of deltaed whole.
MAX_DELTA_STREAM = 24_000_000
# How many candidate base pools of a row are measured; the first ones are the target's own game.
MAX_CANDIDATES = 4
# The zlib level used to estimate a texture's pixel bytes.
TEXTURE_LEVEL = 1
# How many of the biggest differing objects a result lists.
BIGGEST = 3


# The compressed size of `data`, the cost of shipping it whole.
def zsize(data: bytes) -> int:
    return len(zlib.compress(data, ESTIMATE_LEVEL))


# {texture path id: pixel bytes} of an environment, read through each Texture2D's stream data.
def stream_slices(env: Any) -> Dict[int, bytes]:
    streams = {name: bytes(f.get_raw_data() if hasattr(f, "get_raw_data") else f.read()) for name, f in env.file.files.items() if name.endswith(".resS")}
    out: Dict[int, bytes] = {}
    for obj in env.objects:
        if obj.type.name == "Texture2D":
            data = obj.read_typetree().get("m_StreamData") or {}
            if data.get("size"):
                out[obj.path_id] = streams[data["path"].split("/")[-1]][data["offset"]:data["offset"] + data["size"]]
    return out


# The estimated cost of the textures whose pixel bytes differ, for a stream file too big to delta whole.
def big_stream_cost(base_env: Any, served_env: Any) -> int:
    base, served = stream_slices(base_env), stream_slices(served_env)
    return sum(len(zlib.compress(v, TEXTURE_LEVEL)) for pid, v in served.items() if base.get(pid) != v)


# (objects, stream files, file, environment) of the bundle at `path`.
# The objects are {path id: (type name, raw bytes)}.
def objects_of(path: str) -> Tuple[Dict[int, Tuple[str, bytes]], Dict[str, bytes], Any, Any]:
    env: Any = UnityPy.load(path)
    objects = {o.path_id: (o.type.name, o.get_raw_data()) for o in env.objects}
    streams = {}
    for name, f in env.file.files.items():
        if name.endswith(".resS") or name.endswith(".resource"):
            streams[name] = f.get_raw_data() if hasattr(f, "get_raw_data") else bytes(f.read())
    return objects, streams, env.file, env


# The object counts and costs of the served objects `served` against the base objects `base`.
def compare_objects(base: Dict[int, Tuple[str, bytes]], served: Dict[int, Tuple[str, bytes]]) -> Dict[str, Any]:
    result: Dict[str, Any] = {"same": 0, "changed": 0, "new": 0, "ship_raw": 0, "ship_zlib": 0, "ship_delta": 0}
    biggest: List[Tuple[int, str, str]] = []
    for pid, (kind, data) in served.items():
        if pid in base and base[pid][1] == data:
            result["same"] += 1
            continue
        state = "changed" if pid in base else "new"
        result[state] += 1
        result["ship_raw"] += len(data)
        result["ship_zlib"] += zsize(data)
        if state == "new":
            result["ship_delta"] += zsize(data)
        else:
            delta = len(chunkdelta.make(base[pid][1], data)) if len(data) < MAX_DELTA_OBJECT else zsize(data)
            result["ship_delta"] += min(delta, zsize(data))
        biggest.append((len(data), state, kind))
    result["removed"] = len([p for p in base if p not in served])
    result["biggest"] = sorted(biggest, reverse=True)[:BIGGEST]
    return result


# The stream file counts and costs of the served streams against the base streams.
# Streams over MAX_DELTA_STREAM are counted texture by texture with an estimate.
def compare_streams(base: Dict[str, bytes], served: Dict[str, bytes], base_env: Any, served_env: Any) -> Dict[str, int]:
    result = {"same": 0, "diff": 0, "new": 0, "diff_bytes": 0, "delta_bytes": 0, "undeltaed": 0}
    for name, data in served.items():
        if name not in base:
            result["new"] += 1
            result["diff_bytes"] += len(data)
            result["delta_bytes"] += zsize(data)
        elif base[name] == data:
            result["same"] += 1
        else:
            result["diff"] += 1
            result["diff_bytes"] += len(data)
            if len(data) <= MAX_DELTA_STREAM:
                result["delta_bytes"] += min(len(chunkdelta.make(base[name], data)), zsize(data))
            else:
                result["delta_bytes"] += big_stream_cost(base_env, served_env)
    return result


# The measurement of row `name` against one base file.
# It has an `error` entry when a file is not a Unity bundle (a video, audio, an odd container).
def measure_one(name: str, size: int, base_path: str, served: str) -> Dict[str, Any]:
    res: Dict[str, Any] = {"name": name, "size": size, "base_size": os.path.getsize(base_path)}
    try:
        base_objects, base_streams, base_file, base_env = objects_of(base_path)
        served_objects, served_streams, served_file, served_env = objects_of(served)
    except Exception as error:
        res["error"] = "%s: %s" % (type(error).__name__, str(error)[:80])
        return res
    res.update(compare_objects(base_objects, served_objects), objects=len(served_objects))
    res["streams"] = compare_streams(base_streams, served_streams, base_env, served_env)
    res["header_same"] = (base_file.version == served_file.version and base_file.flags == served_file.flags) if hasattr(base_file, "flags") else None
    return res


# The cost of a measurement: the object delta plus the stream delta.
def cost(m: Dict[str, Any]) -> int:
    return m["ship_delta"] + m["streams"]["delta_bytes"]


# The measurement of row `name` against every candidate base pool of the row, keeping the cheapest.
def measure(dev: build_payload.Dev, target: str, name: str, row: Dict[str, Any]) -> Dict[str, Any]:
    best: Optional[Dict[str, Any]] = None
    served = build_payload.served_path(target, name)
    for candidate in (row.get("bases") or [{"pool": row["base_pool"]}])[:MAX_CANDIDATES]:
        m = measure_one(name, row["size"], build_payload.base_ref(dev, candidate["pool"], name)[0], served)
        if "error" in m:
            best = best or m
            continue
        m["base_pool"] = candidate["pool"]
        if best is None or "error" in best or cost(m) < cost(best):
            best = m
    assert best is not None
    return best


# Prints one result line.
def print_result(m: Dict[str, Any]) -> None:
    if "error" in m:
        print("%-34s %9d B  ERROR %s" % (m["name"][:34], m["size"], m["error"]), flush=True)
        return
    print("%-34s %9d B | objs %5d same %5d chg %4d new %4d rm %3d | ship raw %9d zlib %9d delta %9d | streams %s | hdr %s" % (
        m["name"][:34], m["size"], m["objects"], m["same"], m["changed"], m["new"], m["removed"], m["ship_raw"], m["ship_zlib"], m["ship_delta"], m["streams"], m["header_same"]), flush=True)


# Measures every patch row of the recipe named on the command line and writes the results as JSON, smallest rows first.
def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Measure the patch rows of a recipe")
    parser.add_argument("recipe")
    parser.add_argument("--target", required=True, choices=["global", "cn", "ios"])
    parser.add_argument("--out", default="measure_patch_rows.json")
    args = parser.parse_args(argv)
    with open(args.recipe) as handle:
        recipe = json.load(handle)
    dev = build_payload.Dev(args.target)
    results: List[Dict[str, Any]] = []
    for name, row in sorted(((n, r) for n, r in recipe.items() if r["action"] == "patch"), key=lambda kv: kv[1]["size"]):
        results.append(measure(dev, args.target, name, row))
        print_result(results[-1])
        with open(args.out, "w") as handle:
            json.dump(results, handle)
    ok = [m for m in results if "error" not in m]
    print("TOTAL %d rows measured, %d errors | ship raw %.2f MB zlib %.2f MB delta %.2f MB | stream diff %.2f MB" % (
        len(ok), len(results) - len(ok), sum(m["ship_raw"] for m in ok) / 1e6, sum(m["ship_zlib"] for m in ok) / 1e6,
        sum(m["ship_delta"] for m in ok) / 1e6, sum(m["streams"]["diff_bytes"] for m in ok) / 1e6))


if __name__ == "__main__":
    main()
