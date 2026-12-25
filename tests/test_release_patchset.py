# Tests the maintainer's release tool for a new patch set (installer/devtools/release_patchset.py) with made-up manifests.
# They cover the manifest swap and its safety checks, the upload order and the plan of the server deploy.
# Nothing here uploads, connects or restarts anything: the runner is replaced by a recorder.

import hashlib
import json
import os
import sys
import tempfile
import unittest

import support  # noqa: F401  (puts the server code on the import path)

# The installer folder and the payload builders' folder, whose modules the tool imports.
INSTALLER = os.path.join(support.ROOT, "installer")
DEVTOOLS = os.path.join(INSTALLER, "devtools")
for folder in (INSTALLER, DEVTOOLS):
    if folder not in sys.path:
        sys.path.insert(0, folder)

import release_patchset as rp

# A made-up live manifest: two files, in the compact form the server files have.
LIVE = {"BuildNumber": 0, "MajorVersion": 100, "ResVersion": 7, "Uuid": "u-1",
        "Versions": {"a.ab": {"Md5": "AA", "Size": 1, "ResCategory": 0, "Language": None},
                     "b.ab": {"Md5": "BB", "Size": 2, "ResCategory": 0, "Language": None}}}
# The same manifest as the text the server file holds.
LIVE_TEXT = json.dumps(LIVE, separators=(",", ":"), ensure_ascii=False)
# The stamps of the made-up release.
OLD, NEW = "HY-2026.12.11-1", "HY-2026.12.25-1"


class SwapRowsTest(unittest.TestCase):
    # Only the named row changes; the descriptor carries the new manifest's md5.
    def test_only_the_named_row_changes(self):
        manifest, descriptor = rp.swap_rows(LIVE_TEXT, {"a.ab": ("CC", 9)})
        rp.check_only_differs(LIVE_TEXT, manifest.decode("utf-8"), ["a.ab"])
        data = json.loads(manifest)["Versions"]
        self.assertEqual((data["a.ab"]["Md5"], data["a.ab"]["Size"]), ("CC", 9))
        self.assertEqual(data["b.ab"], LIVE["Versions"]["b.ab"])
        self.assertEqual(json.loads(descriptor)["Md5"], hashlib.md5(manifest).hexdigest())

    # A file the live manifest does not list is a different kind of release and is refused.
    def test_unknown_row_is_refused(self):
        with self.assertRaises(SystemExit):
            rp.swap_rows(LIVE_TEXT, {"new.ab": ("CC", 9)})

    # A live manifest that would change on a read and write is refused, so no hidden difference can slip in.
    def test_manifest_that_does_not_round_trip_is_refused(self):
        with self.assertRaises(SystemExit):
            rp.swap_rows(json.dumps(LIVE, indent=1), {"a.ab": ("CC", 9)})

    # A change in a row that was not named is caught.
    def test_unnamed_difference_is_caught(self):
        other = json.loads(LIVE_TEXT)
        other["Versions"]["b.ab"]["Md5"] = "ZZ"
        with self.assertRaises(SystemExit):
            rp.check_only_differs(LIVE_TEXT, json.dumps(other, separators=(",", ":")), ["a.ab"])


class BuildTargetTest(unittest.TestCase):
    # The three server files of a target are written, and patch_set.json takes the new stamp and md5.
    def test_writes_manifest_descriptor_and_patch_set(self):
        with tempfile.TemporaryDirectory() as live, tempfile.TemporaryDirectory() as out:
            os.makedirs(os.path.join(live, "global"))
            rp.write_text(os.path.join(live, "global", rp.MANIFEST), LIVE_TEXT)
            rp.write_text(os.path.join(live, "global", rp.DESCRIPTOR), '{"Md5":"x"}')
            rp.write_text(os.path.join(live, "global", rp.PATCH_SET), json.dumps({"PatchSet": OLD, "Target": "global", "Files": 2, "Md5": "x"}))
            md5 = rp.build_target(live, out, "global", {"a.ab": ("CC", 9)}, NEW)
            record = json.loads(rp.read_text(os.path.join(out, "global", rp.PATCH_SET)))
            self.assertEqual((record["PatchSet"], record["Md5"], record["Files"]), (NEW, md5, 2))
            with open(os.path.join(out, "global", rp.MANIFEST), "rb") as handle:
                self.assertEqual(hashlib.md5(handle.read()).hexdigest(), md5)


