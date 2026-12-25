# The PC option of the desktop installer: one run that patches the Global game and installs it as the Monolith PC launcher.
# The Monolith launcher normally asks for the already patched APK and game files and repeats the patching on its own screen.
# Here the player answers the installer's questions once, and this module does both steps.
# 1. It reads the Monolith release's manifest and downloads and extracts the PC kit it names (launcher, Python, patchers, host runtime).
# 2. The engine patches the Global game into a temporary folder, exactly as for the Global Android option.
# 3. The kit's own install script turns that folder into the PC game folder.
# 4. It writes the launcher's settings, so the launcher opens as an installed game and later offers the release's updates as updates.
# The kit and the updates come from the same release, so what is installed here and what the launcher updates always agree.
# This module is for the desktop installer on Windows only: the kit is a Windows program set, and the Android app does not copy it.
from typing import Any, Callable, Dict, List, Optional
import hashlib
import json
import os
import shutil
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile

import UnityPy

# The repository folder, which holds the `patching` package. The installer is started from its own folder, which does not have it on the import path.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from packfile import UNITYCN_KEY  # noqa: E402
from patching import bundleedit, edits  # noqa: E402

# A function that writes one line to the progress log (the same type the engine uses).
Progress = Callable[[str], None]

# The GitHub repository whose latest release holds the Monolith launcher, its updates and the PC kit.
# It is the launcher's own repository: the launcher inside the kit checks this same release for updates.
MONOLITH_REPO = "KoDPlayz/Monolith-WinHost"
# Where the release's manifest is served: GitHub redirects "latest" to the newest release that is not a pre-release.
MANIFEST_URL = "https://github.com/%s/releases/latest/download/manifest.json" % MONOLITH_REPO
# The manifest entry that describes the PC kit (url, sha256, size), next to "game" and "launcher".
KIT_ENTRY = "kit"
# Seconds a request may wait for the server. The manifest is tiny and the kit is read in chunks, so this only trips on a dead connection.
REQUEST_TIMEOUT = 30
# Seconds curl may take in all for the kit: about 300 MB, so ten minutes covers a slow line without hanging forever.
CURL_MAX_SECONDS = 600
# The name sent as the User-Agent, because the GitHub API and downloads can refuse a request that has none.
USER_AGENT = "CeruleanEternityInstaller"
# Bytes read at a time while the kit is downloaded.
CHUNK = 1 << 20
# The kit is reported as downloaded in steps of this many percent, so a 300 MB download gives ten lines and not thousands.
PROGRESS_STEP_PERCENT = 10
# The folder under the output folder that receives the patched Global game before the PC install step reads it.
# It starts with an underscore so it is plainly temporary and is removed when the install succeeded.
PATCHED_DIR = "_ce_patched"
# The folder under the output folder that holds the downloaded kit zip until it is extracted.
DOWNLOAD_DIR = "_ce_download"
# The game folder the launcher reads, relative to the output folder: the launcher's own default (OutPath in its settings).
GAME_DIR = "Game"
# The launcher program inside the kit, which is also the program the player starts afterwards.
LAUNCHER_EXE = "BlackBeaconLauncher.exe"
# The embedded Python inside the kit that runs the install script. The kit brings its own because the installer's program is not a Python.
PYTHON_EXE = os.path.join("python_embed", "python.exe")
# The kit's install script, the same one the Monolith launcher runs.
INSTALL_SCRIPT = os.path.join("scripts", "install.py")
# The files that must exist after the kit is extracted; if one is missing the kit is not a usable one.
KIT_REQUIRED = (LAUNCHER_EXE, PYTHON_EXE, INSTALL_SCRIPT)
# The patched APK the engine writes for Global, relative to the patched folder: the install script reads the game's code from it.
PATCHED_APK = os.path.join("apk", "BlackBeacon_Global.apk")
# The program the install step must have produced; its presence is what the launcher calls "installed".
GAME_EXE = "BBWinHost.exe"
# The launcher's settings file and the version record it reads, both in the output folder. The names are the launcher's own.
CONFIG_NAME = "launcher_config.json"
VERSION_NAME = "version.json"
# The engine's exit codes, which this module returns too: 0 all good, 1 something failed, 2 nothing was written.
EXIT_OK, EXIT_FAILED, EXIT_NOTHING = 0, 1, 2
# Bytes the PC game folder takes on top of the patched game files: measured on a real install (8.2 GB), rounded up for the media files.
GAME_BYTES = 10 * 1024 ** 3
# Bytes for the downloaded kit and its extracted programs (about 0.3 GB zip and 0.5 GB extracted), rounded up.
KIT_BYTES = 1024 ** 3

