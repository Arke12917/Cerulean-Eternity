# The desktop installer engine: the payload plus the player's own files become the install folder of one target.
# Usage: python install.py --payload P.bbp --out OUT --mode full|update --input label=path [--jobs 4].
# An input is label=path, and a path inside an APK or zip adds @prefix, as in cn_apk=FILE.apk@assets/assetbundles/.
# Mode "full" writes every file of the target (originals copied, patched and new): the whole install folder.
# Mode "update" writes only the files the player's existing install lacks.
# That is everything except the copies out of the payload's `install_pools`.
# The player always supplies ALL inputs, because the originals are needed to rebuild the patched files.
# The mode only chooses what is written. The order of work is: 1. Scan the inputs by content. 2.
# Check that every row can be produced. A missing or wrong input is reported BEFORE anything is written, with its pool. 3.
# Produce each file: copies are streamed and hashed, rebuilds run in a process pool. 4.
# Check every output file against its row's md5 and size. 5. Write installer_manifest.json.
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Set, Tuple
import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import addressfix
import ioscert
import iparecipe
import ipasign
import payload as payload_mod
import pools
import servermanifest
import updatecheck
import urlfix

# The version of THIS installer's engine.
# A payload names the lowest engine it needs (`min_installer`, 1 when it says nothing): 2 = the iOS IPA step (iparecipe.py).
# Raise it whenever the engine learns something an older installer would silently skip, such as a new row kind or recipe section.
# The payload builders then write the new minimum.
ENGINE_VERSION = 2
# The sub-folder of the output that holds the game's asset bundles for the iOS build.
# The output root also holds ipa/ and the manifest, and is what the player copies to the iPad with devicewin.py.
# The game's folder picker is then pointed at this sub-folder.
# Android outputs keep the bundles directly in the output folder.
IOS_ASSET_DIR = "Asset Files"
# Exit codes: 0 all good, 1 some files failed, 2 nothing was written because the inputs or the installer do not fit.
EXIT_OK, EXIT_FAILED, EXIT_REFUSED = 0, 1, 2
# A progress line is written every this many copied files, and every this many rebuilt delta files.
# Other kinds are slow and always get a line.
COPY_TICK, DELTA_TICK = 500, 50
# Characters of an error text kept in the failure list, so one long traceback does not bury the others.
ERROR_LIMIT = 300
# How many failures are listed at the end of a run.
FAILURES_SHOWN = 20
# Name of the file that records what a run wrote, and the default place of the player's APK signing key.
MANIFEST_NAME = "installer_manifest.json"
# Where the player's APK signing key is kept when none is given; `~` is the user's home folder.
DEFAULT_KEY_PATH = os.path.join("~", ".cerulean_eternity", "signing.pem")
# The text at the top of the command line help.
DESCRIPTION = "Builds the install folder of one target from the payload and the player's own game files."

# A function that writes one line to the progress log.
Progress = Callable[[str], None]
# One payload row, as it is stored in the index.
Row = Dict[str, Any]

# Per worker process: the payload reader, the index of the player's files, the RC4 key and the server address (see _init).
_W: Dict[str, Any] = {}


# Raised to end a run early with an exit code, after the reason was written to the progress log.
class Stop(Exception):
    # `code` is the exit code of the run.
    def __init__(self, code: int) -> None:
        super().__init__(code)
        self.code = code    # The exit code the run ends with.


# Sets up one worker process: opens the payload and keeps the file index, key and server address the row builders need.
def _init(payload_path: str, index: Dict[Any, Any], key: Optional[bytes], server: Optional[str] = None) -> None:
    _W["rd"] = payload_mod.Reader(payload_path)
    _W["index"] = index
    _W["key"] = key
    _W["server"] = server


# The bytes of the player's input file with this md5 and size; ops.Missing when there is none.
def _fetch(md5: str, size: int) -> bytes:
    import ops
    hit = _W["index"].get((md5, size))
    if hit is None:
        raise ops.Missing("%s (%d bytes)" % (md5, size))
    return pools.read(hit[1])


