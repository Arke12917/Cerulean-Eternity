# Tests the tools that build the installer data files (installer/devtools/) with made-up files.
# They cover the recipe, the check of a payload against its manifest, and the edits of a finished payload.
# The tools that read the real game files are not run here, because the tests need no game data.

import hashlib
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

import support  # noqa: F401  (puts the server code on the import path)

# The installer folder, whose modules the tools import.
INSTALLER = os.path.join(support.ROOT, "installer")
# The folder of the payload builders.
DEVTOOLS = os.path.join(INSTALLER, "devtools")
for folder in (INSTALLER, DEVTOOLS):
    if folder not in sys.path:
        sys.path.insert(0, folder)

import check_payload
import devpaths
import payload
import recipe

try:
    import payload_edit
    HAS_UNITYPY = True
except ImportError:    # the edit tool imports the row builders, which need UnityPy
    HAS_UNITYPY = False

# The reason shown when a test is skipped for lack of UnityPy.
NO_UNITYPY = "the UnityPy library is not installed"
# The bytes of one made-up bundle.
BUNDLE = b"made-up bundle bytes"
# The upper-case md5 of that bundle, which the made-up manifests list.
BUNDLE_MD5 = hashlib.md5(BUNDLE).hexdigest().upper()


# A manifest listing `rows` ({name: (md5, size)}) in the shape the update server serves it.
def manifest_bytes(rows: dict) -> bytes:
    versions = {name: {"Md5": md5, "Size": size} for name, (md5, size) in rows.items()}
    return json.dumps({"Versions": versions}).encode("utf-8")


# Writes a payload at `path` with the given file rows and the manifest `rows` it was made against.
def write_payload(path: str, file_rows: dict, manifest_rows: dict) -> None:
    writer = payload.Writer(path)
    index = {"target": "global", "rows": file_rows, "server_manifest": writer.blob(manifest_bytes(manifest_rows))}
    writer.close(index)


# Tests of the path helper the builders use to open the development root.
class DevPathsTests(unittest.TestCase):
    # Outside Windows a `D:/` path is opened through /mnt/d/, as the builders run under WSL.
    def test_windows_path_becomes_mnt_path(self):
        with mock.patch.object(devpaths.os, "name", "posix"):
            self.assertEqual(devpaths.local("D:/Beacon/x"), "/mnt/d/Beacon/x")
            self.assertEqual(devpaths.local("/already/posix"), "/already/posix")

    # On Windows the path is left alone.
    def test_windows_keeps_its_path(self):
        with mock.patch.object(devpaths.os, "name", "nt"):
            self.assertEqual(devpaths.local("D:/Beacon/x"), "D:/Beacon/x")


# The made-up target of the recipe tests: one pool of the target's own game and one of the CN files.
# Both hold a file of the same name.
TARGET = {"global_pools": ("own",), "pools": [("cn", "dir", ""), ("own", "dir", "")]}


# Tests of the per-file recipe.
class RecipeTests(unittest.TestCase):

    # A file whose bytes a pool holds is copied.
    # A same-named other file is patched from the pools that have it, and an unknown one is new.
    def test_copy_patch_new(self):
        pools = {"own": {"a.ab": (3, "AAA", "/own/a.ab")}, "cn": {"a.ab": (4, "CCC", "/cn/a.ab")}}
        by_md5 = {("AAA", 3): ("own", "a.ab", "/own/a.ab")}
        copied = recipe.recipe_row(TARGET, pools, by_md5, "a.ab", {"Md5": "aaa", "Size": 3})
        self.assertEqual((copied["action"], copied["pool"]), ("copy", "own"))
        patched = recipe.recipe_row(TARGET, pools, by_md5, "a.ab", {"Md5": "ZZZ", "Size": 9})
        self.assertEqual(patched["action"], "patch")
        self.assertEqual([c["pool"] for c in patched["bases"]], ["own", "cn"])
        self.assertEqual(patched["base_pool"], "own")
        self.assertEqual(recipe.recipe_row(TARGET, pools, by_md5, "b.ab", {"Md5": "ZZZ", "Size": 9})["action"], "new")

    # A folder pool lists only media files, and the cache keeps the hash so an unchanged file is not read again.
    def test_scan_dir_uses_the_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, data in (("one.ab", BUNDLE), ("note.txt", b"not media")):
                with open(os.path.join(tmp, name), "wb") as handle:
                    handle.write(data)
            cache: dict = {}
            first = recipe.scan_pool("pool", "dir", tmp, cache)
            self.assertEqual(list(first), ["one.ab"])
            self.assertEqual(first["one.ab"][:2], (len(BUNDLE), BUNDLE_MD5))
            with mock.patch.object(recipe, "md5_stream", side_effect=AssertionError("read again")):
                self.assertEqual(recipe.scan_pool("pool", "dir", tmp, cache), first)


