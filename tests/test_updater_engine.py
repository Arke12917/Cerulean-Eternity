# Tests the in-game updater's C# code (patches/dll/updater) against the Python reference (installer/updapply.py, updrelease.py, chunkdelta.py, updsign.py).
# The C# code is built into a small desktop test program (patches/dll/updater/harness) that runs the updater's own check and apply code.
# Each scenario is run twice, with the C# code and with the Python code, on two copies of the same game folder, and every file must come out the same.
# They need the .NET SDK and are skipped without it. They use made-up files and a web server on the local machine.

import filecmp
import hashlib
import http.server
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request

import support  # noqa: F401  (puts the server code on the import path)

INSTALLER = os.path.join(support.ROOT, "installer")
if INSTALLER not in sys.path:
    sys.path.insert(0, INSTALLER)

import chunkdelta
import updapply
import updrelease
import updrun
import updsign

# The folder of the C# updater and the test program inside it.
UPDATER_DIR = os.path.join(support.ROOT, "patches", "dll", "updater")
HARNESS_DIR = os.path.join(UPDATER_DIR, "harness")
# The two record files the Android and iOS games keep next to their files; the PC game has none.
RECORDS = ["update_version_md5", "remote_version_md5"]
# The file the C# code writes its log to; the Python code writes none, so the comparison ignores it.
CS_LOG = "ce_update_log.txt"
# Made-up game files: a big one (big enough to be sent as a delta, whose minimum is 64 KB) in two versions, from a fixed seed so every run builds the same bytes.
BIG = random.Random(3).randbytes(300000)
BIG_EDITED = BIG[:150000] + b"EDIT" + BIG[150004:]


# The MD5 of `data` as lowercase hex, the sum the game's records and the index use.
def md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


# The text of a record file that lists `files`, in the game's own layout.
def record(files: dict) -> str:
    rows = ",".join('"%s":{"Md5":"%s","Size":%d,"ResCategory":0,"Language":null}' % (n, md5(b).upper(), len(b)) for n, b in sorted(files.items()))
    return '{"BuildNumber":0,"Versions":{' + rows + "}}"


# Makes a temporary folder holding `files` and, unless `records` is False, both record files listing `listed` (default: the same files).
def make_folder(test: unittest.TestCase, files: dict, listed: dict = None, records: bool = True) -> str:
    folder = tempfile.mkdtemp()
    test.addCleanup(lambda: shutil.rmtree(folder, ignore_errors=True))
    for name, data in files.items():
        with open(os.path.join(folder, name), "wb") as fh:
            fh.write(data)
    if records:
        for name in RECORDS:
            with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
                fh.write(record(files if listed is None else listed))
    return folder


# True when the two folders hold the same files with the same bytes (the C# log is not compared).
def same_folders(a: str, b: str) -> bool:
    names = (set(os.listdir(a)) | set(os.listdir(b))) - {CS_LOG}
    return all(os.path.exists(os.path.join(a, n)) and os.path.exists(os.path.join(b, n)) and filecmp.cmp(os.path.join(a, n), os.path.join(b, n), shallow=False) for n in names)


