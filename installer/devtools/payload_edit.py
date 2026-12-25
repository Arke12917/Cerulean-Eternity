# Changes one part of a finished installer data file without rebuilding its rows (a full build takes hours).
# Every command reads a payload, writes a changed copy and leaves the source alone.
# The old blobs keep their ids and new blobs get the next free ones, so every reference in the index stays valid.
# `address` replaces the address row and `default_server` with the ones of a payload built with `--only 6712a05740`.
# `apks` replaces the `apks` section with the one of an `--apks-only` payload.
# `cert` stores the default server's certificate for the iOS installer step (ioscert.py).
# `dylib` replaces the picker library (libbbpick.dylib) inside the iOS `ipa` recipe.
# `ipa` adds or replaces the `ipa` recipe of an iOS payload.
# `manifest` gives a payload the default server's manifest as the template for a player's own server.
# `row` rebuilds ONE delta row (or turns a copy row into one) against the file the server serves now.
# `pack` replaces rows of a payload with the same rows of a payload built with `--only` (a Lua pack that was patched again).
# `server` gives a payload the "server address" step: the Lua packs that carry the dev address, and the CN APK's server spec.
# Each command prints what it needs when run with -h.
# Usage: python payload_edit.py <command> <arguments>
from typing import Any, Dict, List, Optional
import argparse
import hashlib
import json
import os
import sys
import zipfile
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import payload as payload_mod
import servermanifest
import urlfix

import build_payload

# The folder of the blobs inside a payload zip, and the first blob id after an empty payload.
BLOB_PREFIX = payload_mod.BLOB_DIR
# The update-server port of the target whose APK holds the SDK host (the CN one).
APK_PORTS = build_payload.SERVER_PORTS
# The picker library inside the hybrid iOS app.
DYLIB_ENTRY = "Payload/ProductName.app/Frameworks/libbbpick.dylib"
# Where the CN APK keeps the server's certificate as a trust anchor.
CERT_ENTRY = "res/raw/beacon_cert.pem"


# A payload being changed: a copy of `src` that blobs can be added to, written to `dst` on `finish`.
class Edit:
    # Opens `src`, starts the zip at `dst` and copies every old blob under its old id.
    # `index` is a deep copy of the old index, which the command changes.
    def __init__(self, src: str, dst: str) -> None:
        self.reader = payload_mod.Reader(src)    # The payload being changed.
        self.index: Dict[str, Any] = json.loads(json.dumps(self.reader.index))    # The index to change, copied so the source stays whole.
        self.dst = dst    # The changed payload's path.
        self.zip = zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED, compresslevel=payload_mod.COMPRESS_LEVEL)    # The changed payload being written.
        self.blob_ids = [int(n.split("/")[1]) for n in self.reader.z.namelist() if n.startswith(BLOB_PREFIX)]    # The ids of the old blobs.
        self.last = max(self.blob_ids)    # The highest blob id used so far.
        for old in self.blob_ids:
            self.zip.writestr("%s%d" % (BLOB_PREFIX, old), self.reader.blob(old))

    # Stores `data` under the next free id and returns it.
    def blob(self, data: bytes) -> int:
        self.last += 1
        self.zip.writestr("%s%d" % (BLOB_PREFIX, self.last), data)
        return self.last

    # Copies every blob of `other` after the ones so far and returns how far its ids moved.
    def adopt(self, other: payload_mod.Reader) -> int:
        offset = self.last
        for name in other.z.namelist():
            if name.startswith(BLOB_PREFIX):
                self.zip.writestr("%s%d" % (BLOB_PREFIX, int(name.split("/")[1]) + offset), other.z.read(name))
                self.last = max(self.last, int(name.split("/")[1]) + offset)
        return offset

    # Writes the index and closes both payloads.
    def finish(self) -> None:
        self.zip.writestr(payload_mod.INDEX_NAME, json.dumps(self.index, separators=(",", ":")))
        self.zip.close()
        self.reader.close()


