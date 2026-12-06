# Proves that an installer can rebuild a served `patch` bundle BYTE FOR BYTE.
# It starts from the player's own base bundle and a per-node delta.
# For each row name prefix given it reads the base bundle's nodes with UnityPy (any compression, UnityCN included).
# It deltas each served node against its base node (chunkdelta) and applies the delta.
# It writes the plain container (plainbundle.write_plain) and compares the md5 with the recipe row.
# On 2026-12-05, 36 of 36 Global rows rebuilt with the right md5.
# Those are every patch row except the raw config 5d591fc0 and the three Lua packs.
# Run it where UnityPy is installed (WSL here).
# Usage: python rebuild_check.py <recipe.json> --target <global|cn|ios> [--measure measure.json] <row name prefix>...
from typing import Any, Dict, List, Optional, Tuple
import argparse
import hashlib
import json
import os
import sys
import time

import UnityPy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import chunkdelta
import plainbundle

import build_payload
import devpaths

UnityPy.set_assetbundle_decrypt_key(bytes.fromhex(devpaths.UNITY_KEY_HEX))

# A served node that differs from its base and is bigger than this is not deltaed by this check.
# The pure-Python delta is too slow on it.
MAX_NODE = int(os.environ.get("BB_MAXNODE", "30000000"))


# {node name: bytes} of the bundle at `path`: its serialized files and stream files, read through UnityPy.
def base_nodes(path: str) -> Dict[str, bytes]:
    out: Dict[str, bytes] = {}
    env: Any = UnityPy.load(path)
    for name, node in env.file.files.items():
        reader = getattr(node, "reader", node)
        out[name] = bytes(reader.bytes) if hasattr(reader, "bytes") else bytes(node.read())
    return out


# The delta of each served node against `base`: (name, flags, ("raw", bytes) | ("same",) | ("delta", bytes)).
def make_deltas(served_nodes: List[Tuple[str, int, bytes]], base: Dict[str, bytes]) -> List[Tuple[str, int, Tuple[Any, ...]]]:
    deltas: List[Tuple[str, int, Tuple[Any, ...]]] = []
    for path, flags, content in served_nodes:
        old = base.get(path)
        if old is None:
            deltas.append((path, flags, ("raw", content)))
        elif old == content:
            deltas.append((path, flags, ("same",)))
        elif len(content) > MAX_NODE:
            print("  node %s differs from its base and is %d MB: not deltaed by this check" % (path[:20], len(content) // 1_000_000))
            deltas.append((path, flags, ("raw", content)))
        else:
            deltas.append((path, flags, ("delta", chunkdelta.make(old, content))))
    return deltas


# The bundle bytes rebuilt from the base nodes and the deltas, written in the container format `header` describes.
def apply_deltas(header: Dict[str, Any], deltas: List[Tuple[str, int, Tuple[Any, ...]]], base: Dict[str, bytes]) -> bytes:
    nodes = []
    for path, flags, delta in deltas:
        content = delta[1] if delta[0] == "raw" else base[path] if delta[0] == "same" else chunkdelta.apply(base[path], delta[1])
        nodes.append((path, flags, content))
    return plainbundle.write_plain(header["version"], header["unity_ver"], header["unity_rev"], nodes, header["block_flags"])


# Rebuilds recipe row `name` for `target` and prints whether its md5 matches.
# `measure` maps a row to its measured cheapest base pool.
def run(dev: build_payload.Dev, target: str, name: str, row: Dict[str, Any], measure: Dict[str, str]) -> None:
    served = build_payload.read_bytes(build_payload.served_path(target, name))
    header, served_nodes = plainbundle.read_plain(served)
    started = time.time()
    base_path, _ = build_payload.base_ref(dev, build_payload.best_pool(measure, name, row), name)
    base = base_nodes(base_path)
    read_time = time.time() - started
    started = time.time()
    deltas = make_deltas(served_nodes, base)
    make_time = time.time() - started
    started = time.time()
    out = apply_deltas(header, deltas, base)
    ok = hashlib.md5(out).hexdigest().upper() == row["md5"]
    size = sum(len(d[1]) for _, _, d in deltas if len(d) > 1)
    print("%-12s %9d B nodes %d delta %8d B | read %.1fs make %.1fs apply %.1fs | md5 %s" % (
        name[:10], len(served), len(served_nodes), size, read_time, make_time, time.time() - started, "MATCH" if ok else "DIFFERENT"))


# Checks the rows whose names start with the prefixes given on the command line.
def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Rebuild patch rows byte for byte from the player's base bundles")
    parser.add_argument("recipe")
    parser.add_argument("--target", required=True, choices=["global", "cn", "ios"])
    parser.add_argument("--measure", help="measure_rows.py output: the cheapest base pool per row")
    parser.add_argument("prefixes", nargs="+")
    args = parser.parse_args(argv)
    with open(args.recipe) as handle:
        recipe = json.load(handle)
    measure: Dict[str, str] = {}
    if args.measure:
        with open(args.measure) as handle:
            measure = {m["name"]: m["base_pool"] for m in json.load(handle) if "base_pool" in m}
    dev = build_payload.Dev(args.target)
    for prefix in args.prefixes:
        name = next(n for n in recipe if n.startswith(prefix))
        run(dev, args.target, name, recipe[name], measure)


if __name__ == "__main__":
    main()
