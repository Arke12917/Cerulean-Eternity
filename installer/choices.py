# What the installer asks the player for and what it needs from the answers, without any window code.
# Per target (Global Android, CN Android, hybrid iOS) it names the input rows the player fills in.
# It turns the answers into the engine's inputs and checks the disk space.
# The desktop window (gui.py) and the Android app (android_main.py) both use it, so the two always ask the same questions.
from typing import Any, Dict, List, Optional, Sequence, Tuple
import os
import shutil
import sys
import zipfile

# The target names the payloads use, with the text the window shows.
TARGET_NAMES = {"global": "Global Android", "cn": "CN Android", "ios": "Hybrid iOS (Global content on the CN iOS app)", "pc": "PC (Windows, Monolith launcher)"}
# The prefix inside an APK where the game's bundles sit (the engine only looks at files under it), and inside an IPA.
APK_PREFIX = "assets/assetbundles/"
# The prefix inside an IPA where the game's files sit, which the engine uses to look only at those.
IPA_PREFIX = "Payload/"
# What the player can choose to install, in the order shown.
# The Android app offers only the first two, because the iPad build is made on a computer.
TARGET_CHOICES = ("global", "cn", "ios")
# The PC option's name in the window and in `values["target"]`. It patches the Global game and then installs it as the Monolith PC launcher (pcbuild.py).
PC_TARGET = "pc"
# The installer data (payload) target each choice reads. The PC option patches the Global game, so it uses payload_global.bbp and the Global inputs.
PAYLOAD_TARGET = {"global": "global", "cn": "cn", "ios": "ios", PC_TARGET: "global"}
# The input rows the player may leave empty. The CRIWARE DLLs are optional because the game also runs without sound and video.
OPTIONAL_SLOTS = ("criware_dir",)
# Bytes read at a time when an XAPK's inner APK is unpacked.
COPY_CHUNK = 1 << 20
# A free-space check wants this much more than the output needs, so the drive is not filled to its last byte.
SPACE_MARGIN = 1.02

# One input row: (key, kind, title, help). `kind` is "dir" for a folder of game files and "file" for an APK / XAPK / IPA.
Slot = Tuple[str, str, str, str]

# The inputs the player supplies, per target.
SLOTS: Dict[str, List[Slot]] = {
    "global": [
        ("global_files", "dir", "Global game files", "The folder with the Global game's downloaded files (on a phone: Android/data/com.glohow.global.blackbeacon/files/update)."),
        ("global_xapk", "file", "Global XAPK", "The Global game's XAPK (or its base APK). The patched, signed APKs are built from it."),
        ("cn_files", "dir", "CN game files (for the backport)", "The folder with the CN game's downloaded files (the CN client's files/update): some characters and scenes come from the CN version."),
        ("cn_apk", "file", "CN APK (for the backport)", "The CN game's APK, version 1.2.221. Part of that CN content is stored inside the APK itself, not in the downloaded files, so it is needed too."),
    ],
    "cn": [
        ("cn_apk", "file", "CN APK", "The CN game's APK, version 1.2.221. The patched, signed APK is built from it."),
        ("cn_files", "dir", "CN game files", "The folder with the CN game's downloaded files (the CN client's files/update)."),
    ],
    "ios": [
        ("ios_ipa", "file", "Decrypted CN IPA", "The CN-AP 1.2.230 IPA, decrypted (an App Store IPA is encrypted and cannot be used)."),
        ("ios_device", "dir", "Global iOS game files", "The folder with the Global iOS game's downloaded files (about 7 GB)."),
        ("cn_files", "dir", "CN game files (for the backport)", "The folder with the CN game's downloaded files (the CN Android client's files/update)."),
        ("cn_apk", "file", "CN APK (for the backport)", "The CN game's APK, version 1.2.221. Part of the CN content is stored inside the APK itself, so it is needed too."),
    ],
}
# The PC option asks for the Global rows, plus the folder of CRIWARE DLLs that the Monolith install copies in (the game's sound and video).
# That row is not a game file: engine_inputs skips it, because the engine reads the rows of the payload target only.
SLOTS[PC_TARGET] = SLOTS["global"] + [
    ("criware_dir", "dir", "CRIWARE DLL folder (optional)", "The folder with cri_ware_unity.dll and cri_mana_vpx.dll (version 2.43.x). Without them the PC game has no sound and no video."),
]
# The row whose file also builds the patched APK or the unsigned iOS IPA (the player's original), per target.
APK_SLOT = {"global": "global_xapk", "cn": "cn_apk", "ios": "ios_ipa"}
# The row the Lua key is read from (the game's own metadata), per target.
# The same file as the one above, because the key sits in the game's own code.
KEY_SLOT = {"global": "global_xapk", "cn": "cn_apk", "ios": "ios_ipa"}


# The path of payload_<target>.bbp in the first of `dirs` that has it, else None.
# The installer data is looked for next to the installer and in Downloads so the player rarely has to pick it.
def find_payload(target: str, dirs: Sequence[str]) -> Optional[str]:
    for d in dirs:
        path = os.path.join(d, "payload_%s.bbp" % PAYLOAD_TARGET[target])
        if os.path.isfile(path):
            return path
    return None