# Replaces the address row and the default server with those of the payload `only`, which holds just that row.
def cmd_address(args: argparse.Namespace) -> None:
    edit, only = Edit(args.full, args.out), payload_mod.Reader(args.only)
    offset = edit.adopt(only)
    row = json.loads(json.dumps(only.index["rows"][build_payload.ADDR]))
    for node in row["nodes"]:
        for obj in node.get("objects", []):
            obj[1] += offset
    edit.index["rows"][build_payload.ADDR] = row
    edit.index["default_server"] = only.index["default_server"]
    edit.finish()
    print("wrote", args.out, "address row kind", row["k"], "default server", edit.index["default_server"])


# The APK patch `patch` with every blob id moved by `offset`: a "delta" entry keeps it at index 3, a "new" entry at index 2.
def shift_patch(patch: Dict[str, Any], offset: int) -> Dict[str, Any]:
    entries = []
    for op in patch["entries"]:
        op = list(op)
        if op[0] == "delta":
            op[3] += offset
        elif op[0] == "new":
            op[2] += offset
        entries.append(op)
    return {"entries": entries}


# The APK entry `apk` with every blob id moved by `offset`: the entry operations AND the server certificate of its server spec.
# Missing the certificate gave the CN APK a wrong trust anchor.
# That fails silently as "network connection timed out" (2026-12-06).
def shift_apk(apk: Dict[str, Any], offset: int) -> Dict[str, Any]:
    out = dict(apk, patch=shift_patch(apk["patch"], offset))
    if "server" in apk and "cert" in apk["server"]:
        cert = dict(apk["server"]["cert"], blob=apk["server"]["cert"]["blob"] + offset)
        out["server"] = dict(apk["server"], cert=cert)
    return out


# Replaces the `apks` section with the one of the `--apks-only` payload.
def cmd_apks(args: argparse.Namespace) -> None:
    edit, only = Edit(args.full, args.out), payload_mod.Reader(args.only)
    offset = edit.adopt(only)
    edit.index["apks"] = [shift_apk(a, offset) for a in only.index["apks"]]
    edit.finish()
    print("wrote", args.out, "apks:", [a["out"] for a in edit.index["apks"]])


# Stores the server certificate (PEM) of `args.cert` as `server_cert`.
def cmd_cert(args: argparse.Namespace) -> None:
    with open(args.cert, "rb") as handle:
        pem = handle.read()
    if b"BEGIN CERTIFICATE" not in pem:
        raise SystemExit("%s is not a PEM certificate" % args.cert)
    edit = Edit(args.src, args.out)
    edit.index["server_cert"] = edit.blob(pem)
    edit.finish()
    back = payload_mod.Reader(args.out)
    assert back.blob(back.index["server_cert"]) == pem and back.index["rows"] == edit.reader.index["rows"], "read-back differs"
    print("wrote %s: server_cert = blob %d (%d bytes), rows unchanged" % (args.out, edit.index["server_cert"], len(pem)))


# Replaces the stored picker library of the iOS `ipa` recipe with the file `args.dylib`.
# The zip method, date and file mode of the old entry are kept, and the result is checked to read back.
def cmd_dylib(args: argparse.Namespace) -> None:
    with open(args.dylib, "rb") as handle:
        data = handle.read()
    edit = Edit(args.src, args.out)
    entries = edit.index["ipa"]["entries"]
    hits = [i for i, op in enumerate(entries) if op[1] == DYLIB_ENTRY]
    if len(hits) != 1 or entries[hits[0]][0] != "new":
        raise SystemExit("expected exactly one stored (new) entry for %s in the ipa recipe, found %s" % (DYLIB_ENTRY, [entries[i][0] for i in hits]))
    old = entries[hits[0]]
    crc, size = zlib.crc32(data) & 0xFFFFFFFF, len(data)
    entries[hits[0]] = ["new", DYLIB_ENTRY, edit.blob(data), crc, size] + old[5:]
    edit.finish()
    back = payload_mod.Reader(args.out)
    assert zlib.crc32(back.blob(back.index["ipa"]["entries"][hits[0]][2])) & 0xFFFFFFFF == crc, "the stored library does not read back"
    print("libbbpick.dylib: %d bytes (crc %08x) -> %d bytes (crc %08x), wrote %s" % (old[4], old[3], size, crc, args.out))


