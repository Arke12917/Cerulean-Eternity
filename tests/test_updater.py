# Tests the in-game updater's release files and their reference apply code (installer/updsign.py, updstep.py, updrelease.py, updapply.py).
# They use made-up files in a temporary folder, so no game files are needed.

import hashlib
import json
import os
import random
import sys
import contextlib
import http.server
import io
import shutil
import tempfile
import threading
import unittest
from unittest import mock

import support  # noqa: F401  (puts the server code on the import path)

INSTALLER = os.path.join(support.ROOT, "installer")
if INSTALLER not in sys.path:
    sys.path.insert(0, INSTALLER)

import updapply
import updcli
import updpc
import updrelease
import updrun
import updsign
import updstep

# A made-up game file big enough to be sent as a delta (the builder's minimum is 64 KB), from a fixed seed so every run builds the same bytes.
BIG = random.Random(7).randbytes(200 * 1024)
# The same file with a few bytes changed in the middle: a delta of it is tiny.
BIG_EDITED = BIG[:100000] + b"EDITED-BYTES" + BIG[100012:]
# The stamps of the made-up releases.
S0, S1, S2 = "HY-0", "HY-1", "HY-2"
# The two manifest records a made-up game has, as the game writes them (one row per file).
RECORD = '{"BuildNumber":0,"Versions":{"big.ab":{"Md5":"%s","Size":%d,"ResCategory":0,"Language":null},"small.ab":{"Md5":"%s","Size":3,"ResCategory":0,"Language":null}}}'


# The lower-case md5 of `data`.
def md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


# A made-up release as {name: bytes}, with the Manifest and Reader the builder takes.
class Release:
    # `files` is {name: bytes}.
    def __init__(self, files):
        self.files = files    # The release's files.
        self.manifest = {n: (md5(b), len(b)) for n, b in files.items()}    # Its manifest.

    # A Reader over the files: the bytes when the md5 matches, else None.
    def reader(self, name: str, want: str):
        data = self.files.get(name)
        return data if data is not None and md5(data) == want else None


# Makes a temporary game folder holding `files` and a record file for them; the folder is removed when the test ends.
def make_game(test: unittest.TestCase, files):
    folder = tempfile.mkdtemp()
    test.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
    for name, data in files.items():
        with open(os.path.join(folder, name), "wb") as fh:
            fh.write(data)
    with open(os.path.join(folder, "update_version_md5"), "w", encoding="utf-8") as fh:
        fh.write(RECORD % (md5(files["big.ab"]).upper(), len(files["big.ab"]), md5(files["small.ab"]).upper()))
    return folder


# The step between two Releases, built with the real builder.
def step_between(old: Release, new: Release, address=(), from_stamp=S0, to_stamp=S1):
    return updrelease.build_step(old.manifest, new.manifest, old.reader, new.reader, list(address), from_stamp, to_stamp)


class SigningTests(unittest.TestCase):
    # A signature made with a key verifies under its public key and under a list that holds it, and not after the data is changed.
    def test_sign_and_verify(self):
        private, public = updsign.generate()
        sig = updsign.sign(private, b"index")
        self.assertTrue(updsign.verify_one(public, b"index", sig))
        self.assertFalse(updsign.verify_one(public, b"index!", sig))
        other = updsign.generate()[1]
        self.assertTrue(updsign.verify([other, public], b"index", sig))
        self.assertFalse(updsign.verify([other], b"index", sig))

    # A malformed key or signature is a clean "no", never an exception.
    def test_bad_inputs_are_refused(self):
        self.assertFalse(updsign.verify_one(b"short", b"x", b"y" * 64))
        self.assertFalse(updsign.verify_one(updsign.generate()[1], b"x", b"short"))


