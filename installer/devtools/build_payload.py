# Builds one installer data file (a `.bbp`, see payload.py) for a target.
# Its inputs are the recipe, this machine's originals and the served files.
# Run it where UnityPy is installed (WSL here).
# Every row of the recipe becomes one of these kinds.
# `copy` holds only the md5, because the player's own file is copied.
# `patch` becomes a delta, a pack or a raw-config row.
# `new` becomes a compose row (reused game objects) or a ship row (our own art).
# The base of a patch row is the pool `measure_<target>.json` found cheapest, else the recipe's `base_pool`.
# The payload holds no game bytes except deltas, literals of our own objects and shipped files.
# OPEN: CN-origin objects inside the raw-config, luabehavior and luaconfig patches are still shipped here.
# They are not yet taken from the player's CN install (docs/deployment-and-installer-plan.md in the Alive_Beacon repo).
# Usage: python build_payload.py <global|cn|ios> --out payload_X.bbp --luakey key.bin [--only PREFIX ...] [--limit N]
from typing import Any, Dict, List, Optional, Protocol, Tuple
import argparse
import hashlib
import json
import os
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import addressfix
import chunkdelta
import composed
import ops
import packpatch
import payload as payload_mod
import plainbundle
import rawconfig
import urlfix
import ziprecipe

import check_payload
import devpaths
import recipe as recipe_mod

# The three Lua packs (luagame, luabehavior, luaconfig) that are patched as packs.
PACKS = ("71b12531d9b9cfa36956f94bbdffb590.ab", "4f095a943dde518f607197f8697e862c.ab", "eb6c803368441cf46b616f2008ca930c.ab")
# The raw config bundle, patched object by object.
RAW = "5d591fc0e0caccd96ce6d5299949ea85.ab"
# The server address bundle (the game's `gameconfigs.prefab`), see addressfix.py.
ADDR = "6712a05740da999dbb9427c4fbb05d64.ab"
# The development LAN server our served copies point at.
# The url fields of the address bundle are learned from them.
LAN_SERVER = "192.168.0.115"
# The real server (section 2a of the deployment plan): what a payload writes unless the player gives another.
DEFAULT_SERVER = "52.56.233.31"
# The player's own pools of each target.
# In `update` mode copies out of these are not written, because the player already has them where the game runs.
INSTALL_POOLS: Dict[str, List[str]] = {"global": ["global_files"], "cn": ["cn_files", "cn_apk"], "ios": ["ios_device", "ios_ipa"]}
# A bundle node bigger than this that differs from its base is shipped whole, because the pure-Python delta is too slow on it.
MAXNODE = int(os.environ.get("BB_MAXNODE", "60000000"))
# How many source bundles a composed row may take objects from; the richest ones win.
COMPOSE_SOURCES = 12
# The fewest reused objects a new row needs to be composed from the player's files instead of shipped.
COMPOSE_MIN_OBJECTS = 3
# The engine version that has the IPA step (install.ENGINE_VERSION); an older installer would skip that step without a word.
IPA_MIN_INSTALLER = 2
# The update-server port written into the APK's SDK host string, for the targets whose APK holds one.
SERVER_PORTS = {"cn": 8444}
# The container fields kept from a served bundle's header.
HEADER_KEYS = ("version", "unity_ver", "unity_rev", "block_flags")
# The APKs this project builds per target, relative to the dev root.
# Each is (file name, label, the ORIGINAL apk, our patched reference apk).
# The references are the picker builds: import hook, address gate, folder chooser and All files access.
# Global's base and asset pack come from out_picker_g, its config split (native libs) is unchanged since 2026-11-11.
# CN's single APK comes from out_picker_cn.
APKS: Dict[str, List[Tuple[str, str, str, str]]] = {
    "global": [
        ("base.apk", "Global base", "GLOBAL Orignal Files/com.glohow.global.blackbeacon.apk", "importhook_work/out_picker_g/base.apk"),
        ("split_config.arm64_v8a.apk", "Global config split", "GLOBAL Orignal Files/config.arm64_v8a.apk",
         "verlabel_out/install_global/split_config.arm64_v8a.apk"),
        ("split_UnityDataAssetPack.apk", "Global asset pack", "GLOBAL Orignal Files/UnityDataAssetPack.apk",
         "importhook_work/out_picker_g/split_UnityDataAssetPack.apk"),
    ],
    "cn": [("BlackBeacon_CN.apk", "CN base", "CN Original FIles/FROM_DEVICE/cn_base_1.2.221.apk", "importhook_work/out_picker_cn/BlackBeacon_CN_picker_icons.apk")],
    "ios": [],
}
# The IPA each target builds, relative to the dev root.
# It is (the player's ORIGINAL decrypted CN IPA, our unsigned hybrid IPA that carries the dev LAN address).
IPAS: Dict[str, Tuple[str, str]] = {"ios": ("BeaconIPA/com.tiancity.blackbeacon.ap_1.2.230.zip", "BeaconIPA/hybrid2/BlackBeacon_hybrid2_unsigned.ipa")}