# Builds a pack row, then writes the player's server into it when the pack carries the dev LAN address.
# The pack as built is checked against the recipe's own md5 and size first, so a wrong input cannot reach the address step.
def _build_pack(row: Row) -> bytes:
    import ops
    data = ops.apply_pack(row, _fetch, _W["rd"], _W["key"])
    if row.get("lan"):
        if hashlib.md5(data).hexdigest().upper() != row["lan"][0] or len(data) != row["lan"][1]:
            raise ValueError("pack before the server address differs from the recipe's")
        data = urlfix.pack_server(data, _W["key"], _W["server"])
    return data


# The bytes of one non-copy output file for `row`, by the row's kind.
# A kind this engine does not know raises ValueError.
# The module ops is imported here because it pulls in UnityPy, which is large.
# Only a row that is really built needs it.
def _build_data(row: Row) -> bytes:
    import ops
    kind, rd = row["k"], _W["rd"]
    if kind == "ship":
        return rd.blob(row["b"])
    if kind == "delta":
        return ops.apply_delta(row, _fetch, rd)
    if kind == "pack":
        return _build_pack(row)
    if kind == "raw":
        return ops.apply_raw(row, _fetch, rd)
    if kind == "compose":
        return ops.apply_compose(row, _fetch, rd)
    if kind == "address":
        return ops.apply_address(row, _fetch, rd, addressfix.server_url(_W["server"], row.get("suffix", "")))
    raise ValueError("unknown row kind %r" % kind)


# The worker: (name, data, None) for one non-copy output file, or (name, None, error text) when it could not be built.
def build_one(name: str, row: Row) -> Tuple[str, Optional[bytes], Optional[str]]:
    try:
        return name, _build_data(row), None
    except Exception as e:
        return name, None, "%s: %s" % (type(e).__name__, str(e)[:ERROR_LIMIT])


# The files the row needs from the player's inputs, as [(mode, [(md5, size, pool label)])].
# Mode "all" means every listed file is needed, and "any" means one of them is enough.
# A row with alternatives (`bases`) has an "any" group.
def needed(row: Row) -> List[Tuple[str, List[Tuple[str, int, str]]]]:
    if row["k"] == "copy":
        return [("all", [(row["md5"], row["size"], row["pool"])])]
    if row["k"] == "ship":
        return []
    out: List[Tuple[str, List[Tuple[str, int, str]]]] = []
    if "bases" in row:
        out.append(("any", [tuple(b) for b in row["bases"]]))  # type: ignore[misc]
    if row.get("donors"):
        out.append(("any", [tuple(b) for b in row["donors"]]))  # type: ignore[misc]
    if row["k"] == "compose":
        refs = {(s[1], s[2], s[5] if len(s) > 5 else "?") for n in row["nodes"] for s in n["segs"] if s[0] == "ref"}
        out += [("all", [(m, sz, pool)]) for m, sz, pool in refs]
    return out


# {pool label: {(md5, size): [row names]}} of everything missing from the file `index`; empty when every row can be produced.
def check_inputs(rows: Dict[str, Row], index: Dict[Any, Any]) -> Dict[str, Dict[Tuple[str, int], List[str]]]:
    missing: Dict[str, Dict[Tuple[str, int], List[str]]] = {}
    for name, row in rows.items():
        for mode, opts in needed(row):
            have = [o for o in opts if (o[0], o[1]) in index]
            if mode == "any" and have:
                continue
            for o in (opts if mode == "any" else [o for o in opts if o not in have]):
                if mode == "all" and (o[0], o[1]) in index:
                    continue
                missing.setdefault(o[2], {}).setdefault((o[0], o[1]), []).append(name)
    return missing


