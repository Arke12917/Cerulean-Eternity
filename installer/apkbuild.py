# The installer's APK step: the player's original APK / XAPK plus the payload's entry recipes become our patched APKs.
# They are v2-signed with the PLAYER'S own key.
# The function find_inputs(paths, tmpdir) returns {(md5, size): apk path}.
# The function missing(apks, inputs) returns the names of the payload APKs whose original is not among the inputs.
# The function build(rd, apks, inputs, key_path, out_dir, progress) returns the list of written files.
# Each path given to find_inputs is an .apk, or an .xapk / .zip whose inner .apk files are unpacked into tmpdir.
# The Global release is an XAPK: a base APK, a config split and an asset pack.
# The payload index["apks"] is a list of {"out": file name, "label": text, "patch": ziprecipe patch, ...}.
# Its "base" is [md5, size] of the ORIGINAL APK.
# The first install of a build needs the original app uninstalled, because Android refuses an update signed with another key.
# Later updates use the same key and install in place.
from typing import Any, Callable, Dict, List, Optional, Tuple
import hashlib
import os
import sys
import zipfile
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import apksign
import axmledit
import urlfix
import ziprecipe

# Bytes read at a time when hashing or unpacking: one mebibyte keeps memory small and is still fast on big APKs.
CHUNK = 1 << 20
# The manifest attribute that makes Android refuse a base APK without a split of the named type (here "base__abi").
# Dropped when the splits are merged into the base.
REQUIRED_SPLIT_ATTR = "requiredSplitTypes"
# The ending of a split's label in the payload ("Global base"), removed from the merged APK's file name.
# Its length is used to cut it off.
BASE_SUFFIX = " base"
# Ending of an APK that is not signed yet.
UNSIGNED = ".unsigned"

# The APK files found among the inputs: (md5, size) of each mapped to its path, so a renamed APK is still recognised.
Inputs = Dict[Tuple[str, int], str]


# The upper-case md5 of the file at `path`.
def _md5(path: str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(CHUNK), b""):
            h.update(c)
    return h.hexdigest().upper()


# {(md5, size): path} of every APK among `paths`: an .apk itself, or each top-level .apk inside an .xapk / .zip.
# The inner ones are unpacked into `tmpdir`.
# The first file with a given content wins.
def find_inputs(paths: List[str], tmpdir: str) -> Inputs:
    found: Inputs = {}
    for p in paths:
        if p.lower().endswith(".apk"):
            found.setdefault((_md5(p), os.path.getsize(p)), p)
            continue
        z = zipfile.ZipFile(p)
        for i in z.infolist():
            if i.filename.lower().endswith(".apk") and "/" not in i.filename.strip("/"):
                out = os.path.join(tmpdir, i.filename)
                with z.open(i) as src, open(out, "wb") as dst:
                    for c in iter(lambda: src.read(CHUNK), b""):
                        dst.write(c)
                found.setdefault((_md5(out), os.path.getsize(out)), out)
    return found


# The names ("file (label)") of the payload APKs `apks` whose original is not among `inputs`.
def missing(apks: List[Dict[str, Any]], inputs: Inputs) -> List[str]:
    return [a["out"] + " (" + a["label"] + ")" for a in apks if tuple(a["base"]) not in inputs]


# The binary manifest of the APK at `path`.
def _manifest(path: str) -> bytes:
    with zipfile.ZipFile(path) as z:
        return z.read("AndroidManifest.xml")


# (index of the base APK, [indexes of its splits]) when `paths` are one app's base APK plus splits.
# The splits are config / asset-pack ones that carry no code. Otherwise None.
# A split is an APK whose manifest has a `split` attribute.
# One that contains classes*.dex would need its own class loader entry, so it is not merged.
def split_group(paths: List[str]) -> Optional[Tuple[int, List[int]]]:
    if len(paths) < 2:
        return None
    mans = [_manifest(p) for p in paths]
    pkgs = {axmledit.root_attr(m, "package") for m in mans}
    bases = [i for i, m in enumerate(mans) if axmledit.root_attr(m, "split") is None]
    if len(pkgs) != 1 or len(bases) != 1:
        return None
    splits = [i for i in range(len(paths)) if i != bases[0]]
    for i in splits:
        with zipfile.ZipFile(paths[i]) as z:
            if any(n.endswith(".dex") for n in z.namelist()):
                return None
    return bases[0], splits


