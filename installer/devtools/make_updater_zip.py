# Makes the zip of the in-game updater's program files for the Monolith PC release.
# The PC launcher downloads this zip (the manifest's `ce_updater` entry) into an install that the installer made before the kit carried the program.
# The files are the ones `pcbuild.install_updater` copies into a new install, so both ways give the same program.
# The zip is written the same way every time (fixed time stamps, fixed order), so building it again gives the same SHA-256.
# Usage: python make_updater_zip.py <out.zip>
from typing import List
import os
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pcbuild

# The time stamp stored for every entry (the earliest one a zip can hold), so the zip does not change from one build to the next.
FIXED_TIME = (1980, 1, 1, 0, 0, 0)
# The installer folder the program files are read from.
SOURCE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# Writes the zip of the updater's files to `out` and returns the names it holds.
# Why sorted: the order of the entries is part of the zip's bytes.
def make(out: str) -> List[str]:
    names = sorted(pcbuild.UPDATER_FILES)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in names:
            info = zipfile.ZipInfo(name, FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            with open(os.path.join(SOURCE, name), "rb") as handle:
                archive.writestr(info, handle.read())
    return names


# Runs the command line: one argument, the zip to write.
def main(argv: List[str]) -> int:
    if len(argv) != 1:
        print("usage: make_updater_zip.py <out.zip>")
        return 2
    print("wrote %s with %s" % (argv[0], ", ".join(make(argv[0]))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