# Where the desktop window looks for a payload: next to the program, the current folder, Downloads and Desktop.
def payload_dirs() -> List[str]:
    here = os.path.dirname(os.path.abspath(sys.argv[0] or __file__))
    home = os.path.expanduser("~")
    return [here, os.getcwd(), os.path.join(home, "Downloads"), os.path.join(home, "Desktop")]


# The input rows the window shows for a target.
def target_slots(target: str) -> List[Slot]:
    return SLOTS[target]


# The APK files to scan for bundles in an XAPK / APK input.
# An APK is itself, and an XAPK gives its nested APKs unpacked into `work_dir`.
# The install-time asset pack inside an XAPK holds the bundles.
def _asset_apks(path: str, work_dir: str) -> List[str]:
    if not path.lower().endswith(".xapk"):
        return [path]
    found = []
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if info.filename.lower().endswith(".apk") and "/" not in info.filename.strip("/"):
                out = os.path.join(work_dir, os.path.basename(info.filename))
                with z.open(info) as src, open(out, "wb") as dst:
                    shutil.copyfileobj(src, dst, COPY_CHUNK)
                found.append(out)
    return found


# The arguments install.run() needs from the window's `values` ({row key: path}).
# They are (inputs [(label, path, prefix)], apk_inputs [path], metadata path or None).
# An XAPK is a zip of APKs: its asset pack is unpacked into `work_dir` so its bundles can be scanned.
def engine_inputs(target: str, values: Dict[str, str], work_dir: str) -> Tuple[List[Tuple[str, str, Optional[str]]], List[str], Optional[str]]:
    inputs: List[Tuple[str, str, Optional[str]]] = []
    apks: List[str] = []
    target = PAYLOAD_TARGET[target]
    for key, kind, _title, _help in SLOTS[target]:
        path = (values.get(key) or "").strip().strip('"')
        if not path:
            continue
        if kind == "dir":
            inputs.append((key, path, None))
        elif key == "ios_ipa":
            inputs.append((key, path, IPA_PREFIX))
        elif key == "global_xapk":
            for apk in _asset_apks(path, work_dir):
                inputs.append(("global_pack", apk, APK_PREFIX))
        else:
            inputs.append((key, path, APK_PREFIX))
        if key == APK_SLOT[target]:
            apks.append(path)
    metadata = (values.get(KEY_SLOT[target]) or "").strip().strip('"') or None
    return inputs, apks, metadata


# The titles of the input rows the player left empty, because every row is needed.
def missing_slots(target: str, values: Dict[str, str]) -> List[str]:
    return [title for key, _kind, title, _help in SLOTS[target] if key not in OPTIONAL_SLOTS and not (values.get(key) or "").strip()]


# An upper bound of the unsigned IPA's size.
# Every entry uncompressed, because the original's entries are copied compressed and the real file is smaller.
def ipa_bytes(ipa: Dict[str, Any]) -> int:
    base = {name: size for name, _crc, size in ipa["base"]}
    sizes = {"same": lambda op: base[op[1]], "row": lambda op: op[4], "delta": lambda op: op[5], "new": lambda op: op[4]}
    return sum(sizes[op[0]](op) for op in ipa["entries"])


# The bytes the output will take: every file in a full install, only the rebuilt and new ones in an update.
# Copies out of the install pools are already on the player's device, so an update does not write them.
def needed_bytes(index: Dict[str, Any], mode: str) -> int:
    pools = set(index.get("install_pools", []))
    total = 0
    for row in index["rows"].values():
        if mode == "update" and row["k"] == "copy" and row.get("pool") in pools:
            continue
        total += row["size"]
    if index.get("ipa"):
        total += ipa_bytes(index["ipa"])
    return total


# (enough, needed, free) for the output folder `out_dir`.
# The closest existing parent folder is measured, because the output may not exist yet.
# `extra` is what the run needs besides the engine's files (the PC option's kit and game folder).
def free_space_ok(index: Dict[str, Any], mode: str, out_dir: str, extra: int = 0) -> Tuple[bool, int, int]:
    need = needed_bytes(index, mode) + extra
    probe = os.path.abspath(out_dir)
    while not os.path.exists(probe) and os.path.dirname(probe) != probe:
        probe = os.path.dirname(probe)
    free = shutil.disk_usage(probe).free
    return free > need * SPACE_MARGIN, need, free


# Runs the engine and returns its exit code (0 = all files written and verified).
# `only` limits it to files whose names start with one of the prefixes (tests).
# The other arguments are install.run's, with empty text meaning "not given".
def run_install(payload: str, inputs: List[Tuple[str, str, Optional[str]]], out_dir: str, mode: str, jobs: int, server: Optional[str], manifest_dir: Optional[str],
                apks: List[str], metadata: Optional[str], keystore: Optional[str], cert: Optional[str], progress: Any, only: Sequence[str] = ()) -> int:
    import install
    return install.run(payload, inputs, out_dir, mode, None, jobs, progress=progress, metadata=metadata, apk_inputs=apks, keystore=keystore,
                       server=server or None, cert=cert or None, server_manifest=manifest_dir or None, only=only)