# Black Florence's veil fix, applied to the PC game only. Its edit file is patches/assetbundle/005_florence_veil_cutout.abpatch, which says what it does and why.
# The phone installers do not carry it yet: a changed row in the payload needs the server's manifest row to change with it, and that makes every existing install update.
# When the d8394b17 rows of the payloads carry this edit (with the next patch set that has to be mandatory), this step and these four constants go.
VEIL_PATCH = "005_florence_veil_cutout.abpatch"
# The bundle the edit file changes: Black Florence's body, with her materials.
VEIL_BUNDLE = "d8394b175c74374562b8b151e95b252f.ab"
# The md5 of that bundle as the Global patching step writes it (the CN build's own file, copied). Any other file is refused, so the edit never lands on a different build.
VEIL_BASE_MD5 = "e43ba80424f2a83c34fc3d0281d98028"
# The md5 of that bundle when the payload already carries the veil fix (the d8394b17 row of the patch set from 2026-12-25 on): nothing is left to apply then.
VEIL_FIXED_MD5 = "afdc8e78d4529083da3db2c35ea7de38"
# The client the edit file is read for: the PC game is built from the Global game.
VEIL_TARGET = "global"


# The in-game updater's program and the modules it imports (all next to each other in the installer folder). The launcher runs it with the kit's Python to keep the game's files current.
UPDATER_FILES = ("updrun.py", "updapply.py", "updrelease.py", "updstep.py", "updsign.py", "chunkdelta.py")
# The folder inside the installer program (or beside this file) that holds those files, and the folder of the kit they are copied to (the launcher looks there).
UPDATER_SOURCE_DIR = "ce_update"
UPDATER_KIT_DIR = os.path.join("scripts", "ce_update")

# Raised when a step cannot go on; the text says what to do and goes to the progress log.
class PcBuildError(Exception):
    pass


# The bytes the whole PC run needs on the output drive: the patched Global files (`engine_bytes`), the PC game folder and the kit.
# The patched files stay on the drive until the PC game folder is finished, so both exist at the same time.
def needed_bytes(engine_bytes: int) -> int:
    return engine_bytes + GAME_BYTES + KIT_BYTES


# The bytes of `url` fetched with curl.exe, which ships with Windows 10 and 11 and checks certificates through Windows.
# When `dest` is given the body is written there and b"" is returned.
# Why curl.exe at all: Python's own certificate check failed on some machines where Windows trusted GitHub.
def _curl(url: str, dest: Optional[str]) -> bytes:
    cmd = ["curl.exe", "-fsSL", "--max-time", str(CURL_MAX_SECONDS), "-A", USER_AGENT] + (["-o", dest] if dest else []) + [url]
    try:
        done = subprocess.run(cmd, capture_output=True)
    except FileNotFoundError:
        raise PcBuildError("Could not download %s and curl.exe is not available to retry it." % url) from None
    if done.returncode != 0:
        raise PcBuildError("Could not download %s: %s" % (url, done.stderr.decode("utf-8", "replace").strip()))
    return done.stdout


# True when `error` is a failure of the connection or its certificate, so that trying curl.exe could help; an HTTP answer such as 404 is not.
def _is_connection_failure(error: Exception) -> bool:
    return isinstance(error, (ssl.SSLError, urllib.error.URLError)) and not isinstance(error, urllib.error.HTTPError)


# The body of `url`, from Python first and from curl.exe when the connection or its certificate fails.
def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as reply:
            return reply.read()
    except urllib.error.HTTPError as e:
        raise PcBuildError("Could not download %s: HTTP %d %s" % (url, e.code, e.reason)) from None
    except (ssl.SSLError, urllib.error.URLError):
        return _curl(url, None)


