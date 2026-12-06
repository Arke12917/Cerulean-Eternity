# Rebuilds a served Lua pack (a luagame / luabehavior / luaconfig bundle).
# It is byte for byte the player's own pack of the same name, patched. The steps are: 1.
# Chunks: every Lua chunk of the served pack is the base chunk unchanged, a chunkdelta against it, or a whole new chunk of ours.
# 2. Pack: the chunks are joined, LZMA-compressed and RC4-encrypted inside the BASE pack's container (packfile.Pack.build). 3.
# Container fix: the served container can differ from the base's, for example a pack built from another platform's file.
# Then a chunkdelta of the whole serialized node (rebuilt against served, a few hundred bytes) is shipped.
# It also absorbs the payload shift. 4.
# The bundle is written with plainbundle.write_plain, using the served container header and block flags.
# A DONOR pack is optional: the player's CN copy of the same pack.
# A chunk the base pack lacks is then stored as a reference to the same chunk in the donor.
# Or it is stored as a donor delta (an edited CN chunk).
# So CN-origin Lua text is read from the player's own CN files and only our own chunks are shipped. Run in WSL (~/venv-unity).
# The RC4 key comes from the game: the installer extracts it from the player's own files.
from typing import Any, Dict, Optional
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chunkdelta
import plainbundle
from packfile import Chunks, Pack, Source

# A donor delta is used only when it is smaller than this fraction of the chunk.
# A bigger one saves too little to be worth the extra input.
DONOR_MAX = 0.5
# The container header fields a patch keeps, which write_plain needs to write the same container again.
HEADER_KEYS = ("version", "unity_ver", "unity_rev", "block_flags")



# The bundle bytes of `base`'s container holding `chunks`, built in a temporary folder that is removed afterwards.
def _rebuild(base: Pack, chunks: Chunks) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        return base.build(chunks, os.path.join(tmp, "p.ab"))


# The pack at `donor_path` as {chunk name: bytes}, or an empty dictionary when there is no donor.
def _donor_map(donor_path: Optional[Source], key: bytes) -> Dict[str, bytes]:
    return dict(Pack(donor_path, key).chunks) if donor_path else {}


# Fills `patch` with how the chunk `name` (served body `body`) is rebuilt.
# Unchanged, a delta, a donor reference, a donor delta or whole.
def _classify(patch: Dict[str, Any], name: str, body: bytes, bmap: Dict[str, bytes], dmap: Dict[str, bytes]) -> None:
    if name not in bmap:
        d = dmap.get(name)
        if d == body:
            patch["donor"].append(name)
        elif d is not None and len(chunkdelta.make(d, body)) < len(body) * DONOR_MAX:
            patch["donor_delta"][name] = chunkdelta.make(d, body)
        else:
            patch["whole"][name] = body
    elif bmap[name] != body:
        patch["delta"][name] = chunkdelta.make(bmap[name], body)


# The patch (a dictionary, bytes inside) that turns the base pack at `base_path` into the served pack at `served_path`.
# `key` is the RC4 key.
# `donor_path` is the optional CN copy described at the top.
def make(base_path: str, served_path: str, key: bytes, donor_path: Optional[str] = None) -> Dict[str, Any]:
    base, target = Pack(base_path, key), Pack(served_path, key)
    bmap = dict(base.chunks)
    dmap = _donor_map(donor_path, key)
    patch: Dict[str, Any] = {"order": [n for n, _ in target.chunks], "delta": {}, "whole": {}, "donor": [], "donor_delta": {}}
    for name, body in target.chunks:
        _classify(patch, name, body, bmap, dmap)
    data = _rebuild(base, target.chunks)
    _, mine = plainbundle.read_plain(data)
    with open(served_path, "rb") as fh:
        sh, snodes = plainbundle.read_plain(fh.read())
    assert len(mine) == len(snodes) == 1, "one serialized file expected"
    patch["node_delta"] = chunkdelta.make(mine[0][2], snodes[0][2])
    patch["header"] = {k: sh[k] for k in HEADER_KEYS}
    patch["node"] = (snodes[0][0], snodes[0][1])
    return patch


# The served bundle's bytes, rebuilt from the base pack at `base_path` and the `patch` made by make.
# `key` is the RC4 key and `donor_path` the optional donor.
# The donor pack is only read when the patch refers to it.
def apply(base_path: Source, patch: Dict[str, Any], key: bytes, donor_path: Optional[Source] = None) -> bytes:
    base = Pack(base_path, key)
    bmap = dict(base.chunks)
    dmap = _donor_map(donor_path if (patch.get("donor") or patch.get("donor_delta")) else None, key)
    chunks: Chunks = []
    for name in patch["order"]:
        if name in patch["whole"]:
            chunks.append((name, patch["whole"][name]))
        elif name in patch.get("donor", ()):
            chunks.append((name, dmap[name]))
        elif name in patch.get("donor_delta", ()):
            chunks.append((name, chunkdelta.apply(dmap[name], patch["donor_delta"][name])))
        elif name in patch["delta"]:
            chunks.append((name, chunkdelta.apply(bmap[name], patch["delta"][name])))
        else:
            chunks.append((name, bmap[name]))
    _, mine = plainbundle.read_plain(_rebuild(base, chunks))
    node = chunkdelta.apply(mine[0][2], patch["node_delta"])
    h = patch["header"]
    return plainbundle.write_plain(h["version"], h["unity_ver"], h["unity_rev"], [(patch["node"][0], patch["node"][1], node)], h["block_flags"])


# The number of bytes the patch ships (deltas, whole chunks, donor deltas and the node delta), to judge how small it is.
def size(patch: Dict[str, Any]) -> int:
    parts = (patch["delta"], patch["whole"], patch.get("donor_delta", {}))
    return sum(len(v) for part in parts for v in part.values()) + len(patch["node_delta"])