# Writes ONE unsigned APK `out_path` holding the base APK and the entries of its splits.
# Those are the ABI split's native libraries and the asset pack's assets.
# Android installs a base APK whose manifest declares requiredSplitTypes only together with a split of that type.
# So the attribute is dropped from the base manifest.
# Every other manifest byte stays.
# The split manifests are not copied (they only describe the split).
# An entry name present in two parts is an error and never a silent overwrite.
def merge_splits(paths: List[str], base_i: int, split_is: List[int], out_path: str) -> None:
    out = ziprecipe._Out(out_path + ".part")
    seen = set()
    for idx in [base_i] + list(split_is):
        with zipfile.ZipFile(paths[idx]) as z, open(paths[idx], "rb") as raw:
            for info in z.infolist():
                name = info.filename
                if info.is_dir() or ziprecipe.is_signature_file(name):
                    continue
                if name == "AndroidManifest.xml":
                    if idx != base_i:
                        continue
                    content = axmledit.drop_root_attrs(z.read(info), {REQUIRED_SPLIT_ATTR})
                    comp = ziprecipe._compress(content, info.compress_type)
                    out.add_raw(name, info.compress_type, info.date_time, info.external_attr, zlib.crc32(content) & 0xFFFFFFFF, len(comp), len(content), [comp])
                    seen.add(name)
                    continue
                if name in seen:
                    raise ValueError("cannot merge the splits: %s is in more than one APK" % name)
                seen.add(name)
                ziprecipe.copy_entry(out, raw, info)
    out.close()
    os.replace(out_path + ".part", out_path)


# The file name of the merged APK.
# BlackBeacon_<the base's label without its trailing " base">.apk (Global -> BlackBeacon_Global.apk).
def combined_name(apks: List[Dict[str, Any]], base_i: int) -> str:
    label = apks[base_i]["label"]
    if label.lower().endswith(BASE_SUFFIX):
        label = label[:-len(BASE_SUFFIX)]
    return "BlackBeacon_%s.apk" % label.strip().replace(" ", "_")


# Merges the unsigned APKs `unsigned` (one base plus splits, see split_group) into one in `out_dir`.
# Returns the job list [(name, label, path)] to sign.
# The separate unsigned files and the split APKs of an earlier run are deleted.
# The Android installer app installs EVERY .apk in the folder, so none may sit next to the merged one.
def _merge_jobs(apks: List[Dict[str, Any]], unsigned: List[str], group: Tuple[int, List[int]], out_dir: str,
                progress: Callable[[str], None]) -> List[Tuple[str, str, str]]:
    base_i, split_is = group
    merged = os.path.join(out_dir, combined_name(apks, base_i) + UNSIGNED)
    merge_splits(unsigned, base_i, split_is, merged)
    for p in unsigned:
        os.remove(p)
    for a in apks:
        old = os.path.join(out_dir, a["out"])
        if os.path.isfile(old):
            os.remove(old)
            progress("removed the old separate APK %s (replaced by the merged one)" % a["out"])
    return [(os.path.basename(merged)[:-len(UNSIGNED)], "%s + %d split(s) merged into one APK" % (apks[base_i]["label"], len(split_is)), merged)]


# Rebuilds every APK of the payload in `out_dir` and signs it with the key at `key_path` (made when missing).
# Returns the files written.
# `rd` is the payload reader and `inputs` comes from find_inputs.
# `server` / `default_server` / `cert_pem` set the server address inside the APK (urlfix.apk_edit).
# `combine` (the default) merges a base APK with its splits into ONE installable APK, which is what a player taps.
# False writes them separately.
def build(rd: Any, apks: List[Dict[str, Any]], inputs: Inputs, key_path: str, out_dir: str, progress: Callable[[str], None] = print,
          server: Optional[str] = None, default_server: Optional[str] = None, cert_pem: Optional[bytes] = None, combine: bool = True) -> List[str]:
    key, cert = apksign.load_or_create_key(key_path)
    os.makedirs(out_dir, exist_ok=True)
    unsigned = []
    for a in apks:
        path = os.path.join(out_dir, a["out"] + UNSIGNED)
        edit = urlfix.apk_edit(a.get("server"), server or default_server or "", default_server, rd.blob, cert_pem)
        ziprecipe.apply(inputs[tuple(a["base"])], a["patch"], rd.blob, path, edit)
        unsigned.append(path)
    jobs = [(a["out"], a["label"], p) for a, p in zip(apks, unsigned)]
    group = split_group(unsigned) if combine else None
    if group:
        jobs = _merge_jobs(apks, unsigned, group, out_dir, progress)
    written = []
    for out_name, label, path in jobs:
        dst = os.path.join(out_dir, out_name)
        apksign.sign(path, dst, key, cert)
        os.remove(path)
        apksign.verify(dst)
        progress("APK %s (%s): %d bytes, signed" % (out_name, label, os.path.getsize(dst)))
        written.append(dst)
    return written
