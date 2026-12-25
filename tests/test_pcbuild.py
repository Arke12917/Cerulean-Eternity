# Tests the PC option of the desktop installer (installer/pcbuild.py) with a made-up release and kit on the local disk.
# They cover the release manifest, the kit download and its checks, the launcher's settings and the whole run with a stand-in engine.

import hashlib
import json
import os
import pathlib
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

import support  # noqa: F401  (puts the server code on the import path)

INSTALLER = os.path.join(support.ROOT, "installer")
if INSTALLER not in sys.path:
    sys.path.insert(0, INSTALLER)

import choices
import pcbuild

# The game version the made-up release announces, written into the launcher's version record.
GAME_VERSION = "m9.0.0-test"
# The launcher version the made-up release announces.
LAUNCHER_VERSION = "1.2.3"
# The time written into the version record by the tests.
STAMP = "2026-12-20T00:00:00+00:00"


# Writes a kit zip with the programs the PC option needs plus `extra` entries (name -> bytes) into `path`; returns its manifest entry.
def make_kit(path: str, extra=None) -> dict:
    with zipfile.ZipFile(path, "w") as z:
        for name in pcbuild.KIT_REQUIRED:
            z.writestr(name.replace(os.sep, "/"), b"x")
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    with open(path, "rb") as fh:
        raw = fh.read()
    return {"url": pathlib.Path(path).as_uri(), "sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw)}


# Writes a release manifest for `kit` (a manifest entry, or None for an old release without one) into `path`; returns its file URL.
def make_manifest(path: str, kit) -> str:
    manifest = {"game": {"version": GAME_VERSION}, "launcher": {"version": LAUNCHER_VERSION}}
    if kit is not None:
        manifest["kit"] = kit
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh)
    return pathlib.Path(path).as_uri()


# Tests reading the release manifest and downloading and unpacking the kit.
class KitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    # A manifest without a kit entry is a release from before the PC option, and the text says what to do.
    def test_manifest_without_kit_is_refused(self):
        url = make_manifest(os.path.join(self.dir, "manifest.json"), None)
        with self.assertRaises(pcbuild.PcBuildError) as caught:
            pcbuild.read_manifest(url)
        self.assertIn("no PC kit", str(caught.exception))

    # A good manifest comes back with its game version and kit entry.
    def test_manifest_is_read(self):
        kit = make_kit(os.path.join(self.dir, "kit.zip"))
        manifest = pcbuild.read_manifest(make_manifest(os.path.join(self.dir, "manifest.json"), kit))
        self.assertEqual((manifest["game"]["version"], manifest["kit"]), (GAME_VERSION, kit))

    # A kit with the right size and checksum downloads and unpacks, with its programs in place.
    def test_kit_downloads_and_extracts(self):
        entry = make_kit(os.path.join(self.dir, "kit.zip"))
        lines = []
        dest = os.path.join(self.dir, "got.zip")
        pcbuild.download_kit(entry, dest, lines.append)
        pcbuild.extract_kit(dest, os.path.join(self.dir, "root"))
        self.assertTrue(os.path.isfile(os.path.join(self.dir, "root", pcbuild.LAUNCHER_EXE)))

    # A kit whose checksum differs from the release's is refused, because it would not be the release's file.
    def test_wrong_checksum_is_refused(self):
        entry = make_kit(os.path.join(self.dir, "kit.zip"))
        entry["sha256"] = "0" * 64
        with self.assertRaises(pcbuild.PcBuildError):
            pcbuild.download_kit(entry, os.path.join(self.dir, "got.zip"), lambda _t: None)

    # An entry that would be written outside the output folder is refused and nothing is extracted.
    def test_zip_slip_is_refused(self):
        make_kit(os.path.join(self.dir, "kit.zip"), {"../escape.txt": b"no"})
        root = os.path.join(self.dir, "root")
        with self.assertRaises(pcbuild.PcBuildError):
            pcbuild.extract_kit(os.path.join(self.dir, "kit.zip"), root)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "escape.txt")))

    # A kit without the install script is not usable, and the missing file is named.
    def test_incomplete_kit_is_refused(self):
        path = os.path.join(self.dir, "kit.zip")
        with zipfile.ZipFile(path, "w") as z:
            z.writestr(pcbuild.LAUNCHER_EXE, b"x")
        with self.assertRaises(pcbuild.PcBuildError) as caught:
            pcbuild.extract_kit(path, os.path.join(self.dir, "root"))
        self.assertIn("install.py", str(caught.exception))