# Tests of the check of a payload against its own manifest.
class CheckPayloadTests(unittest.TestCase):
    # A row that differs from the payload's own manifest is listed and a matching one is not.
    # A row that depends on the server address is skipped.
    def test_stale_row_is_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "p.bbp")
            rows = {
                "good.ab": {"k": "copy", "md5": BUNDLE_MD5, "size": 5},
                "stale.ab": {"k": "delta", "md5": "OLD", "size": 5},
                "address.ab": {"k": "address", "md5": "ANY", "size": 1},
            }
            write_payload(path, rows, {"good.ab": (BUNDLE_MD5, 5), "stale.ab": ("NEW", 5), "address.ab": ("OTHER", 2)})
            self.assertEqual(check_payload.check(path), [("stale.ab", "delta", "OLD", "NEW")])


# Tests of the edit of a finished payload.
@unittest.skipUnless(HAS_UNITYPY, NO_UNITYPY)
class PayloadEditTests(unittest.TestCase):
    # An edit keeps every old blob under its id, and the blobs it adds get the next free ids.
    def test_added_blob_follows_the_old_ones(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, target = os.path.join(tmp, "a.bbp"), os.path.join(tmp, "b.bbp")
            writer = payload.Writer(source)
            first = writer.blob(b"first")
            writer.close({"target": "global", "rows": {}})
            edit = payload_edit.Edit(source, target)
            second = edit.blob(b"second")
            edit.finish()
            result = payload.Reader(target)
            self.assertEqual((result.blob(first), result.blob(second)), (b"first", b"second"))
            self.assertEqual(second, first + 1)
            result.close()

    # Moving an APK recipe by an offset moves every blob reference in it.
    # That includes the server certificate.
    def test_shift_apk_moves_every_blob_reference(self):
        apk = {"patch": {"entries": [["same", "a"], ["delta", "b", "c", 2, 3], ["new", "c", 4, 5, 6]]},
               "server": {"dex": {"port": 8444}, "cert": {"entry": "x", "blob": 7}}}
        moved = payload_edit.shift_apk(apk, 10)
        self.assertEqual(moved["patch"]["entries"], [["same", "a"], ["delta", "b", "c", 12, 3], ["new", "c", 14, 5, 6]])
        self.assertEqual(moved["server"]["cert"]["blob"], 17)
        self.assertEqual(apk["server"]["cert"]["blob"], 7)

    # Moving a Lua pack row by an offset moves every `{"b": id}` reference inside it and leaves other numbers alone.
    def test_shift_blobs_moves_only_blob_references(self):
        row = {"size": 5, "patch": {"delta": {"a.lua": {"b": 2}, "b.lua": {"b": 3}}, "node_delta": {"b": 4}, "donor": [["x", 9]]}}
        moved = payload_edit.shift_blobs(row, 10)
        self.assertEqual(moved["patch"]["delta"], {"a.lua": {"b": 12}, "b.lua": {"b": 13}})
        self.assertEqual((moved["patch"]["node_delta"], moved["patch"]["donor"], moved["size"]), ({"b": 14}, [["x", 9]], 5))
        self.assertEqual(row["patch"]["node_delta"], {"b": 4})

    # The `pack` command puts the rows of a payload built with `--only` into the full payload and keeps every other row.
    def test_pack_replaces_one_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            full, only, out = (os.path.join(tmp, n) for n in ("full.bbp", "only.bbp", "out.bbp"))
            writer = payload.Writer(full)
            old = writer.blob(b"old")
            writer.close({"target": "global", "rows": {"a.ab": {"md5": "1", "size": 1, "k": "pack", "patch": {"x": {"b": old}}},
                                                       "b.ab": {"md5": "2", "size": 2, "k": "ship", "b": old}}})
            writer = payload.Writer(only)
            fresh = writer.blob(b"fresh")
            writer.close({"target": "global", "rows": {"a.ab": {"md5": "3", "size": 3, "k": "pack", "patch": {"x": {"b": fresh}}}}})
            payload_edit.main(["pack", full, only, out])
            result = payload.Reader(out)
            row = result.index["rows"]["a.ab"]
            self.assertEqual((row["md5"], result.blob(row["patch"]["x"]["b"])), ("3", b"fresh"))
            self.assertEqual(result.index["rows"]["b.ab"]["b"], old)
            self.assertEqual(result.blob(old), b"old")
            result.close()


if __name__ == "__main__":
    unittest.main()