class StampTest(unittest.TestCase):
    # Only a stamp of the game's own shape is accepted, because it goes into a command that edits the live settings.
    def test_shapes(self):
        rp.check_stamp(NEW)
        for bad in ("2026.12.25", "HY-2026.12.25", "HY-2026.12.25-1; rm -rf /", ""):
            with self.assertRaises(SystemExit):
                rp.check_stamp(bad)

    # Targets are written <target>=<path> and only our three are accepted.
    def test_pairs(self):
        self.assertEqual(rp.parse_pairs(["global=a", "cn=b"]), {"global": "a", "cn": "b"})
        with self.assertRaises(SystemExit):
            rp.parse_pairs(["pc=a"])


class PublishTest(unittest.TestCase):
    # Step files are uploaded before the indexes and signatures, so an index never points at a missing step.
    def test_steps_come_before_indexes(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("index_global.txt", "index_global.sig", "global_1.ceus"):
                rp.write_text(os.path.join(folder, name), "x")
            commands = rp.updates_commands("o/r", "updates", folder)
            self.assertEqual(len(commands), 2)
            self.assertTrue(commands[0][-1].endswith("global_1.ceus"))
            self.assertTrue(all(path.endswith((".txt", ".sig")) for path in commands[1][9:]))

    # Without --go nothing is run; with it every command runs, and a failure stops the rest.
    def test_go_and_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("index_global.txt", "global_1.ceus"):
                rp.write_text(os.path.join(folder, name), "x")
            args = rp.parse_args(["publish-updates", "--repo", "o/r", "--tag", "updates", "--folder", folder])
            ran = []
            rp.cmd_publish_updates(args, lambda command: ran.append(command) or 0)
            self.assertEqual(ran, [])
            args.go = True
            rp.cmd_publish_updates(args, lambda command: ran.append(command) or 0)
            self.assertEqual(len(ran), 2)
            with self.assertRaises(SystemExit):
                rp.cmd_publish_updates(args, lambda command: 1)

    # A folder with no index is refused.
    def test_no_index_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            rp.write_text(os.path.join(folder, "global_1.ceus"), "x")
            with self.assertRaises(SystemExit):
                rp.updates_commands("o/r", "updates", folder)


class DeployTest(unittest.TestCase):
    # The server script backs up before it installs, and changes the stamp before the restart.
    def test_script_order(self):
        script = rp.remote_script("/up", OLD, NEW, "/bk")
        self.assertLess(script.index("cp -p"), script.index("install -o beacon"))
        self.assertLess(script.index("install -o beacon"), script.index("sed -i"))
        self.assertLess(script.index("sed -i"), script.index("systemctl restart"))
        self.assertIn("HY-2026\\.12\\.11-1", script)
        self.assertTrue(script.startswith("set -e"))

    # A stamp that could carry a command is refused before any script exists.
    def test_script_refuses_odd_stamp(self):
        with self.assertRaises(SystemExit):
            rp.remote_script("/up", OLD, "HY-2026.12.25-1/;x", "/bk")

    # A live descriptor that is not the new one is reported by target.
    def test_wrong_descriptors(self):
        expected = {"global": "aa", "cn": "bb", "ios": "cc"}
        reader = lambda host, port: {"Md5": {443: "aa", 8444: "XX", 8443: "cc"}[port]}  # noqa: E731
        self.assertEqual(rp.wrong_descriptors("h", expected, reader), ["cn"])

    # Without --go the deploy only prints its plan and runs nothing.
    def test_deploy_dry(self):
        args = rp.parse_args(["deploy-aws", "--host", "h", "--user", "u", "--key", "k", "--out", "o", "--old-stamp", OLD, "--new-stamp", NEW])
        ran = []
        rp.cmd_deploy_aws(args, lambda command: ran.append(command) or 0)
        self.assertEqual(ran, [])


if __name__ == "__main__":
    unittest.main()
