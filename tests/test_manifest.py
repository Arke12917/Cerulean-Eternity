# Tests of the update server's manifest: merging an overlay, the descriptor, building and checking it, and serving only it.

import hashlib
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

import support  # noqa: F401  (puts the server code on the import path)

sys.path.insert(0, os.path.join(support.ROOT, "resource-server"))
import manifest  # noqa: E402
import build_manifest  # noqa: E402
import beacon_resource_server  # noqa: E402

# The made-up base manifest: two files and the version fields the descriptor copies.
BASE = {"MajorVersion": 221, "ResVersion": 499, "Uuid": "u-1", "Versions": {
    "a.ab": {"Md5": "AAAA", "Size": 3}, "b.ab": {"Md5": "BBBB", "Size": 4}}}
# The made-up overlay rows: a new file, and a replacement for a.ab.
OVERLAY = {"_note": "extra rows", "Versions": {"a.ab": {"Md5": "A2", "Size": 5}, "c.ab": {"Md5": "CCCC", "Size": 6}}}


# Writes the JSON `data` to `path`.
def write_json(path: str, data: dict) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle)


# The tests of merging and describing a manifest.
class ManifestTest(unittest.TestCase):
    # Makes a root with the base manifest and an overlay folder with the overlay rows.
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.join(folder.name, "root")
        self.overlay = os.path.join(folder.name, "overlay")
        self.out = os.path.join(folder.name, "out")
        os.makedirs(self.root)
        os.makedirs(self.overlay)
        write_json(os.path.join(self.root, manifest.MANIFEST_NAME), BASE)
        write_json(os.path.join(self.overlay, manifest.OVERLAY_NAME), OVERLAY)

    # The overlay's rows are added and replace a row of the same file.
    # A root without an overlay file gives its manifest unchanged.
    def test_merge_overlay(self):
        raw = build_manifest.build(self.root, None)
        self.assertEqual(json.loads(raw), BASE)
        rows = json.loads(build_manifest.build(self.root, self.overlay))["Versions"]
        self.assertEqual(rows, {"a.ab": {"Md5": "A2", "Size": 5}, "b.ab": {"Md5": "BBBB", "Size": 4}, "c.ab": {"Md5": "CCCC", "Size": 6}})
        self.assertEqual(manifest.merge_overlay(raw, os.path.join(self.overlay, "none")), raw)

    # An overlay with no rows leaves the manifest as it was.
    def test_empty_overlay(self):
        write_json(os.path.join(self.overlay, manifest.OVERLAY_NAME), {"Versions": {}})
        raw = build_manifest.build(self.root, None)
        self.assertEqual(manifest.merge_overlay(raw, self.overlay), raw)

    # The descriptor holds the manifest's checksum in lower case and its three version fields; unreadable bytes get the defaults.
    def test_descriptor(self):
        raw = json.dumps(BASE).encode("utf-8")
        self.assertEqual(manifest.descriptor(raw), {"Md5": hashlib.md5(raw).hexdigest(), "MajorVersion": 221, "ResVersion": 499, "Uuid": "u-1"})
        self.assertEqual(manifest.descriptor(b"\xff not json")["MajorVersion"], 100)
        self.assertEqual(list(json.loads(manifest.descriptor_bytes(raw))), ["Md5", "MajorVersion", "ResVersion", "Uuid"])

    # Files are looked up in the overlay first; sizes are compared, and checksums only when asked.
    def test_check_files(self):
        for name, folder, data in (("a.ab", self.overlay, b"12345"), ("b.ab", self.root, b"xxxx")):
            with open(os.path.join(folder, name), "wb") as handle:
                handle.write(data)
        raw = build_manifest.build(self.root, self.overlay)
        folders = [self.overlay, self.root]
        report = build_manifest.check_files(raw, folders, False)
        self.assertEqual((report.listed, report.missing, report.wrong), (3, ["c.ab"], []))
        full = build_manifest.check_files(raw, folders, True)
        self.assertEqual(sorted(full.wrong), ["a.ab", "b.ab"])    # the made-up checksums are not those of the files

    # The manifest, its descriptor and the record are written; a failed check writes nothing.
    def test_main_writes_or_refuses(self):
        args = ["--root", self.root, "--overlay", self.overlay, "--out", self.out, "--patch-set", "HY-1", "--target", "cn"]
        with mock.patch("builtins.print"):
            self.assertEqual(build_manifest.main(args + ["--check-files"]), 1)
            self.assertFalse(os.path.exists(self.out))
            self.assertEqual(build_manifest.main(args), 0)
        self.assertEqual(sorted(os.listdir(self.out)), sorted([build_manifest.RECORD_NAME, manifest.DESCRIPTOR_NAME, manifest.MANIFEST_NAME]))
        with open(os.path.join(self.out, manifest.MANIFEST_NAME), "rb") as handle:
            served = handle.read()
        with open(os.path.join(self.out, build_manifest.RECORD_NAME), encoding="utf-8") as handle:
            record = json.load(handle)
        self.assertEqual(record, {"PatchSet": "HY-1", "Target": "cn", "Files": 3, "Md5": hashlib.md5(served).hexdigest()})
        with open(os.path.join(self.out, manifest.DESCRIPTOR_NAME), "rb") as handle:
            self.assertEqual(handle.read(), manifest.descriptor_bytes(served))

    # With --drop-missing the rows of files that are in no folder are left out, the count follows, and the record names them.
    def test_drop_missing(self):
        for name, folder, data in (("a.ab", self.overlay, b"12345"), ("b.ab", self.root, b"xxxx")):
            with open(os.path.join(folder, name), "wb") as handle:
                handle.write(data)
        base = dict(BASE, Count=2)
        write_json(os.path.join(self.root, manifest.MANIFEST_NAME), base)
        args = ["--root", self.root, "--overlay", self.overlay, "--out", self.out, "--check-files", "--drop-missing"]
        with mock.patch("builtins.print"):
            self.assertEqual(build_manifest.main(args), 0)
        with open(os.path.join(self.out, manifest.MANIFEST_NAME), "rb") as handle:
            served = json.loads(handle.read())
        self.assertEqual(sorted(served["Versions"]), ["a.ab", "b.ab"])
        self.assertEqual(served["Count"], 2)
        with open(os.path.join(self.out, build_manifest.RECORD_NAME), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["DroppedRows"], ["c.ab"])

    # The update server in manifest-only mode finds the manifest and its descriptor, and no game file even when one is there.
    def test_manifest_only_serves_no_files(self):
        for name in (manifest.MANIFEST_NAME, "a.ab"):
            with open(os.path.join(self.root, name), "wb") as handle:
                handle.write(b"{}")
        with mock.patch.object(beacon_resource_server, "RES_ROOT", self.root), mock.patch.object(beacon_resource_server, "OVERLAY_ROOT", None):
            with mock.patch.object(beacon_resource_server, "MANIFEST_ONLY", True):
                find = beacon_resource_server.H._find
                self.assertEqual(find(None, manifest.MANIFEST_NAME), os.path.join(self.root, manifest.MANIFEST_NAME))
                self.assertIsNone(find(None, "a.ab"))
            self.assertEqual(beacon_resource_server.H._find(None, "a.ab"), os.path.join(self.root, "a.ab"))


if __name__ == "__main__":
    unittest.main()