# Adds or replaces the `ipa` recipe from the player's original IPA and our unsigned hybrid IPA.
def cmd_ipa(args: argparse.Namespace) -> None:
    import iparecipe
    edit = Edit(args.src, args.out)
    recipe = iparecipe.make(args.base_ipa, args.target_ipa, edit.blob, edit.index["rows"])
    edit.index["ipa"] = recipe
    edit.index["min_installer"] = build_payload.IPA_MIN_INSTALLER
    edit.finish()
    kinds: Dict[str, int] = {}
    for op in recipe["entries"]:
        kinds[op[0]] = kinds.get(op[0], 0) + 1
    print("wrote", args.out, "ipa entries:", kinds, "| base entries checked:", len(recipe["base"]))


# Stores the default server's manifest as the template for a player's own server.
# The template's address-dependent rows must equal the payload's rows, or this refuses.
def cmd_manifest(args: argparse.Namespace) -> None:
    with open(args.template, "rb") as handle:
        template = handle.read()
    edit = Edit(args.src, args.out)
    rows = {n: (r["md5"], r["size"]) for n, r in edit.index["rows"].items() if servermanifest.depends_on_server(r)}
    manifest = json.loads(template.decode("utf-8"))["Versions"]
    for name, (md5, size) in rows.items():
        have = manifest.get(name)
        if have is None or (have["Md5"], have["Size"]) != (md5, size):
            raise SystemExit("%s: the template lists %s, the payload's row is %s" % (name, have and (have["Md5"], have["Size"]), (md5, size)))
    edit.index["server_manifest"] = edit.blob(template)
    edit.finish()
    print("wrote", args.out, "template blob", edit.index["server_manifest"], "address rows consistent:", len(rows))


# Rebuilds one delta row against the file the server serves now.
# A copy row (a file the player's own files already hold, such as an unchanged CN bundle) becomes a delta row when the server's file was edited:
# the row's base is then the copied file itself, from the same pool.
# It refuses when the base file is not the one the row was made from.
def cmd_row(args: argparse.Namespace) -> None:
    edit = Edit(args.src, args.out)
    old = edit.index["rows"][args.name]
    if old["k"] not in ("delta", "copy"):
        raise SystemExit("row %s is a %r row, this tool only rebuilds delta and copy rows" % (args.name, old["k"]))
    was = [old["md5"], old["size"], old["pool"]] if old["k"] == "copy" else old["bases"][0]
    base = [build_payload.md5_of(args.base), os.path.getsize(args.base), was[2]]
    if base[:2] != was[:2]:
        raise SystemExit("the base file is not the one the row was made from: %s vs %s" % (base[:2], was[:2]))
    data = build_payload.read_bytes(args.served)
    row: Dict[str, Any] = {"md5": hashlib.md5(data).hexdigest().upper(), "size": len(data), "k": "delta"}
    row.update(build_payload.row_delta(edit, args.base, base, args.served))
    edit.index["rows"][args.name] = row
    edit.finish()
    print("row %s: md5 %s (%d) -> %s (%d), wrote %s" % (args.name[:10], old["md5"][:8], old["size"], row["md5"][:8], row["size"], args.out))


# Rewrites a pack row that carries the dev LAN address for the payload's default server.
# Returns the message to print, or None when the row needs nothing.
def pack_server_row(row: Dict[str, Any], target: str, name: str, server: str, key: bytes) -> Optional[str]:
    served = build_payload.read_bytes(build_payload.served_path(target, name))
    if hashlib.md5(served).hexdigest().upper() != row["md5"] and "lan" not in row:
        raise SystemExit("%s: the served pack is not the one the row was built from" % name)
    lan = row.get("lan") or [row["md5"], row["size"]]
    final = urlfix.pack_server(served, key, server)
    if final is served:
        return "pack %s has no LAN address: unchanged" % name[:8]
    row["lan"], row["md5"], row["size"] = lan, hashlib.md5(final).hexdigest().upper(), len(final)
    return "pack %s lan %s -> %s %s %d" % (name[:8], lan[0][:8], server, row["md5"][:8], row["size"])