class FormatTests(unittest.TestCase):
    # A step written and read back is the same, and a cut-off or foreign file is refused.
    def test_step_round_trip(self):
        step = updstep.Step(S0, S1, [updstep.Entry("a.ab", updstep.OP_FULL, 0, "", "ab" * 16, 5, b"blob"), updstep.Entry("b.ab", updstep.OP_REMOVE, 1, "cd" * 16, "", 0, b"")])
        data = updstep.write(step)
        self.assertEqual(updstep.read(data), step)
        with self.assertRaises(ValueError):
            updstep.read(data[:-3])
        with self.assertRaises(ValueError):
            updstep.read(b"NOPE" + data[4:])
        with self.assertRaises(ValueError):
            updstep.read(data + b"x")

    # An index written and read back is the same, including several URLs of a step.
    def test_index_round_trip(self):
        steps = [updrelease.StepInfo(S0, S1, 10, "aa" * 32, ["https://a/1", "https://b/1"]), updrelease.StepInfo(S1, S2, 20, "bb" * 32, ["https://a/2"])]
        changes = [updrelease.Change(1, "a.ab", 0, "", "ab" * 16, 5), updrelease.Change(2, "b.ab", updstep.FLAG_ADDRESS, "cd" * 16, "", 0)]
        data = updrelease.write_index("global", S0, "Fixes\nmore", steps, changes)
        index = updrelease.read_index(data)
        self.assertEqual((index.steps, index.changes), (steps, changes))
        self.assertEqual((index.target, index.baseline, index.latest, index.notes), ("global", S0, S2, "Fixes / more"))
        with self.assertRaises(ValueError):
            updrelease.read_index(b"CEUI2\n")


class BuilderTests(unittest.TestCase):
    # A big file with a small change is a delta far smaller than the file; a small file, a new file and a removed file use the right ops.
    def test_ops_are_chosen(self):
        old = Release({"big.ab": BIG, "small.ab": b"old", "gone.ab": b"x"})
        new = Release({"big.ab": BIG_EDITED, "small.ab": b"new", "added.ab": b"fresh"})
        step = step_between(old, new)
        ops = {e.name: e for e in step.entries}
        self.assertEqual(ops["big.ab"].op, updstep.OP_DELTA)
        self.assertLess(len(ops["big.ab"].blob), 2000)
        self.assertEqual(ops["small.ab"].op, updstep.OP_FULL)
        self.assertEqual(ops["added.ab"].base_md5, "")
        self.assertEqual(ops["gone.ab"].op, updstep.OP_REMOVE)

    # An unreadable file or a file with the wrong md5 stops the build, so a step is never made from the wrong files.
    def test_missing_file_stops_the_build(self):
        old = Release({"big.ab": BIG})
        new = Release({"big.ab": BIG_EDITED})
        with self.assertRaises(ValueError):
            updrelease.build_step(old.manifest, new.manifest, lambda n, m: None, new.reader, [], S0, S1)
        with self.assertRaises(ValueError):
            updrelease.build_step(old.manifest, new.manifest, old.reader, lambda n, m: None, [], S0, S1)


# Builds the index and the step files for a made-up series of releases: returns the parsed Index and {url: step bytes}.
def make_index(releases, address=()):
    infos, blobs, changes = [], {}, []
    for n, (old, new) in enumerate(zip(releases, releases[1:], strict=False), start=1):
        step = step_between(old, new, address=address, from_stamp="HY-%d" % (n - 1), to_stamp="HY-%d" % n)
        info, data = updrelease.describe(step, ["u-%d" % n])
        infos.append(info)
        blobs["u-%d" % n] = data
        changes += updrelease.changes_of(step, n)
    return updrelease.read_index(updrelease.write_index("global", "HY-0", "", infos, changes)), blobs


# A made-up download function over `blobs` that counts what it served.
class Server:
    def __init__(self, blobs):
        self.blobs = blobs
        self.served = []    # The URLs asked for, in order.

    # The fetch function the updater takes.
    def fetch(self, urls):
        self.served.append(urls[0])
        return self.blobs[urls[0]]


