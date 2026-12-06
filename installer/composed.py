# Rebuilds a served bundle that is mostly REUSED game objects.
# Ship only what is ours and take the rest by reference from the player's own bundles.
# A served "new" bundle (Black Florence effects, material libraries ...) is a serialized file.
# Its objects are mostly byte-identical to objects of existing game bundles.
# The node bytes of the served bundle are cut into segments.
# An object that exists byte for byte in a source bundle becomes a REF: source bundle name, offset in that bundle's node, length.
# Everything else (header, type tree, object table, our own objects) becomes LITERAL bytes.
# The patch holds the literals and the refs; the player's source bundles supply the rest.
# The container is then written with plainbundle.write_plain, like the other served bundles.
# All 40 of them and these use the same plain layout.
# Run in WSL (~/venv-unity). It is a dev-machine tool: the installers get the source bundles from the player's pools.
from typing import Any, Dict, List, Tuple
import hashlib
import os
import sys
import zlib

import UnityPy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plainbundle
from packfile import UNITYCN_KEY

# UnityPy needs the game's bundle key to read the source bundles.
UnityPy.set_assetbundle_decrypt_key(UNITYCN_KEY)
# An object shorter than this many bytes is cheaper as a literal than as a reference with its name, offset and length.
MIN_REF = 64
# The container header fields a patch keeps, which write_plain needs to write the same container again.
HEADER_KEYS = ("version", "unity_ver", "unity_rev", "block_flags")

# A segment is ("lit", bytes) or ("ref", source bundle name, offset, length); a patch node is (path, flags, [segments]).
Segment = Tuple[Any, ...]


# (name, node bytes) of the bundle's serialized file: the first node that is not a .resS stream and has a reader.
def serialized_node(env: Any) -> Tuple[str, bytes]:
    for name, f in env.file.files.items():
        if not name.endswith(".resS") and hasattr(f, "reader"):
            return name, bytes(f.reader.bytes)
    raise ValueError("no serialized file")


# ({(size, sha1): (bundle name, offset)} over all objects of the source bundles that are long enough, {name: node bytes}).
# `sources` is {bundle name: path}; the first bundle that has an object wins, so the result does not depend on dictionary luck.
def index_sources(sources: Dict[str, str]) -> Tuple[Dict[Tuple[int, bytes], Tuple[str, int]], Dict[str, bytes]]:
    index: Dict[Tuple[int, bytes], Tuple[str, int]] = {}
    nodes: Dict[str, bytes] = {}
    for name, path in sources.items():
        env = UnityPy.load(path)
        _, node = serialized_node(env)
        nodes[name] = node
        for o in env.objects:
            if o.byte_size >= MIN_REF:
                index.setdefault((o.byte_size, hashlib.sha1(node[o.byte_start:o.byte_start + o.byte_size]).digest()), (name, o.byte_start))
    return index, nodes


# The patch of the served bundle at `served_path`: its header fields and its nodes cut into literal and reference segments.
# `index` is the first result of index_sources; only the serialized node is cut, every other node is one literal.
def make(served_path: str, index: Dict[Tuple[int, bytes], Tuple[str, int]]) -> Dict[str, Any]:
    with open(served_path, "rb") as fh:
        hdr, nodes = plainbundle.read_plain(fh.read())
    env = UnityPy.load(served_path)
    _, node = serialized_node(env)
    cuts = sorted((o.byte_start, o.byte_size) for o in env.objects)
    segs: List[Segment] = []
    pos = 0
    for start, size in cuts:
        src = index.get((size, hashlib.sha1(node[start:start + size]).digest())) if size >= MIN_REF else None
        if src is None:
            continue
        if start > pos:
            segs.append(("lit", node[pos:start]))
        segs.append(("ref", src[0], src[1], size))
        pos = start + size
    if pos < len(node):
        segs.append(("lit", node[pos:]))
    out_nodes = [(path, flags, segs if content == node else [("lit", content)]) for path, flags, content in nodes]
    return {"header": {k: v for k, v in hdr.items() if k in HEADER_KEYS}, "nodes": out_nodes}


# The bundle bytes built from `patch`; `nodes` maps a source bundle name to that bundle's decompressed serialized node.
def apply(patch: Dict[str, Any], nodes: Dict[str, bytes]) -> bytes:
    built = []
    for path, flags, segs in patch["nodes"]:
        built.append((path, flags, b"".join(s[1] if s[0] == "lit" else nodes[s[1]][s[2]:s[2] + s[3]] for s in segs)))
    h = patch["header"]
    return plainbundle.write_plain(h["version"], h["unity_ver"], h["unity_rev"], built, h["block_flags"])


# (literal bytes, their zlib size, reference count, referenced bytes) of a patch, to judge how much of the bundle is reused.
def stats(patch: Dict[str, Any]) -> Tuple[int, int, int, int]:
    lit = [s[1] for _, _, segs in patch["nodes"] for s in segs if s[0] == "lit"]
    refs = [s for _, _, segs in patch["nodes"] for s in segs if s[0] == "ref"]
    return sum(map(len, lit)), len(zlib.compress(b"".join(lit), 9)), len(refs), sum(s[3] for s in refs)