# Tests the install command and the launcher's saved state.
class StateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, pcbuild.GAME_DIR))

    # With CRIWARE DLLs the script gets their folder; without them it is told to go on, so it never asks a question.
    def test_install_command_criware(self):
        with_dlls = pcbuild.install_command("R", "a.apk", "P", "G", "C")
        without = pcbuild.install_command("R", "a.apk", "P", "G", "")
        self.assertEqual(with_dlls[-2:], ["--criware", "C"])
        self.assertEqual(without[-1], "--skip-criware")

    # The version record and settings make the launcher see an installed game of the release's version.
    def test_launcher_state_is_written(self):
        game = os.path.join(self.root, pcbuild.GAME_DIR)
        pcbuild.write_launcher_state(self.root, game, GAME_VERSION, LAUNCHER_VERSION, "", STAMP)
        for folder in (game, self.root):
            with open(os.path.join(folder, pcbuild.VERSION_NAME), encoding="utf-8") as fh:
                self.assertEqual(json.load(fh)["game_version"], GAME_VERSION)
        with open(os.path.join(self.root, pcbuild.CONFIG_NAME), encoding="utf-8") as fh:
            config = json.load(fh)
        self.assertEqual((config["InstalledGameVersion"], config["OutPath"]), (GAME_VERSION, os.path.abspath(game)))

    # A settings file that already exists keeps the player's other choices.
    def test_existing_settings_are_kept(self):
        with open(os.path.join(self.root, pcbuild.CONFIG_NAME), "w", encoding="utf-8") as fh:
            json.dump({"CloseOnLaunch": True}, fh)
        pcbuild.write_launcher_state(self.root, os.path.join(self.root, pcbuild.GAME_DIR), GAME_VERSION, LAUNCHER_VERSION, "", STAMP)
        with open(os.path.join(self.root, pcbuild.CONFIG_NAME), encoding="utf-8") as fh:
            self.assertTrue(json.load(fh)["CloseOnLaunch"])


# Tests the whole run with a stand-in engine and a stand-in install script.
class BuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name
        self.root = os.path.join(self.dir, "out")
        kit = make_kit(os.path.join(self.dir, "kit.zip"))
        self.url = make_manifest(os.path.join(self.dir, "manifest.json"), kit)
        self.log = []
        veil = mock.patch.object(pcbuild, "apply_veil_fix")    # the patched game here has no body bundle; the veil step has its own tests
        self.veil = veil.start()
        self.addCleanup(veil.stop)

    # The engine stand-in: writes the patched APK the install step reads, and returns `code`.
    def engine(self, code=0):
        def run(patched):
            apk = os.path.join(patched, pcbuild.PATCHED_APK)
            os.makedirs(os.path.dirname(apk))
            with open(apk, "wb") as fh:
                fh.write(b"apk")
            return code
        return run

    # The install script stand-in: creates the game program, as the real script does, and returns `code`.
    def script(self, code=0):
        def run(cmd, root, progress):
            game = cmd[cmd.index("--out") + 1]
            os.makedirs(game, exist_ok=True)
            if code == 0:
                with open(os.path.join(game, pcbuild.GAME_EXE), "wb") as fh:
                    fh.write(b"exe")
            return code
        return run

    # A good run leaves the launcher and the game, the version record, and no temporary patched files.
    def test_successful_run(self):
        with mock.patch.object(pcbuild, "run_logged", self.script()):
            code = pcbuild.build_pc(self.root, self.engine(), "", self.log.append, STAMP, self.url)
        self.assertEqual(code, pcbuild.EXIT_OK)
        self.assertTrue(os.path.isfile(os.path.join(self.root, pcbuild.GAME_DIR, pcbuild.GAME_EXE)))
        self.assertFalse(os.path.exists(os.path.join(self.root, pcbuild.PATCHED_DIR)))
        self.assertFalse(os.path.exists(os.path.join(self.root, pcbuild.DOWNLOAD_DIR)))
        with open(os.path.join(self.root, pcbuild.VERSION_NAME), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["game_version"], GAME_VERSION)
        # The in-game updater is in the kit's scripts folder, where the launcher looks for it.
        for name in pcbuild.UPDATER_FILES:
            self.assertTrue(os.path.isfile(os.path.join(self.root, pcbuild.UPDATER_KIT_DIR, name)), name)

    # An installer that lacks one of the updater's files stops before the engine starts, so a long run is not spent on a kit the launcher could not update.
    def test_missing_updater_file_stops_before_the_engine(self):
        engine = mock.Mock(return_value=0)
        with mock.patch.object(pcbuild, "updater_folder", return_value=self.dir):
            code = pcbuild.build_pc(self.root, engine, "", self.log.append, STAMP, self.url)
        self.assertEqual(code, pcbuild.EXIT_NOTHING)
        engine.assert_not_called()

    # A release without a kit stops before the long engine run starts, and writes nothing else.
    def test_missing_kit_stops_before_the_engine(self):
        url = make_manifest(os.path.join(self.dir, "old.json"), None)
        engine = mock.Mock(return_value=0)
        code = pcbuild.build_pc(self.root, engine, "", self.log.append, STAMP, url)
        self.assertEqual(code, pcbuild.EXIT_NOTHING)
        engine.assert_not_called()

    # An engine that did not finish cleanly stops the run, and the install step is not started.
    def test_engine_failure_stops_the_run(self):
        script = mock.Mock(side_effect=self.script())
        with mock.patch.object(pcbuild, "run_logged", script):
            code = pcbuild.build_pc(self.root, self.engine(1), "", self.log.append, STAMP, self.url)
        self.assertEqual(code, pcbuild.EXIT_FAILED)
        script.assert_not_called()
        self.assertFalse(os.path.exists(os.path.join(self.root, pcbuild.VERSION_NAME)))

    # A failed install step keeps the patched files and writes no version record, so the launcher does not report a game that is not there.
    def test_install_failure_keeps_patched_files(self):
        with mock.patch.object(pcbuild, "run_logged", self.script(3)):
            code = pcbuild.build_pc(self.root, self.engine(), "", self.log.append, STAMP, self.url)
        self.assertEqual(code, pcbuild.EXIT_FAILED)
        self.assertTrue(os.path.isdir(os.path.join(self.root, pcbuild.PATCHED_DIR)))
        self.assertFalse(os.path.exists(os.path.join(self.root, pcbuild.VERSION_NAME)))


    # A veil step that cannot go on stops the run before the install step, and keeps the patched files.
    def test_veil_failure_stops_the_run(self):
        self.veil.side_effect = pcbuild.PcBuildError("no body bundle")
        script = mock.Mock(side_effect=self.script())
        with mock.patch.object(pcbuild, "run_logged", script):
            code = pcbuild.build_pc(self.root, self.engine(), "", self.log.append, STAMP, self.url)
        self.assertEqual(code, pcbuild.EXIT_FAILED)
        script.assert_not_called()
        self.assertTrue(os.path.isdir(os.path.join(self.root, pcbuild.PATCHED_DIR)))