# Anything that stores blobs for a payload under construction: the Writer, or an edit of an existing payload.
class BlobSink(Protocol):
    # Stores `data` and returns its blob id.
    def blob(self, data: bytes) -> int: ...


# The path of `relative` (a path under the dev root) as this machine opens it.
def dev_file(relative: str) -> str:
    return devpaths.local(devpaths.DEV_ROOT + "/" + relative)


# This machine's pools: file bytes or paths, by pool name, for every pool of the target.
class Dev:
    # Opens the pools of `target`: a folder is indexed by file name, a zip is opened.
    # `tmp` is where zip members are extracted when a real path is needed.
    def __init__(self, target: str) -> None:
        self.cfg = recipe_mod.TARGETS[target]    # The target's pools and rows, from the recipe module.
        self.tmp = tempfile.mkdtemp(prefix="bbpay_")    # Where zip members are extracted, once each.
        self.dirs: Dict[str, Dict[str, str]] = {}    # Folder pools: pool name -> {file name: path}.
        self.zips: Dict[str, Tuple[zipfile.ZipFile, str]] = {}    # Zip pools: pool name -> (the zip, the folder inside it).
        for name, kind, path, *prefix in self.cfg["pools"]:
            path = devpaths.local(path)
            if kind == "dir":
                index: Dict[str, str] = {}
                for folder, _, names in os.walk(path):
                    for file_name in names:
                        index.setdefault(file_name, os.path.join(folder, file_name))
                self.dirs[name] = index
            else:
                self.zips[name] = (zipfile.ZipFile(path), prefix[0] if prefix else devpaths.INLINE)

    # A real file path for the pool's copy of `name`; a zip member is extracted once.
    # A Global file patched in place here is read from its pristine copy.
    # Returns None when a folder pool has no such file; a zip pool raises KeyError instead.
    def path(self, pool: str, name: str) -> Optional[str]:
        if pool in self.dirs:
            found = self.dirs[pool].get(name)
            if pool == "global_files":
                pristine = devpaths.local(devpaths.GLOBAL_PRISTINE) + "/" + name + ".PRISTINE"
                found = pristine if os.path.exists(pristine) else found
            return found
        archive, prefix = self.zips[pool]
        out = os.path.join(self.tmp, pool + "_" + name)
        if not os.path.exists(out):
            with open(out, "wb") as handle:
                handle.write(archive.read(prefix + name))
        return out

    # The names of the files of pool `label`, relative to its bundle folder.
    def names(self, label: str) -> List[str]:
        if label in self.dirs:
            return list(self.dirs[label])
        archive, prefix = self.zips[label]
        return [e.filename[len(prefix):] for e in archive.infolist() if e.filename.startswith(prefix)]


# The upper-case MD5 of the file at `path`.
def md5_of(path: str) -> str:
    digest = hashlib.md5()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