# Gives a payload the server address step: the pack rows, and for the CN payload the APK's server spec with the certificate.
def cmd_server(args: argparse.Namespace) -> None:
    with open(args.luakey, "rb") as handle:
        key = handle.read()
    edit = Edit(args.src, args.out)
    server = edit.index["default_server"]
    for name in build_payload.PACKS:
        row = edit.index["rows"].get(name)
        if row is not None and row["k"] == "pack":
            print(pack_server_row(row, args.target, name, server, key))
    if args.target in APK_PORTS and edit.index.get("apks"):
        with open(args.cert, "rb") as handle:
            cert_blob = edit.blob(handle.read())
        for apk in edit.index["apks"]:
            apk["server"] = {"dex": {"entry": "classes.dex", "port": APK_PORTS[args.target]}, "cert": {"entry": CERT_ENTRY, "blob": cert_blob}}
            print("apk %s: server spec (dex port %d, certificate blob %d)" % (apk["out"], APK_PORTS[args.target], cert_blob))
    edit.finish()
    print("wrote", args.out)


# `value` with the blob id of every `{"b": id}` reference inside it moved by `offset`.
def shift_blobs(value: Any, offset: int) -> Any:
    if isinstance(value, dict):
        return {k: (v + offset if k == "b" and isinstance(v, int) else shift_blobs(v, offset)) for k, v in value.items()}
    if isinstance(value, list):
        return [shift_blobs(v, offset) for v in value]
    return value


# Replaces every row of the payload `only` (built with `--only <file name start>`) in the full payload.
# This is how a Lua pack that was patched again gets into a finished payload.
# The new row and its blobs move over and nothing else changes.
def cmd_pack(args: argparse.Namespace) -> None:
    edit, only = Edit(args.src, args.out), payload_mod.Reader(args.only)
    offset = edit.adopt(only)
    for name, row in only.index["rows"].items():
        if name not in edit.index["rows"]:
            raise SystemExit("%s is not a row of %s" % (name, args.src))
        old = edit.index["rows"][name]
        edit.index["rows"][name] = shift_blobs(json.loads(json.dumps(row)), offset)
        print("row %s: md5 %s (%d) -> %s (%d)" % (name[:10], old["md5"][:8], old["size"], row["md5"][:8], row["size"]))
    edit.finish()
    print("wrote", args.out)


# The command table: name -> (handler, [(argument name, help)]).
COMMANDS: Dict[str, Any] = {
    "address": (cmd_address, [("full", "the full payload"), ("only", "a payload built with --only 6712a05740"), ("out", "the changed payload")]),
    "apks": (cmd_apks, [("full", "the full payload"), ("only", "a payload built with --apks-only"), ("out", "the changed payload")]),
    "cert": (cmd_cert, [("src", "the payload"), ("out", "the changed payload"), ("cert", "the default server's PEM certificate")]),
    "dylib": (cmd_dylib, [("src", "the iOS payload"), ("dylib", "the new libbbpick.dylib"), ("out", "the changed payload")]),
    "ipa": (cmd_ipa, [("src", "the iOS payload"), ("base_ipa", "the original decrypted CN IPA"), ("target_ipa", "our unsigned hybrid IPA"), ("out", "the changed payload")]),
    "manifest": (cmd_manifest, [("src", "the payload"), ("out", "the changed payload"), ("template", "the default server's update_version_md5")]),
    "pack": (cmd_pack, [("src", "the payload"), ("only", "a payload built with --only <file name start>"), ("out", "the changed payload")]),
    "row": (cmd_row, [("src", "the payload"), ("name", "the row's file name"), ("base", "the player's original file"), ("served", "the served file"), ("out", "the changed payload")]),
    "server": (cmd_server, [("target", "global, cn or ios"), ("src", "the payload"), ("out", "the changed payload"), ("luakey", "the Lua pack key"), ("cert", "the default server's PEM certificate")]),
}


# Runs the command named first on the command line.
def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Change one part of an installer data file without rebuilding it")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, (handler, arguments) in COMMANDS.items():
        command = sub.add_parser(name, help=handler.__name__)
        for argument, text in arguments:
            command.add_argument(argument, help=text)
        command.set_defaults(handler=handler)
    args = parser.parse_args(argv)
    args.handler(args)


if __name__ == "__main__":
    main()