# Tests the veil fix step on bundles that are missing or are not the build it is made for.
class VeilTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    # A patched game without the body bundle is refused with a message that names it.
    def test_missing_bundle_is_refused(self):
        with self.assertRaises(pcbuild.PcBuildError) as caught:
            pcbuild.apply_veil_fix(self.tmp.name, lambda line: None)
        self.assertIn(pcbuild.VEIL_BUNDLE, str(caught.exception))

    # A body bundle of another build is refused, and the file is left as it was.
    def test_other_build_is_refused(self):
        path = os.path.join(self.tmp.name, pcbuild.VEIL_BUNDLE)
        with open(path, "wb") as fh:
            fh.write(b"another build")
        with self.assertRaises(pcbuild.PcBuildError):
            pcbuild.apply_veil_fix(self.tmp.name, lambda line: None)
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"another build")

    # A body bundle that already carries the fix is left untouched and the step says so.
    def test_fixed_build_is_left_alone(self):
        path = os.path.join(self.tmp.name, pcbuild.VEIL_BUNDLE)
        with open(path, "wb") as fh:
            fh.write(b"the fixed build")
        lines = []
        with mock.patch.object(pcbuild, "md5_of", return_value=pcbuild.VEIL_FIXED_MD5):
            pcbuild.apply_veil_fix(self.tmp.name, lines.append)
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"the fixed build")
        self.assertEqual(len(lines), 1)

    # The edit file the step reads is the one in the repository, and it holds an edit of the body bundle for Global.
    def test_edit_file_covers_the_bundle(self):
        with open(os.path.join(pcbuild.patch_folder(), pcbuild.VEIL_PATCH), encoding="utf-8") as fh:
            patch = pcbuild.bundleedit.parse(fh.read())
        self.assertTrue(any(b.bundle == pcbuild.VEIL_BUNDLE and pcbuild.VEIL_TARGET in b.targets for b in patch.bundles))


# Tests the PC option's rows and installer data choice in choices.py.
class PcChoicesTests(unittest.TestCase):
    # The CRIWARE folder may stay empty, but the Global game rows may not.
    def test_only_criware_is_optional(self):
        lacking = choices.missing_slots(choices.PC_TARGET, {})
        self.assertNotIn("CRIWARE DLL folder (optional)", lacking)
        self.assertEqual(len(lacking), len(choices.SLOTS["global"]))

    # The engine reads the Global rows, and the CRIWARE row is not one of its inputs.
    def test_engine_reads_global_rows(self):
        values = {"global_files": "C:/g", "criware_dir": "C:/c"}
        inputs, _apks, _meta = choices.engine_inputs(choices.PC_TARGET, values, tempfile.gettempdir())
        self.assertEqual(inputs, [("global_files", "C:/g", None)])

    # The PC option uses the Global installer data file.
    def test_payload_is_the_global_one(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "payload_global.bbp")
            open(path, "wb").close()
            self.assertEqual(choices.find_payload(choices.PC_TARGET, [folder]), path)


if __name__ == "__main__":
    unittest.main()