# The bytes of the file at `path`.
def read_bytes(path: str) -> bytes:
    with open(path, "rb") as handle:
        return handle.read()


# The path of the file `name` our server for `target` serves; raises FileNotFoundError when no served folder has it.
def served_path(target: str, name: str) -> str:
    for folder in devpaths.SERVED[target]:
        path = devpaths.local(folder) + "/" + name
        if os.path.exists(path):
            return path
    raise FileNotFoundError(name)


# The pool to take the base of row `name` from: the measured cheapest one, else the recipe's first choice.
def best_pool(measure: Dict[str, str], name: str, row: Dict[str, Any]) -> str:
    return measure.get(name) or row["base_pool"]


# The base file of `name` in `pool` as (its path, the reference [md5, size, pool] a row stores).
def base_ref(dev: Dev, pool: str, name: str) -> Tuple[str, List[Any]]:
    path = dev.path(pool, name)
    assert path is not None, "%s is not in pool %s" % (name, pool)
    return path, [md5_of(path), os.path.getsize(path), pool]


# The container header fields of a read bundle header `header` that a row keeps.
def header_of(header: Dict[str, Any]) -> Dict[str, Any]:
    return {k: header[k] for k in HEADER_KEYS}


# A delta row: each node of the served bundle against the same node of the base bundle at `base_path`.
# `base` is that base's reference.
# A node that is new, or too big to delta and different, is stored whole.
def row_delta(w: BlobSink, base_path: str, base: List[Any], served: str) -> Dict[str, Any]:
    header, served_nodes = plainbundle.read_plain(read_bytes(served))
    base_nodes = ops.bundle_nodes(read_bytes(base_path))
    nodes: List[Dict[str, Any]] = []
    for path, flags, content in served_nodes:
        old = base_nodes.get(path)
        if old is None or len(content) > MAXNODE and old != content:
            nodes.append({"p": path, "f": flags, "op": "raw", "b": w.blob(content)})
        elif old == content:
            nodes.append({"p": path, "f": flags, "op": "same"})
        else:
            nodes.append({"p": path, "f": flags, "op": "delta", "b": w.blob(chunkdelta.make(old, content))})
    return {"bases": [base], "header": header_of(header), "nodes": nodes}


# The player's CN copy of `name`, the donor of CN-origin content, as (path, [md5, size, pool]).
# It is (None, None) for the CN target, whose base already is CN, and when the player's CN pools lack the file.
def donor_of(dev: Dev, target: str, name: str) -> Tuple[Optional[str], Optional[List[Any]]]:
    if target == "cn":
        return None, None
    for pool in ("cn_files", "cn_apk"):
        try:
            path = dev.path(pool, name)
        except KeyError:
            continue
        if path and os.path.exists(path):
            return path, [md5_of(path), os.path.getsize(path), pool]
    return None, None


# A Lua pack row: the packpatch from the base pack to the served one, with the CN donor when some chunk came from it.
def row_pack(w: payload_mod.Writer, dev: Dev, target: str, name: str, base_path: str, base: List[Any], served: str, key: bytes) -> Dict[str, Any]:
    donor_path, donor_ref = donor_of(dev, target, name)
    patch = packpatch.make(base_path, served, key, donor_path)
    used = bool(patch["donor"] or patch["donor_delta"])
    return {"bases": [base], "donors": [donor_ref] if donor_ref and used else [], "patch": payload_mod.enc(w, patch)}