class EngineTests(unittest.TestCase):
    harness = ""

    # Builds the test program once for all tests of this class.
    @classmethod
    def setUpClass(cls):
        if shutil.which("dotnet") is None:
            raise unittest.SkipTest("the .NET SDK is not installed")
        out = tempfile.mkdtemp()
        cls.addClassCleanup(lambda: shutil.rmtree(out, ignore_errors=True))
        done = subprocess.run(["dotnet", "build", HARNESS_DIR, "-c", "Release", "-o", out], capture_output=True, text=True)
        if done.returncode != 0:
            raise AssertionError("the updater's C# code does not build:\n" + done.stdout[-2000:])
        cls.harness = os.path.join(out, "harness.dll")

    # Runs the test program with `args` and returns what it printed.
    def harness_run(self, *args: str) -> str:
        done = subprocess.run(["dotnet", self.harness, *args], capture_output=True, text=True, timeout=300)
        return done.stdout.strip()

    # Starts a web server over a new folder; returns (the folder, the base address). It is stopped when the test ends.
    def start_server(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(folder, ignore_errors=True))

        # A handler over the folder that does not write a line per request into the test output.
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *a, **k):
                super().__init__(*a, directory=folder, **k)

            def log_message(self, *a):
                pass

        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        return folder, "http://127.0.0.1:%d/" % httpd.server_port

    # Publishes the steps between the releases `rels` (each a dict of file name to bytes) and returns (the parsed index, the path of the index file).
    # `address` names the files that carry the player's server address, which the updater must not touch.
    def publish(self, rels: list, address: tuple = ()):
        served, base = self.start_server()
        infos, changes = [], []
        for n, (old, new) in enumerate(zip(rels, rels[1:], strict=False), start=1):
            old_m = {k: (md5(b), len(b)) for k, b in old.items()}
            new_m = {k: (md5(b), len(b)) for k, b in new.items()}
            step = updrelease.build_step(old_m, new_m, lambda k, m, o=old: o.get(k) if k in o and md5(o[k]) == m else None, lambda k, m, w=new: w[k], list(address), "HY-%d" % (n - 1), "HY-%d" % n)
            info, data = updrelease.describe(step, ["%ss%d.ceus" % (base, n)])
            with open(os.path.join(served, "s%d.ceus" % n), "wb") as fh:
                fh.write(data)
            infos.append(info)
            changes += updrelease.changes_of(step, n)
        text = updrelease.write_index("global", "HY-0", "", infos, changes)
        path = os.path.join(served, "index.txt")
        with open(path, "wb") as fh:
            fh.write(text)
        return updrelease.read_index(text), path

    # Runs one scenario with both implementations and checks that they leave the same files and say the same thing.
    # `game` is the game folder's files, `copies` the import folder's files (None for no import folder), `fresh` makes the game folder empty, with no records either (a first launch).
    def compare(self, rels: list, game: dict, copies: dict = None, address: tuple = (), listed: dict = None, fresh: bool = False, fails: bool = False):
        index, index_path = self.publish(rels, address)
        py_game, cs_game = (make_folder(self, {} if fresh else game, listed, records=not fresh) for _ in range(2))
        py_import = cs_import = ""
        if copies is not None:
            py_import, cs_import = (make_folder(self, copies, records=False) for _ in range(2))
        failed = False
        try:
            updapply.update(index, py_game, lambda urls: urllib.request.urlopen(urls[0]).read(), RECORDS, py_import)
        except ValueError:
            failed = True
        said = self.harness_run("update", cs_game, cs_import or "-", index_path)
        self.assertEqual(said.startswith("FAILED"), failed, said)
        self.assertEqual(failed, fails, said)
        self.assertTrue(same_folders(py_game, cs_game), "the game folders differ after: " + said)
        if copies is not None:
            self.assertTrue(same_folders(py_import, cs_import), "the import folders differ after: " + said)

    # Three releases of a made-up game: s.ab changes in each, big.ab once, one file is added and one is removed.
    R0 = {"big.ab": BIG, "s.ab": b"one", "gone.ab": b"bye"}
    R1 = {"big.ab": BIG_EDITED, "s.ab": b"two", "new.ab": b"fresh"}
    R2 = {"big.ab": BIG_EDITED, "s.ab": b"three", "new.ab": b"fresh"}

    # A game two releases behind is brought up to date by both steps in order.
    def test_two_steps(self):
        self.compare([self.R0, self.R1, self.R2], self.R0)

    # A game one release behind needs only the last step.
    def test_one_step(self):
        self.compare([self.R0, self.R1, self.R2], self.R1)

    # A game that is already current is left alone.
    def test_current_game(self):
        self.compare([self.R0, self.R1, self.R2], self.R2)

    # An older file put back over a new one (by the game's own import) is rebuilt.
    def test_old_file_put_back(self):
        self.compare([self.R0, self.R1, self.R2], {**self.R2, "s.ab": b"two"})

    # Files at the new release with the records still listing the old one get their record rows fixed.
    def test_record_rows_stale(self):
        self.compare([self.R0, self.R1], self.R1, listed=self.R0)

    # A half install: a file is missing from the game folder and the import folder holds the old copy, which is rebuilt there.
    def test_half_install_with_import_folder(self):
        gone = {k: v for k, v in self.R1.items() if k != "s.ab"}
        self.compare([self.R0, self.R1], gone, copies={"s.ab": b"one", "other.txt": b"keep"})

    # A file that carries the player's own server address is left as it is.
    def test_address_file_is_left_alone(self):
        self.compare([self.R0, self.R1], {"big.ab": BIG, "s.ab": b"MY OWN SERVER", "gone.ab": b"bye"}, address=("s.ab",))

    # A file that is not any release's is a player's edit: both implementations refuse and touch nothing.
    def test_unknown_file_is_refused(self):
        self.compare([self.R0, self.R1], {**self.R0, "s.ab": b"player edit"}, fails=True)

    # A first launch with the old files only in the import folder.
    def test_fresh_install_old_payload(self):
        self.compare([self.R0, self.R1], self.R0, copies=self.R0, fresh=True)

    # A first launch with the current files only in the import folder.
    def test_fresh_install_current_payload(self):
        self.compare([self.R0, self.R1], self.R1, copies=self.R1, fresh=True)

    # A first launch with no files anywhere: there is nothing to rebuild and nothing is changed.
    def test_fresh_install_nothing_anywhere(self):
        self.compare([self.R0, self.R1], self.R1, fresh=True)

    # The C# signature check accepts what the Python signer makes and refuses a changed message or another key.
    def test_ed25519_matches_the_python_signer(self):
        private, public = updsign.generate()
        message = b"the signed index"
        signature = updsign.sign(private, message)
        message_file = os.path.join(tempfile.mkdtemp(), "message")
        self.addCleanup(lambda: shutil.rmtree(os.path.dirname(message_file), ignore_errors=True))
        with open(message_file, "wb") as fh:
            fh.write(message)
        self.assertTrue(self.harness_run("ed25519", public.hex(), message_file, signature.hex()).startswith("valid"))
        self.assertTrue(self.harness_run("ed25519", updsign.generate()[1].hex(), message_file, signature.hex()).startswith("invalid"))
        with open(message_file, "wb") as fh:
            fh.write(message + b"!")
        self.assertTrue(self.harness_run("ed25519", public.hex(), message_file, signature.hex()).startswith("invalid"))

    # The C# delta reader gives the same bytes as the Python one.
    def test_delta_matches_python(self):
        delta = chunkdelta.make(BIG, BIG_EDITED)
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(folder, ignore_errors=True))
        base_file, delta_file = os.path.join(folder, "base"), os.path.join(folder, "delta")
        for path, data in ((base_file, BIG), (delta_file, delta)):
            with open(path, "wb") as fh:
                fh.write(data)
        self.assertEqual(self.harness_run("filedelta", base_file, delta_file), "md5=%s size=%d" % (md5(BIG_EDITED), len(BIG_EDITED)))


class KeyTests(unittest.TestCase):
    # The keys and the index address of the C# updater and of the PC runner are the same, so one release key and one address serve all four targets.
    def test_keys_agree_between_c_sharp_and_python(self):
        with open(os.path.join(UPDATER_DIR, "CeKeys.cs"), encoding="utf-8") as fh:
            source = fh.read()

        # The value of the constant `name` in CeKeys.cs.
        def constant(name: str) -> str:
            return re.search(r'const string %s = "([^"]*)";' % name, source).group(1)

        self.assertEqual(constant("PublicKeyA"), updrun.PUBLIC_KEY_A)
        self.assertEqual(constant("PublicKeyB"), updrun.PUBLIC_KEY_B)
        self.assertEqual(constant("IndexBase"), updrun.INDEX_BASE)


if __name__ == "__main__":
    unittest.main()
