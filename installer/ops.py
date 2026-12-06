# The engine's apply side: turns one payload row into the bytes of one output file, given the player's inputs.
# Each function takes the row (JSON from payload.py) and the payload reader.
# It also takes a `fetch(md5, size)` callback.
# That returns the bytes of the player's input file with that content, or raises Missing.
# The caller always checks the result against the row's md5 and size.
# So a wrong input or a wrong tool version can never produce a silently different file.
# It needs UnityPy, which reads the player's own bundles whatever their compression or UnityCN encryption.
from typing import Any, Callable, Dict, List, Optional, Tuple
import os
import sys

import UnityPy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import addressfix
import chunkdelta
import composed
import packpatch
import payload
import plainbundle
import rawconfig
from packfile import UNITYCN_KEY

# UnityPy needs the UnityCN bundle cipher key, which is the same for every build of this game.
UnityPy.set_assetbundle_decrypt_key(UNITYCN_KEY)

# One payload row, as it is stored in the index.
Row = Dict[str, Any]
# A function that returns the bytes of the player's file with a given md5 and size.
Fetch = Callable[[str, int], bytes]


# Raised when an input file a row needs is not among the player's inputs.
class Missing(Exception):
    pass


# {node name: bytes} of a bundle: its serialized files and stream files, decompressed and decrypted by UnityPy.
def bundle_nodes(data: bytes) -> Dict[str, bytes]:
    env = UnityPy.load(data)
    out: Dict[str, bytes] = {}
    for name, f in env.file.files.items():
        rd = getattr(f, "reader", f)
        out[name] = bytes(rd.bytes) if hasattr(rd, "bytes") else bytes(f.read())
    return out


# The bytes of the first of the row's candidate bases the player has (the payload lists them cheapest first).
# Raises Missing naming all of them.
def _base(row: Row, fetch: Fetch) -> bytes:
    for md5, size, _pool in row["bases"]:
        try:
            return fetch(md5, size)
        except Missing:
            continue
    raise Missing("one of: " + ", ".join("%s (%s)" % (m[:8], p) for m, _, p in row["bases"]))


# The container header of a row as the arguments write_plain takes after the nodes.
def _write(row: Row, nodes: List[Tuple[str, int, bytes]]) -> bytes:
    h = row["header"]
    return plainbundle.write_plain(h["version"], h["unity_ver"], h["unity_rev"], nodes, h["block_flags"])


# The bundle of a "delta" row: its nodes are the base's own, a delta of the base's, or whole, as each node's op says.
def apply_delta(row: Row, fetch: Fetch, rd: payload.Reader) -> bytes:
    base = bundle_nodes(_base(row, fetch))
    nodes = []
    for n in row["nodes"]:
        if n["op"] == "same":
            c = base[n["p"]]
        elif n["op"] == "delta":
            c = chunkdelta.apply(base[n["p"]], rd.blob(n["b"]))
        else:
            c = rd.blob(n["b"])
        nodes.append((n["p"], n["f"], c))
    return _write(row, nodes)


# The patched address bundle.
# The player's original, where the objects the row names the delta gives our LAN-patched object.
# Its url fields are set to `url`.
# UnityPy writes the serialized file again, so the object table, sizes and padding follow; every other node is the base's own.
def apply_address(row: Row, fetch: Fetch, rd: payload.Reader, url: str) -> bytes:
    raw = _base(row, fetch)
    base = bundle_nodes(raw)
    files = UnityPy.load(raw).file.files
    nodes = []
    for n in row["nodes"]:
        if n["op"] == "urls":
            f = files[n["p"]]
            for pid, delta, fields in n["objects"]:
                o = f.objects[pid]
                o.set_raw_data(addressfix.apply(chunkdelta.apply(o.get_raw_data(), rd.blob(delta)), fields, url))
            c = bytes(f.save())
        else:
            c = base[n["p"]]
        nodes.append((n["p"], n["f"], c))
    return _write(row, nodes)


# The player's CN copy of the same bundle, or None when the row has no donors.
def _donor(row: Row, fetch: Fetch) -> Optional[bytes]:
    return _base({"bases": row["donors"]}, fetch) if row.get("donors") else None


# The bundle of a "pack" row (a Lua pack), rebuilt by packpatch with the RC4 `key`.
def apply_pack(row: Row, fetch: Fetch, rd: payload.Reader, key: bytes) -> bytes:
    return packpatch.apply(_base(row, fetch), payload.dec(rd, row["patch"]), key, _donor(row, fetch))


# The bundle of a "raw" row (the raw config bundle), rebuilt by rawconfig.
# The row's mode says how objects are matched (by path id or by container path).
def apply_raw(row: Row, fetch: Fetch, rd: payload.Reader) -> bytes:
    base, donor, patch = _base(row, fetch), _donor(row, fetch), payload.dec(rd, row["patch"])
    if row["mode"] == "pid":
        return rawconfig.apply(base, patch, donor)
    return rawconfig.apply_by_path(base, patch, donor)


# The serialized-file node of a source bundle, loaded on first use; the keys are "MD5:size" strings.
class _SourceNodes(Dict[str, bytes]):
    # `fetch` returns the bytes of the player's file with a given md5 and size.
    def __init__(self, fetch: Fetch) -> None:
        super().__init__()
        self.fetch = fetch    # How to get the bytes of a source bundle from its md5 and size.

    # Loads the node of the bundle named by `key` the first time it is asked for, then remembers it.
    def __missing__(self, key: str) -> bytes:
        md5, size = key.split(":")
        env = UnityPy.load(self.fetch(md5, int(size)))
        self[key] = composed.serialized_node(env)[1]
        return self[key]


# The bundle of a "compose" row: literal blobs of the payload plus references into the player's own source bundles.
def apply_compose(row: Row, fetch: Fetch, rd: payload.Reader) -> bytes:
    nodes = []
    for n in row["nodes"]:
        segs = [("lit", rd.blob(s[1])) if s[0] == "lit" else ("ref", "%s:%d" % (s[1], s[2]), s[3], s[4]) for s in n["segs"]]
        nodes.append((n["p"], n["f"], segs))
    return composed.apply({"header": row["header"], "nodes": nodes}, _SourceNodes(fetch))
