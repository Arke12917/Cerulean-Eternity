# An object-level patch of a UnityPy-built bundle: the raw config bundle (5d591fc0..., 13,905 objects, 105 MB).
# The served bundle was produced by editing the player's original bundle with UnityPy.
# Object text was replaced and new TextAssets were copied from a sibling object.
# The AssetBundle object's container was extended, then the bundle was saved with packer='none'.
# So the patch is object-level and the rebuild replays it.
# It loads the original, replaces the raw bytes of the changed objects, adds the new objects and saves the same way.
# A whole-node byte delta (chunkdelta) is not usable here.
# It indexes every 8-byte window of the base, about 100 million entries in Python.
# The spike's by-name hunks (docs/installer-spike/sp3) are NOT used.
# 13,905 objects carry only 3,948 distinct names, so by-name comparison collapses objects.
# The pair make / apply matches objects by path id.
# The patch is [("delta", pid, chunkdelta bytes) | ("new", pid, type_id, raw bytes)] in served object order.
# The pair make_by_path / apply_by_path does the same for a base whose object ids are numbered DIFFERENTLY.
# The hybrid iOS root serves a file built from the Android numbering, and every path_id is a per-build 64-bit hash.
# Objects are matched through the AssetBundle container path (path -> path_id).
# The patch carries the served numbering (a path / path_id list) and a chunkdelta of the AssetBundle object.
# It also holds the changed objects as deltas and the new ones whole.
# The apply function re-numbers the base's objects and writes them in the served (sorted) order.
# A DONOR bundle is optional in every function: the player's CN copy of the same bundle.
# A NEW object whose container path exists in the donor is stored as ("donor", id, type, path) when byte-identical.
# When it is an edited copy (CN text adapted for Global) it is stored as ("donordelta", id, type, path, delta).
# Only objects with no CN counterpart (our own) are stored whole.
# That keeps CN-origin text out of the payload: the installer reads it from the player's own CN files.
# Run in WSL (UnityPy + the UnityCN key). Patches contain only our own bytes plus deltas, never the original text.
from typing import Any, Dict, List, Optional, Tuple
import copy
import os
import sys

import UnityPy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chunkdelta
from packfile import UNITYCN_KEY, Source

# UnityPy needs the game's bundle key to read the bundles.
UnityPy.set_assetbundle_decrypt_key(UNITYCN_KEY)
# A donor delta is used only when it is under this fraction of the object.
# A bigger one saves too little to be worth the extra input.
DONOR_MAX = 0.5
# An object of this many bytes or more is stored whole instead of as a delta.
# Chunkdelta indexes every 8-byte window of its base, which is too slow for such sizes.
DELTA_LIMIT = 8_000_000

# One patch operation, a tuple whose first item names the kind (delta, new, donor, donordelta).
Op = Tuple[Any, ...]


# {path_id: object} of a loaded bundle.
def _objects(env: Any) -> Dict[int, Any]:
    return {o.path_id: o for o in env.objects}


# (AssetBundle object, {container path: path_id}, [(path, path_id)] in container order).
def _container(env: Any) -> Tuple[Any, Dict[str, int], List[Tuple[str, int]]]:
    ab = next(o for o in env.objects if o.type.name == "AssetBundle")
    entries = [(k, v["asset"]["m_PathID"]) for k, v in ab.read_typetree()["m_Container"]]
    return ab, dict(entries), entries


# {container path: raw bytes} of the donor bundle (a path or bytes), or {} when there is none.
def _donor_raw(donor: Optional[Source]) -> Dict[str, bytes]:
    if donor is None:
        return {}
    env = UnityPy.load(donor)
    _, m, _ = _container(env)
    objs = _objects(env)
    return {p: objs[pid].get_raw_data() for p, pid in m.items()}


# The op that stores a new object (id `key`, type `type_value`, bytes `raw`, container `path`).
# A donor reference, a donor delta or the whole bytes.
def _new_op(key: Any, type_value: int, raw: bytes, path: Optional[str], donor: Dict[str, bytes]) -> Op:
    d = donor.get(path) if path is not None else None
    if d is not None:
        if d == raw:
            return ("donor", key, type_value, path)
        delta = chunkdelta.make(d, raw)
        if len(delta) < len(raw) * DONOR_MAX:
            return ("donordelta", key, type_value, path, delta)
    return ("new", key, type_value, raw)


# (type_value, raw bytes) of a new-object op, resolving donor references.
def _new_raw(op: Op, donor: Dict[str, bytes]) -> Tuple[int, bytes]:
    if op[0] == "new":
        return op[2], op[3]
    if op[0] == "donor":
        return op[2], donor[op[3]]
    return op[2], chunkdelta.apply(donor[op[3]], op[4])