# The address row's nodes.
# Per changed object they hold a delta (original to our LAN-patched copy) plus the offsets of the LAN url fields in it.
# `local_blobs` collects the delta bytes so the row can be applied again at once to check it.
# Returns (nodes, the port suffix found in the url fields).
def address_nodes(w: BlobSink, local_blobs: Dict[int, bytes], base_raw: bytes, served_raw: bytes, served_nodes: List[Any]) -> Tuple[List[Dict[str, Any]], str]:
    import UnityPy
    base_nodes = ops.bundle_nodes(base_raw)
    base_env: Any = UnityPy.load(base_raw)
    served_env: Any = UnityPy.load(served_raw)
    base_files, served_files = base_env.file.files, served_env.file.files
    nodes: List[Dict[str, Any]] = []
    suffix = ""
    for path, flags, content in served_nodes:
        if base_nodes[path] == content:
            nodes.append({"p": path, "f": flags, "op": "same"})
            continue
        objects = []
        for path_id, obj in base_files[path].objects.items():
            before, after = obj.get_raw_data(), served_files[path].objects[path_id].get_raw_data()
            if before != after:
                fields, suffix = addressfix.find_fields(after, ("https://" + LAN_SERVER).encode())
                delta = chunkdelta.make(before, after)
                blob_id = w.blob(delta)
                local_blobs[blob_id] = delta
                objects.append([path_id, blob_id, fields])
        nodes.append({"p": path, "f": flags, "op": "urls", "objects": objects})
    return nodes, suffix


# The address row: the delta to our LAN-patched address bundle and the url offsets, with md5 and size as they are for `server`.
# It checks that rebuilding for the LAN server gives exactly our served copy.
def row_address(w: BlobSink, base_path: str, base: List[Any], served: str, server: str) -> Dict[str, Any]:
    header, served_nodes = plainbundle.read_plain(read_bytes(served))
    base_raw, served_raw = read_bytes(base_path), read_bytes(served)
    local_blobs: Dict[int, bytes] = {}
    nodes, suffix = address_nodes(w, local_blobs, base_raw, served_raw, served_nodes)
    row: Dict[str, Any] = {"bases": [base], "header": header_of(header), "suffix": suffix, "nodes": nodes}
    stub = type("Blobs", (), {"blob": staticmethod(lambda i: local_blobs[i])})()
    data = ops.apply_address(row, lambda md5, size: base_raw, stub, addressfix.server_url(LAN_SERVER, suffix))
    assert data == served_raw, "the address bundle rebuilt for the LAN server is not our served copy"
    data = ops.apply_address(row, lambda md5, size: base_raw, stub, addressfix.server_url(server, suffix))
    row["md5"], row["size"] = hashlib.md5(data).hexdigest().upper(), len(data)
    return row


# The raw config row: an object-by-object patch keyed by path id, or by container path when the ids differ per build (iOS).
def row_raw(w: payload_mod.Writer, dev: Dev, target: str, name: str, base_path: str, base: List[Any], served: str) -> Dict[str, Any]:
    donor_path, donor_ref = donor_of(dev, target, name)
    try:
        patch: Any = rawconfig.make(base_path, served, donor_path)
        mode = "pid"
    except AssertionError:
        patch = rawconfig.make_by_path(base_path, served, donor_path)
        mode = "path"
    used = any(o[0].startswith("donor") for o in (patch if mode == "pid" else patch["ops"]))
    return {"bases": [base], "donors": [donor_ref] if donor_ref and used else [], "mode": mode, "patch": payload_mod.enc(w, patch)}


# The file name in pool `label` that starts with `prefix` and is a bundle, or None.
def source_name(dev: Dev, label: str, prefix: str) -> Optional[str]:
    return next((n for n in dev.names(label) if n.startswith(prefix) and n.endswith(".ab")), None)


# The source bundles of a composed row: {source key: path} and {source key: [md5, size, pool]} for the richest `sources`.
def compose_sources(dev: Dev, sources: Dict[str, int]) -> Tuple[Dict[str, str], Dict[str, Tuple[str, int, str]]]:
    paths: Dict[str, str] = {}
    refs: Dict[str, Tuple[str, int, str]] = {}
    for key, _ in sorted(sources.items(), key=lambda kv: -kv[1])[:COMPOSE_SOURCES]:
        label, prefix = key.split(":", 1)
        full = source_name(dev, label, prefix)
        if full is None:
            continue
        path = dev.path(label, full)
        assert path is not None
        paths[key] = path
        refs[key] = (md5_of(path), os.path.getsize(path), label)
    return paths, refs