class ApplyTests(unittest.TestCase):
    # Releases used by the apply tests: R0 -> R1 changes both files, R1 -> R2 changes the small one again.
    def setUp(self):
        self.r0 = Release({"big.ab": BIG, "small.ab": b"v0"})
        self.r1 = Release({"big.ab": BIG_EDITED, "small.ab": b"v1"})
        self.r2 = Release({"big.ab": BIG_EDITED, "small.ab": b"v2"})

    # The bytes of a file in a game folder.
    def read(self, game, name):
        with open(os.path.join(game, name), "rb") as fh:
            return fh.read()

    # Writes `data` as the file `name` of the folder `folder`.
    def put(self, folder, name, data):
        with open(os.path.join(folder, name), "wb") as fh:
            fh.write(data)

    # A temporary folder that stands for the game's import folder.
    def import_folder(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        return folder

    # An update turns the files and the record into the new release's and leaves no work folder behind.
    def test_apply_updates_files_and_record(self):
        index, blobs = make_index([self.r0, self.r1])
        game = make_game(self, self.r0.files)
        updapply.update(index, game, Server(blobs).fetch, ["update_version_md5"])
        self.assertEqual(self.read(game, "big.ab"), BIG_EDITED)
        self.assertEqual(self.read(game, "small.ab"), b"v1")
        record = self.read(game, "update_version_md5").decode()
        self.assertIn(md5(BIG_EDITED).upper(), record)
        self.assertIn(md5(b"v1").upper(), record)
        self.assertFalse(os.path.exists(os.path.join(game, updapply.WORK_DIR)))

    # Running again downloads nothing: the files themselves say they are current.
    def test_current_game_downloads_nothing(self):
        index, blobs = make_index([self.r0, self.r1])
        game = make_game(self, self.r0.files)
        updapply.update(index, game, Server(blobs).fetch, ["update_version_md5"])
        self.assertFalse(updapply.pending(updapply.assess(index, game, ["update_version_md5"], "")))
        updapply.update(index, game, lambda urls: self.fail("nothing to download"), ["update_version_md5"])

    # A file that is none of the releases stops the update before anything is written.
    def test_wrong_file_changes_nothing(self):
        files = dict(self.r0.files)
        files["small.ab"] = b"modified by the player"
        index, blobs = make_index([self.r0, self.r1])
        game = make_game(self, files)
        with self.assertRaises(ValueError):
            updapply.update(index, game, Server(blobs).fetch, ["update_version_md5"])
        self.assertEqual(self.read(game, "big.ab"), BIG)
        self.assertEqual(self.read(game, "small.ab"), b"modified by the player")

    # An address file that differs (the player runs their own server) is skipped and reported; the other files are still updated.
    def test_address_file_of_another_server_is_skipped(self):
        files = dict(self.r0.files)
        files["small.ab"] = b"own server"
        index, blobs = make_index([self.r0, self.r1], address=["small.ab"])
        game = make_game(self, files)
        left = updapply.update(index, game, Server(blobs).fetch, ["update_version_md5"])
        self.assertEqual(left, ["small.ab"])
        self.assertEqual(self.read(game, "small.ab"), b"own server")
        self.assertEqual(self.read(game, "big.ab"), BIG_EDITED)

    # An error while the files are being written puts every file and the record back as they were.
    def test_failure_rolls_back(self):
        index, blobs = make_index([self.r0, self.r1])
        game = make_game(self, self.r0.files)
        before = {n: self.read(game, n) for n in ("big.ab", "small.ab", "update_version_md5")}
        real_write = updapply._write
        calls = []

        def failing_write(path, data):
            calls.append(path)
            if len(calls) == 2:
                raise OSError("disk full")
            real_write(path, data)

        with mock.patch.object(updapply, "_write", failing_write):
            with self.assertRaises(OSError):
                updapply.update(index, game, Server(blobs).fetch, ["update_version_md5"])
        for name, data in before.items():
            self.assertEqual(self.read(game, name), data)

    # After a crash the journal is still there; the next start puts the saved files back before it looks at anything.
    def test_crash_leftovers_are_recovered(self):
        index, blobs = make_index([self.r0, self.r1])
        game = make_game(self, self.r0.files)
        work = os.path.join(game, updapply.WORK_DIR)
        os.makedirs(os.path.join(work, updapply.BACKUP_DIR))
        self.put(os.path.join(work, updapply.BACKUP_DIR), "small.ab", b"v0")
        with open(os.path.join(work, updapply.JOURNAL), "w", encoding="utf-8") as fh:
            fh.write("small.ab\n")
        self.put(game, "small.ab", b"half written")
        updapply.update(index, game, Server(blobs).fetch, ["update_version_md5"])
        self.assertEqual(self.read(game, "small.ab"), b"v1")

    # A game two releases behind gets both steps; one release behind gets only the second; a current game gets nothing.
    def test_only_the_needed_steps_are_downloaded(self):
        index, blobs = make_index([self.r0, self.r1, self.r2])
        behind2, behind1 = make_game(self, self.r0.files), make_game(self, self.r1.files)
        server = Server(blobs)
        updapply.update(index, behind2, server.fetch, ["update_version_md5"])
        self.assertEqual((self.read(behind2, "small.ab"), server.served), (b"v2", ["u-1", "u-2"]))
        server = Server(blobs)
        updapply.update(index, behind1, server.fetch, ["update_version_md5"])
        self.assertEqual((self.read(behind1, "small.ab"), server.served), (b"v2", ["u-2"]))

    # The failsafe: an updated game whose file was put back to an older release (the game's own import does this) is updated again, with no note of the earlier run.
    def test_older_file_put_back_is_updated_again(self):
        index, blobs = make_index([self.r0, self.r1, self.r2])
        game = make_game(self, self.r0.files)
        updapply.update(index, game, Server(blobs).fetch, ["update_version_md5"])
        self.put(game, "small.ab", b"v1")
        updapply.update(index, game, Server(blobs).fetch, ["update_version_md5"])
        self.assertEqual(self.read(game, "small.ab"), b"v2")

    # A fresh or half-finished install from an older payload: the update folder lacks the file but the import folder holds the old release; the file is rebuilt there, for the game's own import to copy.
    def test_missing_file_is_rebuilt_in_the_import_folder(self):
        index, blobs = make_index([self.r0, self.r1])
        game, copies = make_game(self, {"big.ab": BIG_EDITED, "small.ab": b"v1"}), self.import_folder()
        os.remove(os.path.join(game, "small.ab"))
        self.put(copies, "small.ab", b"v0")
        left = updapply.update(index, game, Server(blobs).fetch, ["update_version_md5"], import_dir=copies)
        self.assertEqual((left, self.read(copies, "small.ab")), ([], b"v1"))
        self.assertFalse(os.path.exists(os.path.join(game, "small.ab")))
        self.assertEqual(os.listdir(copies), ["small.ab"])

    # A stale import copy of a file that the update folder already has right is deleted so the game does not meet it; a copy that is already final stays.
    def test_stale_import_copy_is_deleted(self):
        index, blobs = make_index([self.r0, self.r1])
        game, copies = make_game(self, self.r0.files), self.import_folder()
        self.put(copies, "small.ab", b"v0")
        self.put(copies, "big.ab", BIG_EDITED)
        updapply.update(index, game, Server(blobs).fetch, ["update_version_md5"], import_dir=copies)
        self.assertEqual((self.read(game, "small.ab"), os.listdir(copies)), (b"v1", ["big.ab"]))

    # A file in neither folder is reported as absent and nothing is built: the game's own copy has to bring it first.
    def test_absent_file_is_left_to_the_game(self):
        index, blobs = make_index([self.r0, self.r1])
        game = make_game(self, {"big.ab": BIG_EDITED, "small.ab": b"v1"})
        os.remove(os.path.join(game, "small.ab"))
        self.assertEqual(updapply.assess(index, game, ["update_version_md5"], "").absent, ["small.ab"])

    # A file that is right but whose record row still has the old md5 gets its row corrected, without any download.
    def test_stale_record_row_is_corrected(self):
        index, blobs = make_index([self.r0, self.r1])
        game = make_game(self, self.r1.files)
        self.put(game, "update_version_md5", (RECORD % (md5(BIG).upper(), len(BIG), md5(b"v0").upper())).encode())
        self.assertTrue(updapply.pending(updapply.assess(index, game, ["update_version_md5"], "")))
        updapply.update(index, game, lambda urls: self.fail("nothing to download"), ["update_version_md5"])
        self.assertIn(md5(b"v1").upper(), self.read(game, "update_version_md5").decode())

    # A step whose bytes do not match the signed index is refused before it is read.
    def test_tampered_step_is_refused(self):
        index, blobs = make_index([self.r0, self.r1])
        game = make_game(self, self.r0.files)
        with self.assertRaises(ValueError):
            updapply.update(index, game, lambda urls: blobs[urls[0]][:-1] + b"X", ["update_version_md5"])
        self.assertEqual(self.read(game, "small.ab"), b"v0")

    # The record patcher changes, adds and removes rows and leaves the rest of the text alone.
    def test_patch_record(self):
        text = RECORD % ("A" * 32, 10, "B" * 32)
        changed = updapply.patch_record(text, "small.ab", "c" * 32, 7)
        self.assertIn('"small.ab":{"Md5":"%s","Size":7,"ResCategory":0' % ("C" * 32), changed)
        added = updapply.patch_record(text, "new.ab", "d" * 32, 9)
        self.assertIn('"new.ab":{"Md5":"%s","Size":9' % ("D" * 32), added)
        removed = updapply.patch_record(text, "small.ab", "", 0)
        self.assertNotIn("small.ab", removed)
        self.assertEqual(removed.count("{"), text.count("{") - 1)


class PcTests(unittest.TestCase):
    # The PC reader returns the repacked bytes of what the inner reader finds, and nothing when the inner reader finds nothing.
    def test_pc_reader_repacks(self):
        release = Release({"a.ab": b"android form"})
        read = updpc.pc_reader(release.reader, lambda raw: raw.upper())
        self.assertEqual(read("a.ab", md5(b"android form")), b"ANDROID FORM")
        self.assertIsNone(read("a.ab", md5(b"other")))

    # A step built through the PC reader carries the PC form's md5s, so a PC game holding the repacked old file is brought to the repacked new file.
    def test_pc_step_updates_a_pc_game(self):
        old, new = Release({"a.ab": b"old android"}), Release({"a.ab": b"new android"})

        # A made-up repack: the PC form is the Android form with a prefix.
        def repack(raw):
            return b"PC:" + raw

        step = updrelease.build_step(old.manifest, new.manifest, updpc.pc_reader(old.reader, repack), updpc.pc_reader(new.reader, repack), [], S0, S1)
        info, data = updrelease.describe(step, ["u"])
        index = updrelease.read_index(updrelease.write_index("pc", S0, "", [info], updrelease.changes_of(step, 1)))
        game = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(game, ignore_errors=True))
        with open(os.path.join(game, "a.ab"), "wb") as fh:
            fh.write(b"PC:old android")
        updapply.update(index, game, lambda urls: data, [])
        with open(os.path.join(game, "a.ab"), "rb") as fh:
            self.assertEqual(fh.read(), b"PC:new android")

    # load_transform finds the repack function in a scripts folder and hands back a callable that sets nothing else.
    def test_load_transform_reads_a_scripts_folder(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        with open(os.path.join(folder, updpc.REPACK_MODULE + ".py"), "w", encoding="utf-8") as fh:
            fh.write("KEY_BYTES = bytes(16)\ndef pc_form(raw, bname=''):\n    return b'X' + raw\n")
        self.addCleanup(lambda: sys.modules.pop(updpc.REPACK_MODULE, None))
        self.assertEqual(updpc.load_transform(folder)(b"y"), b"Xy")


class RunnerTests(unittest.TestCase):
    # Starts a local web server over a new folder; returns (served folder, base address). It is stopped when the test ends.
    def start_server(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(folder, ignore_errors=True))

        # A handler over the folder that does not write a line per request into the test output.
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *a, **k):
                super().__init__(*a, directory=folder, **k)

            def log_message(self, *a):
                pass

        handler = Quiet
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        return folder, "http://127.0.0.1:%d/" % httpd.server_port

    # Publishes a signed index and step for BIG -> BIG_EDITED into the served folder; returns (base address, public key hex, a game folder holding BIG).
    def publish(self, sign_with_other_key=False):
        served, base = self.start_server()
        private, public = updsign.generate()
        step = step_between(Release({"big.ab": BIG}), Release({"big.ab": BIG_EDITED}))
        info, data = updrelease.describe(step, [base + "step.ceus"])
        text = updrelease.write_index("pc", S0, "A fix", [info], updrelease.changes_of(step, 1))
        signer = updsign.generate()[0] if sign_with_other_key else private
        for name, blob in (("index_pc.txt", text), ("index_pc.sig", updsign.sign(signer, text)), ("step.ceus", data)):
            with open(os.path.join(served, name), "wb") as fh:
                fh.write(blob)
        game = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(game, ignore_errors=True))
        with open(os.path.join(game, "big.ab"), "wb") as fh:
            fh.write(BIG)
        return base, public.hex(), game

    # Runs the runner with `args`; returns (exit code, the lines it printed).
    def run_runner(self, args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = updrun.main(args)
        return code, out.getvalue().splitlines()

    # check reports the update with its size and notes, apply brings the file up to date, and check then says current.
    def test_check_apply_check(self):
        base, key, game = self.publish()
        common = ["--game-dir", game, "--base", base, "--key", key]
        code, lines = self.run_runner(["check"] + common)
        self.assertEqual(code, 0)
        self.assertTrue(lines[0].startswith("STATUS update " + S1), lines)
        self.assertEqual(lines[1], "NOTES A fix")
        code, lines = self.run_runner(["apply"] + common)
        self.assertEqual((code, lines[-1]), (0, "STATUS done"))
        with open(os.path.join(game, "big.ab"), "rb") as fh:
            self.assertEqual(fh.read(), BIG_EDITED)
        self.assertEqual(self.run_runner(["check"] + common), (0, ["STATUS current"]))

    # An index signed by another key is refused and nothing is changed.
    def test_wrong_signature_is_refused(self):
        base, key, game = self.publish(sign_with_other_key=True)
        code, lines = self.run_runner(["apply", "--game-dir", game, "--base", base, "--key", key])
        self.assertEqual(code, 1)
        self.assertTrue(lines[0].startswith("ERROR"), lines)
        with open(os.path.join(game, "big.ab"), "rb") as fh:
            self.assertEqual(fh.read(), BIG)

    # With both built-in key slots empty and none given the runner refuses to trust any index, and says so before it asks the network for anything.
    def test_no_key_is_refused(self):
        with mock.patch.object(updrun, "PUBLIC_KEY_A", ""), mock.patch.object(updrun, "PUBLIC_KEY_B", ""):
            code, lines = self.run_runner(["check", "--game-dir", tempfile.gettempdir(), "--base", "http://127.0.0.1:1/"])
        self.assertEqual((code, lines), (1, ["ERROR no update key is built in"]))


class CommandLineTests(unittest.TestCase):
    # Writes a made-up game manifest of `files` into the temporary folder `folder` and returns its path.
    def manifest(self, folder, files, name):
        path = os.path.join(folder, name)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"Versions": {n: {"Md5": md5(b).upper(), "Size": len(b)} for n, b in files.items()}}, fh)
        return path

    # init writes a signed index with no steps, and a game with any files counts as current under it.
    def test_init_writes_an_empty_signed_index(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        key, pub = os.path.join(folder, "key.pem"), os.path.join(folder, "pub.txt")
        updcli.main(["keygen", "--private", key, "--public", pub])
        with open(pub, encoding="utf-8") as fh:
            public = fh.read().strip()
        self.assertEqual(updcli.main(["init", "--target", "pc", "--baseline", S0, "--key", key, "--out", folder]), 0)
        with open(os.path.join(folder, "index_pc.txt"), "rb") as fh:
            index = updrelease.read_index(fh.read())
        self.assertEqual((index.target, index.baseline, index.latest, index.steps, index.changes), ("pc", S0, S0, [], []))
        self.assertEqual(updcli.main(["verify", "--index", os.path.join(folder, "index_pc.txt"), "--sig", os.path.join(folder, "index_pc.sig"), "--public", public]), 0)
        self.assertFalse(updapply.pending(updapply.assess(index, make_game(self, {"big.ab": BIG, "small.ab": b"x"}), [], "")))

    # keygen refuses to replace a key; build writes a step, an index and a signature that verify, and a second build keeps the first step in the index.
    def test_keygen_build_verify(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        key, pub = os.path.join(folder, "key.pem"), os.path.join(folder, "pub.txt")
        updcli.main(["keygen", "--private", key, "--public", pub])
        with self.assertRaises(SystemExit):
            updcli.main(["keygen", "--private", key, "--public", pub])
        with open(pub, encoding="utf-8") as fh:
            public = fh.read().strip()
        r0, r1, r2 = Release({"small.ab": b"v0"}), Release({"small.ab": b"v1"}), Release({"small.ab": b"v2"})
        roots = {}
        for n, r in (("r0", r0), ("r1", r1), ("r2", r2)):
            roots[n] = os.path.join(folder, n)
            os.makedirs(roots[n])
            with open(os.path.join(roots[n], "small.ab"), "wb") as fh:
                fh.write(r.files["small.ab"])
        out = os.path.join(folder, "out")
        common = ["--target", "global", "--baseline", S0, "--url-base", "https://example/u", "--key", key, "--out", out]
        updcli.main(["build", "--from-stamp", S0, "--to-stamp", S1, "--old-manifest", self.manifest(folder, r0.files, "m0"), "--new-manifest", self.manifest(folder, r1.files, "m1"), "--old-root", roots["r0"], "--new-root", roots["r1"]] + common)
        index_path = os.path.join(out, "index_global.txt")
        updcli.main(["build", "--from-stamp", S1, "--to-stamp", S2, "--old-manifest", self.manifest(folder, r1.files, "m1"), "--new-manifest", self.manifest(folder, r2.files, "m2"), "--old-root", roots["r1"], "--new-root", roots["r2"], "--previous-index", index_path] + common)
        with open(index_path, "rb") as fh:
            index = updrelease.read_index(fh.read())
        self.assertEqual([(s.from_stamp, s.to_stamp) for s in index.steps], [(S0, S1), (S1, S2)])
        self.assertEqual(updcli.main(["verify", "--index", index_path, "--sig", os.path.join(out, "index_global.sig"), "--public", public]), 0)
        with open(index_path, "ab") as fh:
            fh.write(b"tampered\n")
        self.assertEqual(updcli.main(["verify", "--index", index_path, "--sig", os.path.join(out, "index_global.sig"), "--public", public]), 1)


if __name__ == "__main__":
    unittest.main()
