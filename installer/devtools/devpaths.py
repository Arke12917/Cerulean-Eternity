# Where the payload builders find the original game files and the files our servers serve.
# These tools are only for whoever makes the installer data files (the `.bbp`).
# A player never runs them: the installer reads the player's own files through its folder pickers.
# Every path is under one development root, `D:/Beacon` on the machine this was built on.
# Set the environment variable BEACON_DEV_ROOT to use another root.
from typing import Dict, Tuple
import os

# The folder that holds every original and served game file.
# The default is where this project keeps them; BEACON_DEV_ROOT replaces it.
DEV_ROOT = os.environ.get("BEACON_DEV_ROOT", "D:/Beacon")
# The Global client's downloaded update files, the base of every Global patch.
GLOBAL_FILES = DEV_ROOT + "/GLOBAL Orignal Files/files/update"
# The three Global originals that were patched in place in GLOBAL_FILES: their untouched copies end in `.PRISTINE`.
# A player has the untouched bytes, so the builders read these instead.
GLOBAL_PRISTINE = DEV_ROOT + "/GLOBAL Orignal Files/pristine_from_zip/update"
# The Global asset pack of the XAPK, whose inline bundles sit under INLINE.
GLOBAL_PACK = DEV_ROOT + "/GLOBAL Orignal Files/UnityDataAssetPack.apk"
# The CN client's downloaded update files.
CN_FILES = DEV_ROOT + "/CN Original FIles/FROM_DEVICE/files"
# The CN base APK, whose inline bundles sit under INLINE.
CN_APK = DEV_ROOT + "/CN Original FIles/FROM_DEVICE/cn_base_1.2.221.apk"
# The decrypted CN-AP 1.2.230 IPA (the pristine zip), the base of the hybrid iOS app.
IOS_IPA = DEV_ROOT + "/BeaconIPA/com.tiancity.blackbeacon.ap_1.2.230.zip"
# The folder inside that IPA that holds the bundles.
IOS_IPA_PREFIX = "Payload/ProductName.app/Data/Raw/assetbundles/"
# The Global iOS device's downloaded update files.
IOS_DEVICE = DEV_ROOT + "/BeaconIPA/Black Beacon/Container/Documents/Library/update"
# What the hybrid iOS resource server serves (manifest and files).
IOS_SERVED = DEV_ROOT + "/ios_hybrid_res_root"
# What the CN resource server serves (manifest and files).
CN_SERVED = DEV_ROOT + "/cn_res_root"
# The files our Global server serves on top of GLOBAL_FILES.
OVERLAY = DEV_ROOT + "/cn_backport_overlay"
# Where the builders keep their intermediate files (recipes, measurements, the default servers' manifests).
WORK = DEV_ROOT + "/importhook_work/"
# The folder inside an APK that holds the inline bundles.
INLINE = "assets/assetbundles/"
# The file endings the game downloads as media files; only these are rows of an installer.
MEDIA = (".ab", ".usm", ".acb", ".awb", ".acf", ".mp4")
# The key of the encrypted bundles (UnityCN), as hex.
UNITY_KEY_HEX = "5f6c4e3f3a3f233f3f3f3f663f1a3f3f"
# The folder each target's served files are read from, first match wins.
SERVED: Dict[str, Tuple[str, ...]] = {
    "global": (OVERLAY, GLOBAL_FILES),
    "cn": (CN_SERVED,),
    "ios": (IOS_SERVED,),
}


# `path` as this machine can open it: a `D:/...` path becomes `/mnt/d/...` outside Windows.
# The builders run under WSL because UnityPy lives there, while the root is written Windows style.
def local(path: str) -> str:
    if os.name != "nt" and path[1:3] == ":/":
        return "/mnt/" + path[0].lower() + path[2:]
    return path