# A composed row: a new bundle made of objects of the player's own bundles, with literals for the rest.
# The sources are the richest ones of the row.
def row_compose(w: BlobSink, dev: Dev, target: str, name: str, sources: Dict[str, int]) -> Dict[str, Any]:
    paths, refs = compose_sources(dev, sources)
    index, _ = composed.index_sources(paths)
    patch = composed.make(served_path(target, name), index)
    nodes = []
    for path, flags, segments in patch["nodes"]:
        out = [["lit", w.blob(s[1])] if s[0] == "lit" else ["ref", refs[s[1]][0], refs[s[1]][1], s[2], s[3], refs[s[1]][2]] for s in segments]
        nodes.append({"p": path, "f": flags, "segs": out})
    return {"header": patch["header"], "nodes": nodes}


# The row of a patch recipe entry `name` (a delta, a pack, the raw config or the address bundle), without its md5 and size.
def patch_row(w: payload_mod.Writer, dev: Dev, target: str, name: str, recipe_row: Dict[str, Any], measure: Dict[str, str], key: bytes, server: str) -> Dict[str, Any]:
    served = served_path(target, name)
    base_path, base = base_ref(dev, best_pool(measure, name, recipe_row), name)
    if name == ADDR:
        return dict(k="address", **row_address(w, base_path, base, served, server))
    if name in PACKS:
        row = dict(k="pack", **row_pack(w, dev, target, name, base_path, base, served, key))
        served_bytes = read_bytes(served)
        final = urlfix.pack_server(served_bytes, key, server)
        if final != served_bytes:
            row["lan"], row["md5"], row["size"] = [hashlib.md5(served_bytes).hexdigest().upper(), len(served_bytes)], hashlib.md5(final).hexdigest().upper(), len(final)
        return row
    if name == RAW:
        return dict(k="raw", **row_raw(w, dev, target, name, base_path, base, served))
    return dict(k="delta", **row_delta(w, base_path, base, served))


# The row of a recipe entry `name` that is neither copied nor patched.
# It is composed when enough of it is reused game content, else shipped.
def new_row(w: payload_mod.Writer, dev: Dev, target: str, name: str, sources: Dict[str, Any]) -> Dict[str, Any]:
    found = sources.get(name)
    if found and found["same"] > 0 and found["objects"] > COMPOSE_MIN_OBJECTS:
        return dict(k="compose", **row_compose(w, dev, target, name, found["sources"]))
    return dict(k="ship", b=w.blob(read_bytes(served_path(target, name))))


# The file rows of the payload: {file name: row} for every recipe entry that passes the --only and --limit filters.
def build_rows(w: payload_mod.Writer, dev: Dev, target: str, args: argparse.Namespace, key: bytes) -> Dict[str, Dict[str, Any]]:
    with open(devpaths.local(devpaths.WORK) + "recipe_%s.json" % target) as handle:
        recipe = json.load(handle)
    with open(devpaths.local(devpaths.WORK) + "measure_%s.json" % target) as handle:
        measure = {m["name"]: m["base_pool"] for m in json.load(handle) if "base_pool" in m}
    with open(devpaths.local(devpaths.WORK) + ("new_row_sources_ios.json" if target == "ios" else "new_row_sources.json")) as handle:
        sources = json.load(handle)
    rows: Dict[str, Dict[str, Any]] = {}
    done = 0
    for name, entry in sorted(recipe.items()):
        if args.only and not any(name.startswith(p) for p in args.only):
            continue
        if args.limit and done >= args.limit and entry["action"] != "copy":
            continue
        if entry["action"] == "copy":
            rows[name] = {"k": "copy", "md5": entry["md5"], "size": entry["size"], "pool": entry["pool"]}
            continue
        done += 1
        row = {"md5": entry["md5"], "size": entry["size"]}
        row.update(patch_row(w, dev, target, name, entry, measure, key, args.server) if entry["action"] == "patch" else new_row(w, dev, target, name, sources))
        rows[name] = row
        print("%-8s %s %s" % (row["k"], name[:10], entry["size"]), flush=True)
    return rows