# The patch (a list of ops) turning the bundle at `base_path` into the one at `served_path`, with objects matched by path id.
# A served object the base lacks is a new op; a changed one is a delta.
# An object the served bundle dropped is an error, because replay cannot remove one.
def make(base_path: str, served_path: str, donor_path: Optional[str] = None) -> List[Op]:
    base = _objects(UnityPy.load(base_path))
    served = UnityPy.load(served_path)
    donor = _donor_raw(donor_path)
    _, smap, _ = _container(served)
    spath = {pid: path for path, pid in smap.items()}
    served_objects = _objects(served)
    patch: List[Op] = []
    for pid, o in served_objects.items():
        raw = o.get_raw_data()
        if pid not in base:
            patch.append(_new_op(pid, o.type.value, raw, spath.get(pid), donor))
        else:
            braw = base[pid].get_raw_data()
            if braw != raw:
                patch.append(("delta", pid, chunkdelta.make(braw, raw) if len(raw) < DELTA_LIMIT else raw))
    removed = [p for p in base if p not in served_objects]
    assert not removed, "objects removed: %d" % len(removed)
    return patch


# The served bundle's bytes: the base bundle at `base_path` with the ops of `patch` replayed (UnityPy save, packer='none').
# The donor bundle is only read when an op refers to it.
def apply(base_path: Source, patch: List[Op], donor_path: Optional[Source] = None) -> bytes:
    env = UnityPy.load(base_path)
    sf = next(iter(env.file.files.values()))
    donor = _donor_raw(donor_path) if any(o[0].startswith("donor") for o in patch) else {}
    templates: Dict[int, Any] = {}
    for o in env.objects:
        templates.setdefault(o.type.value, o)
    for op in patch:
        if op[0] == "delta":
            o = sf.objects[op[1]]
            o.set_raw_data(chunkdelta.apply(o.get_raw_data(), op[2]))
        else:
            pid = op[1]
            type_value, raw = _new_raw(op, donor)
            obj = copy.copy(templates[type_value])
            obj.path_id = pid
            sf.objects[pid] = obj
            obj.set_raw_data(raw)
    return env.file.save(packer="none")


# The patch for a base whose object ids are numbered differently.
# Objects are matched through the AssetBundle container path instead of the path id.
def make_by_path(base_path: str, served_path: str, donor_path: Optional[str] = None) -> Dict[str, Any]:
    benv, senv = UnityPy.load(base_path), UnityPy.load(served_path)
    donor = _donor_raw(donor_path)
    bab, bmap, _ = _container(benv)
    sab, smap, sentries = _container(senv)
    bobjs, sobjs = _objects(benv), _objects(senv)
    ops: List[Op] = []
    patch: Dict[str, Any] = {"ab_pid": sab.path_id, "ab_delta": chunkdelta.make(bab.get_raw_data(), sab.get_raw_data()), "entries": sentries, "ops": ops}
    for path, spid in smap.items():
        raw = sobjs[spid].get_raw_data()
        if path not in bmap:
            ops.append(_new_op(path, sobjs[spid].type.value, raw, path, donor))
        else:
            braw = bobjs[bmap[path]].get_raw_data()
            if braw != raw:
                ops.append(("delta", path, chunkdelta.make(braw, raw)))
    assert not [p for p in bmap if p not in smap], "container paths removed"
    assert len(sobjs) == len(smap) + 1, "objects outside the container"
    return patch


# The served bundle's bytes from the base at `base_path` and a patch made by make_by_path.
# Re-numbers the base's objects and writes them in sorted order.
# New objects are copies of a TextAsset of the base, because every new object of this bundle is one.
def apply_by_path(base_path: Source, patch: Dict[str, Any], donor_path: Optional[Source] = None) -> bytes:
    env = UnityPy.load(base_path)
    donor = _donor_raw(donor_path) if any(o[0].startswith("donor") for o in patch["ops"]) else {}
    sf = next(iter(env.file.files.values()))
    bab, bmap, _ = _container(env)
    bobjs = _objects(env)
    template = next(o for o in env.objects if o.type.name == "TextAsset")
    ops = {op[1]: op for op in patch["ops"]}
    new_objects: Dict[int, Any] = {}
    for path, spid in patch["entries"]:
        if path in bmap:
            o = bobjs[bmap[path]]
            if path in ops:
                o.set_raw_data(chunkdelta.apply(o.get_raw_data(), ops[path][2]))
        else:
            o = copy.copy(template)
            o.set_raw_data(_new_raw(ops[path], donor)[1])
        o.path_id = spid
        new_objects[spid] = o
    bab.set_raw_data(chunkdelta.apply(bab.get_raw_data(), patch["ab_delta"]))
    bab.path_id = patch["ab_pid"]
    new_objects[patch["ab_pid"]] = bab
    sf.objects.clear()
    for pid in sorted(new_objects):
        sf.objects[pid] = new_objects[pid]
    return env.file.save(packer="none")
