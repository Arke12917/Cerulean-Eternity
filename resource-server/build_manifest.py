# Builds the manifest an update server serves for one game build, so it can be served without any game file.
# It takes the build's update root and merges in the overlay folder of its patched files, as the update server does.
# It can check that every file the manifest lists is there with the size and checksum the manifest states.
# It writes the manifest, its descriptor and a small record of the patch set into the output folder.
# The update server then runs with `--manifest-only --root OUT`.
# With --drop-missing it also takes out the rows of files that are in no folder, so the manifest lists only what can be served.
# Usage: python build_manifest.py --root ROOT --out OUT [--overlay OVERLAY] [--patch-set STAMP] [--target NAME] [--check-files]

import argparse
import hashlib
import json
import os
import sys
from typing import NamedTuple, Optional

import manifest

# The record of a build written next to its manifest, which the installer and the server's version check read.
RECORD_NAME = "patch_set.json"
# The most file names a report lists, so a root with thousands of missing files does not flood the screen.
LISTED_LIMIT = 10
# How many bytes are read at a time when a file is hashed.
HASH_BLOCK = 1 << 20


# What checking the files of a manifest found.
class FileReport(NamedTuple):
    listed: int    # the files the manifest lists
    missing: list    # names of listed files that are in no folder
    wrong: list    # names of listed files whose size or checksum differs from the manifest's


# The manifest of the update root `root` with the files of `overlay` merged in, as the update server serves it.
# A root with no overlay gives its manifest file unchanged.
def build(root: str, overlay: Optional[str]) -> bytes:
    with open(os.path.join(root, manifest.MANIFEST_NAME), "rb") as handle:
        raw = handle.read()
    return manifest.merge_overlay(raw, overlay)


# The rows of a manifest: file name -> what the manifest states about it.
def rows_of(manifest_bytes: bytes) -> dict:
    return json.loads(manifest_bytes.decode("utf-8-sig")).get("Versions", {})


# The first of `folders` that holds a file called `name`, or None; the overlay comes first, as it does when serving.
def find_file(name: str, folders: list) -> Optional[str]:
    for folder in folders:
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            return path
    return None


# The checksum of the file at `path`, in the upper case the manifests use.
def file_md5(path: str) -> str:
    digest = hashlib.md5()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(HASH_BLOCK), b""):
            digest.update(block)
    return digest.hexdigest().upper()


# Whether the file at `path` matches the manifest row `row`: its size, and its checksum when `full` is set.
def matches(path: str, row: dict, full: bool) -> bool:
    if os.path.getsize(path) != row.get("Size"):
        return False
    return not full or file_md5(path) == str(row.get("Md5", "")).upper()


# Looks up every file the manifest lists in `folders` and compares it with its row.
# Sizes are always compared; the checksums only when `full` is set, because hashing a whole game takes minutes.
def check_files(manifest_bytes: bytes, folders: list, full: bool) -> FileReport:
    missing, wrong = [], []
    rows = rows_of(manifest_bytes)
    for name, row in rows.items():
        path = find_file(name, folders)
        if path is None:
            missing.append(name)
        elif not matches(path, row, full):
            wrong.append(name)
    return FileReport(len(rows), missing, wrong)


# The manifest without the rows of the files named in `names`, as compact JSON bytes.
# Its file count, if it has one, is kept in step.
def drop_rows(manifest_bytes: bytes, names: list) -> bytes:
    data = json.loads(manifest_bytes.decode("utf-8-sig"))
    for name in names:
        data["Versions"].pop(name, None)
    if "Count" in data:
        data["Count"] = len(data["Versions"])
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


# The record of a build: which patch set it is, for which game build, what its manifest holds, and the rows left out of it.
def record_of(manifest_bytes: bytes, target: str, patch_set: str, report: Optional[FileReport], dropped: list) -> dict:
    found = {"PatchSet": patch_set, "Target": target, "Files": len(rows_of(manifest_bytes)),
             "Md5": hashlib.md5(manifest_bytes).hexdigest()}
    if report is not None:
        found["MissingFiles"] = len(report.missing) - len(dropped)
    if dropped:
        found["DroppedRows"] = dropped
    return found


# Writes the manifest, its descriptor and the record of the build into the folder `out`, which is made if it is not there.
def write_outputs(out: str, manifest_bytes: bytes, record: dict) -> None:
    os.makedirs(out, exist_ok=True)
    files = {manifest.MANIFEST_NAME: manifest_bytes, manifest.DESCRIPTOR_NAME: manifest.descriptor_bytes(manifest_bytes),
             RECORD_NAME: json.dumps(record, indent=1).encode("utf-8")}
    for name, data in files.items():
        with open(os.path.join(out, name), "wb") as handle:
            handle.write(data)


# Says what the check found; the names are cut to LISTED_LIMIT.
def print_report(report: FileReport) -> None:
    print("%d files listed: %d missing, %d with a different size or checksum" % (report.listed, len(report.missing), len(report.wrong)))
    for label, names in (("missing", report.missing), ("different", report.wrong)):
        for name in names[:LISTED_LIMIT]:
            print("  %s: %s" % (label, name))
        if len(names) > LISTED_LIMIT:
            print("  ... and %d more %s" % (len(names) - LISTED_LIMIT, label))


# The arguments of the command line.
def parse_args(argv: list) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build the manifest an update server serves without game files.")
    parser.add_argument("--root", required=True, help="the update root of the game build, with its update_version_md5")
    parser.add_argument("--overlay", help="the folder of patched files, whose update_version_md5.overlay.json is merged in")
    parser.add_argument("--out", required=True, help="the folder the manifest, its descriptor and the record are written to")
    parser.add_argument("--patch-set", default="", help="the stamp of this set of patches, kept in the record for the version check")
    parser.add_argument("--target", default="", help="the game build, such as global, cn or ios, kept in the record")
    parser.add_argument("--check-files", action="store_true", help="check that every listed file is in the root or the overlay with its size")
    parser.add_argument("--hash", action="store_true", help="with --check-files, also compare each file's checksum (slow)")
    parser.add_argument("--drop-missing", action="store_true", help="with --check-files, leave the rows of missing files out of the manifest")
    parser.add_argument("--allow-missing", type=int, default=0, help="with --check-files, how many missing files are accepted")
    parser.add_argument("--allow-different", type=int, default=0, help="with --check-files, how many files of another size or checksum are accepted")
    return parser.parse_args(argv)


# Builds the manifest and writes it, or stops with a message when a check fails. Gives the exit code.
def main(argv: list) -> int:
    args = parse_args(argv)
    manifest_bytes = build(args.root, args.overlay)
    report, dropped = None, []
    if args.check_files:
        report = check_files(manifest_bytes, [folder for folder in (args.overlay, args.root) if folder], args.hash)
        print_report(report)
        if args.drop_missing:
            dropped = sorted(report.missing)
            manifest_bytes = drop_rows(manifest_bytes, dropped)
            print("left out %d rows of missing files" % len(dropped))
        if len(report.wrong) > args.allow_different or len(report.missing) - len(dropped) > args.allow_missing:
            print("not written: the files do not match the manifest")
            return 1
    write_outputs(args.out, manifest_bytes, record_of(manifest_bytes, args.target, args.patch_set, report, dropped))
    print("written to %s: %d files, manifest md5 %s" % (args.out, len(rows_of(manifest_bytes)), hashlib.md5(manifest_bytes).hexdigest()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