# Yields (name, data, error) for every non-copy row as it is produced.
# With jobs > 1 a process pool does the work; with jobs == 1 it is done in this process one row at a time.
# Android cannot start child processes reliably, and a small run needs no pool.
def _built(rebuilds: Dict[str, Row], jobs: int, payload_path: str, index: Dict[Any, Any], key: Optional[bytes], server: Optional[str]) -> Iterator[Tuple[str, Optional[bytes], Optional[str]]]:
    if jobs <= 1:
        _init(payload_path, index, key, server)
        for n, r in rebuilds.items():
            yield build_one(n, r)
        return
    with ProcessPoolExecutor(max_workers=jobs, initializer=_init, initargs=(payload_path, index, key, server)) as ex:
        futs = [ex.submit(build_one, n, r) for n, r in rebuilds.items()]
        for f in as_completed(futs):
            yield f.result()


# Where the asset bundles of `target` are written inside the output folder.
def asset_dir(target: str, out_dir: str) -> str:
    return os.path.join(out_dir, IOS_ASSET_DIR) if target == "ios" else out_dir


# One run of the installer: holds what the steps share and runs them in order.
class Install:
    # Opens the payload at `payload_path` and picks the rows to build: all of them, or those whose name starts with one of `only`.
    # The other arguments are the ones run() documents; `server` falls back to the payload's default server.
    def __init__(self, payload_path: str, inputs: Sequence[Tuple[str, str, Optional[str]]], out_dir: str, mode: str, luakey: Optional[str], jobs: int,
                 progress: Progress, only: Sequence[str], metadata: Optional[str], apk_inputs: Sequence[str], keystore: Optional[str], server: Optional[str],
                 cert: Optional[str], server_manifest: Optional[str], sign: Optional[Dict[str, Any]]) -> None:
        if mode not in ("full", "update"):
            raise ValueError("mode must be full or update")
        self.payload_path, self.inputs, self.out_dir, self.mode, self.luakey, self.jobs = payload_path, inputs, out_dir, mode, luakey, jobs    # The run's own arguments as given to run().
        self.progress, self.only, self.metadata, self.apk_inputs = progress, only, metadata, apk_inputs    # More arguments: the log writer, the row filter, the key source and the original APK and IPA files.
        self.keystore, self.cert, self.server_manifest, self.sign = keystore, cert, server_manifest, sign    # The signing and server arguments: the player's key, certificate, own-server manifest folder and zsign settings.
        self.rd = payload_mod.Reader(payload_path)    # The payload reader.
        self.idx = self.rd.index    # The payload's index: its rows, APK recipes, IPA recipe and default server.
        self.rows = {n: r for n, r in self.idx["rows"].items() if not only or any(n.startswith(p) for p in only)}    # The rows this run builds: all of them, or those whose name starts with one of the --only prefixes.
        self.server = server or self.idx.get("default_server")    # The server address written into the files: the player's, else the payload's default.
        self.t0 = time.time()    # When the run started, for the elapsed times in the log.
        self.index: Dict[Any, Any] = {}    # The player's files by (md5, size), filled by the scan.
        self.out_rows: Dict[str, Dict[str, Any]] = {}    # What was written, file name -> md5 and size; it is saved in installer_manifest.json.
        self.failures: List[Tuple[str, str]] = []    # (name, reason) of every file that failed; they are listed at the end.
        self.assets = asset_dir(self.idx["target"], out_dir)    # The folder the asset bundles are written to.
        self.apks: List[Dict[str, Any]] = []    # The payload's APK recipes that this run builds.
        self.apk_files: Dict[Any, str] = {}    # The player's original APK files found among the inputs, by (md5, size).
        self.ipa_base: Optional[str] = None    # The player's decrypted CN IPA, or None when no IPA is built.
        self.key: Optional[bytes] = None    # The RC4 key of the Lua packs, found when a pack must be rebuilt.

    # Stops the run with exit code 2 unless this installer is new enough for the payload.
    def check_engine(self) -> None:
        if self.idx.get("min_installer", 1) > ENGINE_VERSION:
            self.progress("THIS INSTALLER IS TOO OLD FOR THIS INSTALLER DATA (nothing was written): the data needs installer version %d, this is version %d. "
                          "Get the newer installer." % (self.idx["min_installer"], ENGINE_VERSION))
            raise Stop(EXIT_REFUSED)

    # Scans the player's inputs by content and stops with exit code 2, writing nothing, when a file the rows need is missing.
    # The scan only hashes files whose size some row asks for.
    def scan_inputs(self) -> None:
        wanted: Set[int] = set()
        for row in self.rows.values():
            for _, opts in needed(row):
                wanted.update(o[1] for o in opts)
        self.progress("payload %s: %d files, mode %s" % (self.idx["target"], len(self.rows), self.mode))
        note = updatecheck.check(self.rd, self.idx, self.server)
        if note:
            self.progress(note)
        self.index = pools.scan(self.inputs, wanted, self.progress)
        self.progress("input scan %.0fs, %d distinct files found" % (time.time() - self.t0, len(self.index)))
        missing = check_inputs(self.rows, self.index)
        if missing:
            self.progress("INPUTS DO NOT MATCH THIS PAYLOAD (nothing was written):")
            for pool, items in sorted(missing.items()):
                files = sum(len(v) for v in items.values())
                self.progress("  %-14s %d different input files not found (needed by %d output files), e.g. md5 %s" % (pool, len(items), files, next(iter(items))[0]))
            raise Stop(EXIT_REFUSED)

    # Finds the player's original APKs among the --apk inputs (unpacked into `tmp`).
    # Stops with exit code 2 when one the payload builds is missing.
    def find_apks(self, tmp: str) -> None:
        self.apks = self.idx.get("apks", []) if (self.apk_inputs or not self.only) else []
        if self.apks and self.apk_inputs:
            import apkbuild
            self.apk_files = apkbuild.find_inputs(list(self.apk_inputs), tmp)
            lost = apkbuild.missing(self.apks, self.apk_files)
            if lost:
                self.progress("ORIGINAL APK(S) NOT AMONG THE --apk INPUTS (nothing was written): " + "; ".join(lost))
                raise Stop(EXIT_REFUSED)
        elif self.apks and not self.only:
            self.progress("note: this payload also builds %d APK(s); give --apk <original apk / xapk> to build them" % len(self.apks))

    # Finds the player's decrypted CN IPA among the --apk inputs.
    # Stops with exit code 2 when it is not the one the payload was made from.
    def find_ipa(self) -> None:
        ipa = self.idx.get("ipa")
        if not ipa or self.only:
            return
        candidates = [p for p in self.apk_inputs if p.lower().endswith((".ipa", ".zip"))]
        if not candidates:
            self.progress("note: this payload also builds the iOS app (an unsigned IPA); give the decrypted CN IPA (--apk) to build it")
            return
        self.ipa_base = candidates[0]
        wrong = iparecipe.check_base(self.ipa_base, ipa)
        if wrong:
            self.progress("THE DECRYPTED CN IPA IS NOT THE ONE THIS PAYLOAD WAS MADE FROM (nothing was written): %d of %d entries differ or are missing, e.g. %s"
                          % (len(wrong), len(ipa["base"]), wrong[0]))
            raise Stop(EXIT_REFUSED)

    # Finds the RC4 key of the Lua packs, from the key file or from the game's own metadata.
    # Stops with exit code 2 when a pack must be rebuilt without one.
    def find_key(self, todo: Dict[str, Row]) -> None:
        packs = [r for r in todo.values() if r["k"] == "pack"]
        if self.luakey:
            with open(self.luakey, "rb") as fh:
                self.key = fh.read()
        if packs and self.key is None and self.metadata:
            import luakey as luakey_mod
            base = packs[0]["bases"][0]
            self.key = luakey_mod.find_key(luakey_mod.read_metadata(self.metadata), pools.read(self.index[(base[0], base[1])][1]))
            self.progress("Lua pack key %s from %s" % ("found" if self.key else "NOT FOUND", self.metadata))
        if packs and self.key is None:
            self.progress("a Lua pack must be rebuilt: give --metadata (the game's APK / IPA / XAPK or its global-metadata.dat) or --luakey")
            raise Stop(EXIT_REFUSED)

    # Copies the rows of kind "copy" out of the player's inputs, checking each file's md5 as it is written.
    def copy_files(self, copies: Dict[str, Row], total: int) -> int:
        done = 0
        for n, r in copies.items():
            got = pools.copy(self.index[(r["md5"], r["size"])][1], os.path.join(self.assets, n))
            if got != r["md5"]:
                self.failures.append((n, "copy hash %s != %s" % (got, r["md5"])))
            self.out_rows[n] = {"md5": r["md5"], "size": r["size"]}
            done += 1
            if done % COPY_TICK == 0:
                self.progress("%d / %d files" % (done, total))
        self.progress("copied %d files (%.0fs)" % (len(copies), time.time() - self.t0))
        return done

    # Writes one rebuilt file after checking it against its row.
    # A file whose bytes depend on the server address has no fixed md5 to compare with.
    def store_built(self, name: str, data: bytes, own_server: bool) -> bool:
        r = self.rows[name]
        md5 = hashlib.md5(data).hexdigest().upper()
        depends_on_url = r["k"] == "address" or r.get("lan")
        if not (depends_on_url and not own_server) and (md5 != r["md5"] or len(data) != r["size"]):
            self.failures.append((name, "rebuilt file md5 %s size %d, expected %s %d" % (md5, len(data), r["md5"], r["size"])))
            return False
        with open(os.path.join(self.assets, name), "wb") as fh:
            fh.write(data)
        self.out_rows[name] = {"md5": md5, "size": len(data)}
        return True

    # Rebuilds the other rows (in a process pool when jobs > 1) and stores them; `done` files were written so far, of `total`.
    def rebuild_files(self, rebuilds: Dict[str, Row], done: int, total: int) -> None:
        own_server = self.server == self.idx.get("default_server")
        for n, data, err in _built(rebuilds, self.jobs, self.payload_path, self.index, self.key, self.server):
            r = self.rows[n]
            if err or data is None:
                self.failures.append((n, err or "no data"))
                continue
            if not self.store_built(n, data, own_server):
                continue
            done += 1
            if done % DELTA_TICK == 0 or r["k"] != "delta":
                self.progress("%d / %d files (%s %s)" % (done, total, r["k"], n[:10]))

    # Builds and signs the APKs of the payload into OUT/apk; a failure is recorded, not raised.
    def build_apks(self) -> None:
        if not self.apk_files:
            return
        import apkbuild
        key_path = self.keystore or os.path.expanduser(DEFAULT_KEY_PATH)
        try:
            cert_pem = None
            if self.cert:
                with open(self.cert, "rb") as fh:
                    cert_pem = fh.read()
            apkbuild.build(self.rd, self.apks, self.apk_files, key_path, os.path.join(self.out_dir, "apk"), self.progress, self.server, self.idx.get("default_server"), cert_pem)
            self.progress("APK signing key: %s -- keep a copy: an update of the installed game must be signed with this same key" % os.path.abspath(key_path))
        except Exception as e:
            self.failures.append(("apk", "%s: %s" % (type(e).__name__, str(e)[:ERROR_LIMIT])))

    # The bytes of a payload row for the IPA.
    # The file this run wrote, else the player's own copy it would have been copied from (update mode skips those copies).
    def row_bytes(self, name: str) -> bytes:
        path = os.path.join(self.assets, name)
        if os.path.exists(path):
            with open(path, "rb") as fh:
                return fh.read()
        return pools.read(self.index[(self.rows[name]["md5"], self.rows[name]["size"])][1])

    # Builds the unsigned hybrid IPA into OUT/ipa, and signs it when the player gave signing files.
    # A failure is recorded, not raised.
    def build_ipa(self) -> None:
        if not self.ipa_base:
            return
        if self.failures:
            self.progress("the IPA was not built because files failed (see below)")
            return
        try:
            ipa_dir = os.path.join(self.out_dir, "ipa")
            ipa_out = os.path.join(ipa_dir, "BlackBeacon_hybrid_unsigned.ipa")
            os.makedirs(ipa_dir, exist_ok=True)
            iparecipe.build(self.rd, self.idx["ipa"], self.ipa_base, ipa_out, self.row_bytes, self.server or "", self.progress)
            if self.sign:
                s = self.sign
                ipasign.sign(ipa_out, os.path.join(ipa_dir, "BlackBeacon_hybrid_signed.ipa"), s["zsign"], s["key"], s["cert"], s["profile"], s.get("bundle_id"), self.progress)
        except Exception as e:
            self.failures.append(("ipa", "%s: %s" % (type(e).__name__, str(e)[:ERROR_LIMIT])))

    # Writes the manifest of this run and, for the iOS build, the server certificate the device must trust.
    # Signing the app does not do that.
    # The certificate and its instructions go next to the files; a failure there is only a warning.
    def write_records(self) -> None:
        if self.idx["target"] == "ios":
            try:
                ioscert.write(self.out_dir, self.idx, self.rd.blob, self.server, self.cert, self.progress)
            except Exception as e:
                self.progress("WARNING: the server certificate for the device was not written (%s: %s)" % (type(e).__name__, str(e)[:200]))
        with open(os.path.join(self.out_dir, MANIFEST_NAME), "w") as fh:
            json.dump({"target": self.idx["target"], "mode": self.mode, "files": self.out_rows}, fh, separators=(",", ":"))

    # Writes the manifest and descriptor of the player's OWN manifest-only server when asked.
    # A payload without a template manifest is a failure.
    def write_server_manifest(self) -> None:
        if not self.server_manifest:
            return
        if "server_manifest" not in self.idx:
            self.failures.append(("server manifest", "this payload carries no template manifest"))
            return
        rows_here = servermanifest.server_rows(self.idx, self.out_rows)
        desc = servermanifest.write(self.server_manifest, self.rd.blob(self.idx["server_manifest"]), rows_here)
        self.progress("server manifest for %s written to %s (%d address rows); descriptor %s" % (self.server, self.server_manifest, len(rows_here), desc))

    # Runs every step in order and returns the exit code: 0 all good, 1 some files failed, 2 nothing written.
    def execute(self, tmp: str) -> int:
        try:
            self.check_engine()
            self.scan_inputs()
            self.find_apks(tmp)
            self.find_ipa()
            install_pools = set(self.idx.get("install_pools", []))
            if any(r["k"] == "address" or r.get("lan") for r in self.rows.values()):
                self.progress("server address written into the game: %s" % self.server)
            todo = {n: r for n, r in self.rows.items() if self.mode == "full" or r["k"] != "copy" or r["pool"] not in install_pools}
            self.find_key(todo)
        except Stop as stop:
            return stop.code
        os.makedirs(self.assets, exist_ok=True)  # also makes the output folder, which holds the assets folder of the iOS build
        copies = {n: r for n, r in todo.items() if r["k"] == "copy"}
        done = self.copy_files(copies, len(todo))
        self.rebuild_files({n: r for n, r in todo.items() if r["k"] != "copy"}, done, len(todo))
        self.build_apks()
        self.build_ipa()
        self.write_records()
        self.write_server_manifest()
        self.progress("done: %d files written, %d failures, %.0fs" % (len(self.out_rows), len(self.failures), time.time() - self.t0))
        for n, e in self.failures[:FAILURES_SHOWN]:
            self.progress("  FAILED %s: %s" % (n, e))
        return EXIT_FAILED if self.failures else EXIT_OK