# The APK recipes of the target: for each APK its entry-level patch from the player's original to our reference build.
# With a server certificate given, the CN APK also records the strings to rewrite for the player's server.
def build_apks(w: payload_mod.Writer, target: str, server_cert: Optional[str]) -> List[Dict[str, Any]]:
    apks: List[Dict[str, Any]] = []
    for out, label, original, reference in APKS[target]:
        original, reference = dev_file(original), dev_file(reference)
        apks.append({"out": out, "label": label, "base": [md5_of(original), os.path.getsize(original)], "patch": ziprecipe.make(original, reference, w.blob)})
        if target in SERVER_PORTS and server_cert:
            apks[-1]["server"] = {"dex": {"entry": "classes.dex", "port": SERVER_PORTS[target]},
                                  "cert": {"entry": "res/raw/beacon_cert.pem", "blob": w.blob(read_bytes(server_cert))}}
        print("apk      %s %d entries changed" % (out, sum(1 for o in apks[-1]["patch"]["entries"] if o[0] != "same")), flush=True)
    return apks


# The `ipa` section of the index: the entry-level recipe from the player's CN IPA to our hybrid IPA.
def build_ipa(w: payload_mod.Writer, target: str, rows: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    import iparecipe
    base_ipa, target_ipa = [dev_file(p) for p in IPAS[target]]
    section = iparecipe.make(base_ipa, target_ipa, w.blob, rows)
    print("ipa      %d entries, %d from payload rows" % (len(section["entries"]), len(iparecipe.needed_rows(section))), flush=True)
    return section


# Builds the payload described by the command line `args` and checks it against its own manifest.
def build(args: argparse.Namespace) -> None:
    target = args.target
    key = read_bytes(args.luakey)
    dev = Dev(target)
    w = payload_mod.Writer(args.out)
    rows = {} if args.apks_only else build_rows(w, dev, target, args, key)
    apks = [] if args.only else build_apks(w, target, args.server_cert)
    index: Dict[str, Any] = {"target": target, "install_pools": INSTALL_POOLS[target], "default_server": args.server, "rows": rows, "apks": apks}
    if target in IPAS and not args.only:
        index["ipa"] = build_ipa(w, target, rows)
        index["min_installer"] = IPA_MIN_INSTALLER
    template = args.server_manifest or devpaths.local(devpaths.WORK) + "aws_mf/%s/update_version_md5" % target
    if os.path.exists(template):
        index["server_manifest"] = w.blob(read_bytes(template))
    w.close(index)
    print("payload", args.out, os.path.getsize(args.out), "bytes,", len(rows), "rows")
    stale = check_payload.check(args.out)
    if stale:
        print("WARNING: %d row(s) differ from the manifest this payload was made against: %s" % (len(stale), ", ".join(n[:10] for n, *_ in stale[:10])), flush=True)


# The command line of the builder.
def parse_args(argv: Optional[List[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build an installer data file for one target")
    parser.add_argument("target", choices=["global", "cn", "ios"])
    parser.add_argument("--out", required=True)
    parser.add_argument("--luakey", required=True, help="the game's Lua pack key (key.bin)")
    parser.add_argument("--only", nargs="*", default=[], help="build only the rows whose file name starts with one of these")
    parser.add_argument("--limit", type=int, default=0, help="build at most this many non-copy rows (a quick test)")
    parser.add_argument("--server", default=DEFAULT_SERVER, help="the server the address row is built for; the player can still give another")
    parser.add_argument("--server-cert", help="the PEM certificate the default server presents, stored for the CN APK's trust anchor")
    parser.add_argument("--server-manifest", help="the default server's update_version_md5 for this target, stored as the template for a player's own server")
    parser.add_argument("--apks-only", action="store_true", help="a payload with only the APK recipes (testing the APK step)")
    return parser.parse_args(argv)


if __name__ == "__main__":
    build(parse_args(None))