# The release manifest as a dictionary, checked for what this module needs: the game version, the launcher version and the kit entry.
# A release without a kit entry was published before the PC option existed, so the text says so.
def read_manifest(url: str) -> Dict[str, Any]:
    try:
        manifest = json.loads(fetch(url).decode("utf-8-sig"))
    except ValueError:
        raise PcBuildError("The release manifest at %s is not valid JSON." % url) from None
    if not isinstance(manifest.get("game"), dict) or not manifest["game"].get("version"):
        raise PcBuildError("The release manifest has no game version.")
    kit = manifest.get(KIT_ENTRY)
    if not isinstance(kit, dict) or not all(kit.get(k) for k in ("url", "sha256", "size")):
        raise PcBuildError("The latest release has no PC kit yet, so the PC option cannot be used with it. Use the Monolith Setup from that release instead.")
    return manifest


# The SHA-256 of the file at `path`, as lowercase hex, read in chunks so a large file is not held in memory.
def sha256_of(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


# The MD5 of the file at `path`, as lowercase hex: the game's own file list names its bundles by this sum.
def md5_of(path: str) -> str:
    digest = hashlib.md5()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


# Streams `url` into the file `dest`, writing a progress line at every PROGRESS_STEP_PERCENT of `size`.
# `size` is the size the manifest gives; the SHA-256 check afterwards is what proves the file.
def _stream(url: str, dest: str, size: int, progress: Progress) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    done, next_mark = 0, PROGRESS_STEP_PERCENT
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as reply, open(dest, "wb") as out:
        for block in iter(lambda: reply.read(CHUNK), b""):
            out.write(block)
            done += len(block)
            while size and done * 100 // size >= next_mark:
                progress("PC kit: %d%%" % next_mark)
                next_mark += PROGRESS_STEP_PERCENT


# Downloads the kit that `entry` (the manifest's kit entry) describes into `dest` and checks its size and SHA-256.
# A failed connection or certificate check retries with curl.exe; a wrong size or hash is an error, because the file would not be the release's.
def download_kit(entry: Dict[str, Any], dest: str, progress: Progress) -> None:
    progress("Downloading the PC kit (%.0f MB) from %s" % (int(entry["size"]) / 1024 ** 2, MONOLITH_REPO))
    try:
        _stream(entry["url"], dest, int(entry["size"]), progress)
    except urllib.error.HTTPError as e:
        raise PcBuildError("Could not download the PC kit: HTTP %d %s" % (e.code, e.reason)) from None
    except (ssl.SSLError, urllib.error.URLError) as e:
        progress("The download failed in Python (%s); retrying with curl.exe" % type(e).__name__)
        _curl(entry["url"], dest)
    if os.path.getsize(dest) != int(entry["size"]) or sha256_of(dest).lower() != str(entry["sha256"]).lower():
        raise PcBuildError("The downloaded PC kit does not match the release's size and checksum; download it again.")


# Extracts the kit zip into `root` and checks that the programs the next steps need are there.
# An entry that would land outside `root` is refused, so a damaged or hostile zip cannot write elsewhere.
def extract_kit(zip_path: str, root: str) -> None:
    base = os.path.abspath(root)
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            target = os.path.abspath(os.path.join(base, info.filename))
            if target != base and not target.startswith(base + os.sep):
                raise PcBuildError("The PC kit contains a path outside its folder (%s)." % info.filename)
        z.extractall(base)
    missing = [rel for rel in KIT_REQUIRED if not os.path.isfile(os.path.join(base, rel))]
    if missing:
        raise PcBuildError("The PC kit is missing %s." % ", ".join(missing))


# The command line of the kit's install script, as the Monolith launcher runs it.
# `apk` is the patched APK, `patched` the folder of patched game files, `game` the folder to create and `criware` the folder with the two CRIWARE DLLs.
# Without CRIWARE the script is told to go on without audio and video, because it would otherwise ask a question nobody can answer here.
def install_command(root: str, apk: str, patched: str, game: str, criware: str) -> List[str]:
    cmd = [os.path.join(root, PYTHON_EXE), os.path.join(root, INSTALL_SCRIPT), "--apk", apk, "--out", game, "--cdn", patched]
    return cmd + (["--criware", criware] if criware else ["--skip-criware"])


# Runs `cmd` with `root` as its folder, writing every output line to `progress`; returns its exit code.
# The error output is merged into the same stream, because the script prints its progress on both.
def run_logged(cmd: List[str], root: str, progress: Progress) -> int:
    proc = subprocess.Popen(cmd, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    assert proc.stdout is not None
    for line in proc.stdout:
        progress(line.rstrip())
    return proc.wait()


# Writes the launcher's settings and version record, so that it opens as an installed game and compares the release against this version.
# `game_version` and `launcher_version` come from the manifest the kit was taken from. The launcher fills in its own launcher version when it reads the record.
# APK and game-file paths are left empty on purpose: the temporary patched files are deleted, and a later "install" in the launcher asks for new ones.
# An existing settings file keeps its other fields, so running the PC option over an earlier install does not reset the player's choices.
def write_launcher_state(root: str, game: str, game_version: str, launcher_version: str, criware: str, stamp: str) -> None:
    config_path = os.path.join(root, CONFIG_NAME)
    config: Dict[str, Any] = {"AutoUpdateGame": True, "CloseOnLaunch": False, "LaunchDebug": False}
    if os.path.isfile(config_path):
        with open(config_path, encoding="utf-8-sig") as fh:
            config.update(json.load(fh))
    config.update({"ApkPath": "", "CdnPath": "", "CriwarePath": criware, "OutPath": os.path.abspath(game), "InstalledGameVersion": game_version})
    with open(config_path, "w", encoding="utf-8") as fh:
        json.dump(config, fh, indent=2)
    record = {"game_version": game_version, "launcher_version": launcher_version, "last_checked_utc": stamp}
    for folder in (game, root):
        with open(os.path.join(folder, VERSION_NAME), "w", encoding="utf-8") as fh:
            json.dump(record, fh, indent=2)


# Steps 1 to 3 of the PC run up to the engine: the kit is downloaded, checked and extracted into `root`. Returns the manifest.
def prepare_kit(root: str, manifest_url: str, progress: Progress) -> Dict[str, Any]:
    progress("Reading the release information from %s" % MONOLITH_REPO)
    manifest = read_manifest(manifest_url)
    download = os.path.join(root, DOWNLOAD_DIR)
    os.makedirs(download, exist_ok=True)
    zip_path = os.path.join(download, "kit.zip")
    try:
        download_kit(manifest[KIT_ENTRY], zip_path, progress)
        progress("Extracting the PC kit")
        extract_kit(zip_path, root)
    finally:
        shutil.rmtree(download, ignore_errors=True)
    return manifest


# Steps 4 and 5 of the PC run: the PC game folder is built from the patched files by the kit's install script.
# Returns EXIT_OK, or EXIT_FAILED with the reason in the log.
def install_game(root: str, patched: str, criware: str, progress: Progress) -> int:
    apk = os.path.join(patched, PATCHED_APK)
    if not os.path.isfile(apk):
        progress("ERROR: the patched APK was not written (%s), so the PC game cannot be built." % apk)
        return EXIT_FAILED
    game = os.path.join(root, GAME_DIR)
    progress("Building the PC game folder (the repack of the game's asset bundles takes several minutes)")
    if run_logged(install_command(root, apk, patched, game, criware), root, progress) != 0 or not os.path.isfile(os.path.join(game, GAME_EXE)):
        progress("ERROR: the PC install step failed; the patched files stay in %s so that the log can be read next to them." % patched)
        return EXIT_FAILED
    return EXIT_OK


# The folder that holds the updater files: the installer program's copy when frozen, else the installer folder itself.
def updater_folder() -> str:
    frozen = getattr(sys, "_MEIPASS", "")
    return os.path.join(frozen, UPDATER_SOURCE_DIR) if frozen else os.path.dirname(os.path.abspath(__file__))


# Copies the in-game updater's files into the kit under `root`, so the launcher finds them. Raises PcBuildError when one is missing from this installer.
def install_updater(root: str, progress: Progress) -> None:
    source, target = updater_folder(), os.path.join(root, UPDATER_KIT_DIR)
    os.makedirs(target, exist_ok=True)
    for name in UPDATER_FILES:
        if not os.path.isfile(os.path.join(source, name)):
            raise PcBuildError("this installer does not carry the updater file %s" % name)
        shutil.copy2(os.path.join(source, name), os.path.join(target, name))
    progress("The in-game updater is installed in the launcher's scripts folder")


# The folder that holds the edit files: the repository's, or the copy the installer program carries.
def patch_folder() -> str:
    return os.path.join(getattr(sys, "_MEIPASS", ROOT), "patches", "assetbundle")


# Applies the veil edit file to the patched game's body bundle, in place.
# The bundle is written again by UnityPy, as the install script's own repack does for every bundle.
# It is written over the file and not swapped in: Windows refuses a swap while a virus scanner holds the file, and a failed run is started again from the patching step.
# A bundle that already is the fixed build (the patch set carries the fix) is left as it is.
# Raises PcBuildError when the bundle is missing or is neither the original nor the fixed build, and the edit file's own error when it does not fit.
def apply_veil_fix(patched: str, progress: Progress) -> None:
    path = os.path.join(patched, VEIL_BUNDLE)
    if not os.path.isfile(path):
        raise PcBuildError("the patched game has no %s, which the veil fix needs" % VEIL_BUNDLE)
    have = md5_of(path)
    if have == VEIL_FIXED_MD5:
        progress("Black Florence's veil fix is already in the patched game")
        return
    if have != VEIL_BASE_MD5:
        raise PcBuildError("%s is not the build the veil fix is made for (md5 %s)" % (VEIL_BUNDLE, have))
    with open(os.path.join(patch_folder(), VEIL_PATCH), encoding="utf-8") as fh:
        patch = bundleedit.parse(fh.read())
    edit = next((b for b in patch.bundles if b.bundle == VEIL_BUNDLE and VEIL_TARGET in b.targets), None)
    if edit is None:
        raise PcBuildError("%s has no edit for %s on %s" % (VEIL_PATCH, VEIL_BUNDLE, VEIL_TARGET))
    UnityPy.set_assetbundle_decrypt_key(UNITYCN_KEY)
    env = UnityPy.load(path)
    bundleedit.apply_bundle(env, edit)
    data = env.file.save(packer="lz4")
    with open(path, "wb") as fh:
        fh.write(data)
    progress("Black Florence's veil is made an alpha-tested cut-out (%s)" % VEIL_PATCH)


# The whole PC run into the output folder `root`; returns EXIT_OK, EXIT_FAILED or EXIT_NOTHING.
# `run_engine(patched)` patches the Global game into the folder it is given and returns the engine's exit code.
# `criware` is the folder with cri_ware_unity.dll and cri_mana_vpx.dll, or "" for none, and `stamp` the time written into the version record.
# A problem with the release or the download is found before the engine starts, because the engine run takes by far the longest.
def build_pc(root: str, run_engine: Callable[[str], int], criware: str, progress: Progress, stamp: str, manifest_url: str = MANIFEST_URL) -> int:
    os.makedirs(root, exist_ok=True)
    try:
        manifest = prepare_kit(root, manifest_url, progress)
    except (PcBuildError, OSError, zipfile.BadZipFile) as e:
        progress("ERROR: %s" % e)
        return EXIT_NOTHING
    try:
        install_updater(root, progress)
    except (PcBuildError, OSError) as e:
        progress("ERROR: %s" % e)
        return EXIT_NOTHING
    patched = os.path.join(root, PATCHED_DIR)
    progress("Patching the Global game (the same step as the Global Android option)")
    if run_engine(patched) != EXIT_OK:
        progress("ERROR: patching the game did not finish cleanly, so the PC install step was not started.")
        return EXIT_FAILED
    try:
        apply_veil_fix(patched, progress)
    except (PcBuildError, edits.EditError, OSError) as e:
        progress("ERROR: %s" % e)
        return EXIT_FAILED
    if install_game(root, patched, criware, progress) != EXIT_OK:
        return EXIT_FAILED
    write_launcher_state(root, os.path.join(root, GAME_DIR), manifest["game"]["version"], str(manifest.get("launcher", {}).get("version", "")), criware, stamp)
    shutil.rmtree(patched, ignore_errors=True)
    progress("PC install finished. Start %s in %s; it will offer the release's updates as updates." % (LAUNCHER_EXE, os.path.abspath(root)))
    return EXIT_OK