# Runs the installer and returns its exit code (0 all good, 1 some files failed, 2 nothing was written).
# `payload_path` is the payload and `inputs` the player's inputs as (label, path, zip prefix).
# `out_dir` is the output folder and `mode` is full or update.
# `luakey` is a key file (testing) and `metadata` the game file the key is found in.
# `jobs` is the number of worker processes and `progress` the log line writer.
# `only` limits the run to files whose names start with one of these (testing).
# `apk_inputs` are the player's original APK / XAPK / IPA files.
# `keystore` is the player's APK signing key, `server` the address of the player's server, `cert` its certificate file.
# `server_manifest` is a folder for the manifest of the player's own server, and `sign` the zsign settings that sign the IPA.
def run(payload_path: str, inputs: Sequence[Tuple[str, str, Optional[str]]], out_dir: str, mode: str = "full", luakey: Optional[str] = None, jobs: int = 1,
        progress: Progress = print, only: Sequence[str] = (), metadata: Optional[str] = None, apk_inputs: Sequence[str] = (), keystore: Optional[str] = None,
        server: Optional[str] = None, cert: Optional[str] = None, server_manifest: Optional[str] = None, sign: Optional[Dict[str, Any]] = None) -> int:
    job = Install(payload_path, inputs, out_dir, mode, luakey, jobs, progress, only, metadata, apk_inputs, keystore, server, cert, server_manifest, sign)
    with tempfile.TemporaryDirectory(prefix="bb_apk_", ignore_cleanup_errors=True) as tmp:
        try:
            return job.execute(tmp)
        finally:
            job.rd.close()
            if "rd" in _W:
                _W.pop("rd").close()


