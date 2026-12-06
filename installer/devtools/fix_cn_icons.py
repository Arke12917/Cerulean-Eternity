# Makes every file the CN APK's resource table points to actually exist in the APK.
# Without it the CN app showed the Android robot instead of its icon.
# The CN APK's resources.arsc and AndroidManifest.xml were rebuilt with `aapt2 compile` and `aapt2 link`.
# They were then spliced into the original zip.
# The aapt2 tool writes every density-qualified resource path with a "-v4" suffix (res/mipmap-mdpi-v4/app_icon.png).
# The image files in the zip kept their original names (res/mipmap-mdpi/app_icon.png).
# So the table pointed at 32 files that do not exist.
# They are the launcher icon (app_icon, app_icon_round, ic_launcher_background and foreground at 6 densities).
# They also include the tw_widget_progressbar drawables.
# Android then shows its default icon.
# The Global APK is not affected, because its table was not rebuilt.
# The fix adds each missing file as a copy of its same-named sibling without "-v4".
# The originals stay and nothing else changes.
# It needs aapt2 (Android SDK build-tools) to read the table, and it checks that the table lists no missing file afterwards.
# Usage: python fix_cn_icons.py in.apk out.apk
from typing import List, Set, Tuple
import os
import re
import subprocess
import sys
import tempfile
import zipfile

# Where aapt2 is; AAPT2 in the environment replaces it.
AAPT2 = os.environ.get("AAPT2", r"C:\Program Files (x86)\Android\android-sdk\build-tools\35.0.0\aapt2.exe")
# The two entries aapt2 needs to list the resource files: a small zip of them is read instead of the 1.8 GB APK.
TABLE_ENTRIES = ("resources.arsc", "AndroidManifest.xml")
# What aapt2 prints before each file a resource points to.
FILE_REF = re.compile(r"\(file\) (res/[^ \r\n]+)")
# The suffix aapt2 adds to density-qualified folders, which the zip's folders lack.
V4 = re.compile(r"-v4/")


# The files the resource table of `apk` lists that the zip does not hold, and the set of every name in the zip.
def missing_refs(apk: str) -> Tuple[List[str], Set[str]]:
    with zipfile.ZipFile(apk) as archive:
        names = set(archive.namelist())
        mini = os.path.join(tempfile.mkdtemp(prefix="bb_arsc_"), "mini.apk")
        with zipfile.ZipFile(mini, "w", zipfile.ZIP_STORED) as small:
            for entry in TABLE_ENTRIES:
                small.writestr(entry, archive.read(entry))
    out = subprocess.run([AAPT2, "dump", "resources", mini], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    refs = sorted(set(FILE_REF.findall(out)))
    if not refs:
        raise SystemExit("aapt2 listed no file references: wrong aapt2 path or an unreadable table")
    return [r for r in refs if r not in names], names


# Writes `src` to `dst` plus a copy of every entry named in `wanted` (sibling name -> the name the table expects).
def add_copies(src: str, dst: str, wanted: dict) -> None:
    with zipfile.ZipFile(src) as archive, zipfile.ZipFile(dst + ".part", "w", zipfile.ZIP_STORED) as out:
        copies = []
        for info in archive.infolist():
            data = archive.read(info)
            out.writestr(info, data, compress_type=info.compress_type)
            if info.filename in wanted:
                copies.append((wanted[info.filename], info, data))
        for name, info, data in copies:
            clone = zipfile.ZipInfo(name, info.date_time)
            clone.external_attr, clone.compress_type = info.external_attr, info.compress_type
            out.writestr(clone, data, compress_type=info.compress_type)
    os.replace(dst + ".part", dst)


# Adds the missing resource files to `src` and writes the result to `dst`.
def main(src: str, dst: str) -> None:
    missing, names = missing_refs(src)
    pairs = [(r, V4.sub("/", r)) for r in missing]
    stuck = [r for r, sibling in pairs if sibling not in names]
    if stuck:
        raise SystemExit("no same-named file without -v4 for: %s" % stuck[:5])
    print("%s: %d referenced files missing -> adding %d copies" % (os.path.basename(src), len(missing), len(pairs)))
    add_copies(src, dst, {sibling: r for r, sibling in pairs})
    left, _ = missing_refs(dst)
    if left:
        raise SystemExit("still missing after the fix: %s" % left[:5])
    print("done: the resource table of %s now lists no missing file (%d added)" % (os.path.basename(dst), len(pairs)))


if __name__ == "__main__":
    main(*sys.argv[1:3])