# Splits a command line input `label=path[@zip prefix]` into (label, path, prefix or None).
def parse_input(s: str) -> Tuple[str, str, Optional[str]]:
    label, _, rest = s.partition("=")
    path, _, prefix = rest.partition("@")
    return label, path, prefix or None


# The command line parser of the installer.
def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=DESCRIPTION)
    ap.add_argument("--payload", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--mode", default="full", choices=["full", "update"])
    ap.add_argument("--luakey", help="the RC4 key file (testing); normally --metadata finds the key in the player's own game files")
    ap.add_argument("--metadata", help="global-metadata.dat, or the APK / IPA / XAPK that holds it")
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--cert", help="the server's certificate (PEM) for the CN APK's trust anchor; default: the payload's own for the default server, else fetched from the server")
    ap.add_argument("--server", help="address of the player's server: a host / IP (https://HOST[:port of the target]) or a full https://host:port url; default = the payload's default server")
    ap.add_argument("--apk", action="append", default=[], help="the player's ORIGINAL apk or xapk (repeatable); the patched, signed APKs are written to OUT/apk")
    ap.add_argument("--keystore", help="the player's signing key (PEM, created on first use; default ~/.cerulean_eternity/signing.pem). KEEP IT: updates must be signed with the same key")
    ap.add_argument("--server-manifest", metavar="DIR", help="also write the manifest + descriptor of YOUR OWN manifest-only server (update_version_md5, update_version_md5.md5) into DIR: "
                    "the rows of the files that carry the server address list the files this run wrote. Copy both to the server's folder and restart its update service")
    ap.add_argument("--zsign", help="OPTIONAL: path of the zsign executable, to sign the iOS IPA (with --sign-key, --sign-cert, --profile); without it the IPA stays unsigned for Sideloadly / AltStore")
    ap.add_argument("--sign-key", help="zsign: your developer private key (PEM)")
    ap.add_argument("--sign-cert", help="zsign: your developer certificate (PEM)")
    ap.add_argument("--profile", help="zsign: your provisioning profile (.mobileprovision)")
    ap.add_argument("--bundle-id", help="zsign: the app id of that profile")
    ap.add_argument("--only", nargs="*", default=[], help="build only the files whose names start with one of these (testing)")
    ap.add_argument("--input", action="append", default=[], help="label=path[@zip prefix]")
    return ap


# The command line entry point: parses the arguments, runs the installer and exits with its code.
def main() -> None:
    ap = _parser()
    a = ap.parse_args()
    sign = None
    if a.zsign:
        if not (a.sign_key and a.sign_cert and a.profile):
            ap.error("--zsign needs --sign-key, --sign-cert and --profile")
        sign = {"zsign": a.zsign, "key": a.sign_key, "cert": a.sign_cert, "profile": a.profile, "bundle_id": a.bundle_id}
    sys.exit(run(a.payload, [parse_input(s) for s in a.input], a.out, a.mode, a.luakey, a.jobs, only=a.only, metadata=a.metadata, apk_inputs=a.apk,
                 keystore=a.keystore, cert=a.cert, server=a.server, server_manifest=a.server_manifest, sign=sign))


if __name__ == "__main__":
    main()
