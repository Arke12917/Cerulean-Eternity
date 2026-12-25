# Builds the desktop installer window as ONE executable, so a player needs no Python.
# Usage: python build_exe.py [output folder].
# It needs the engine's libraries and PyInstaller in the Python that runs it (pip install -r requirements.txt pyinstaller).
# The executable is for the OS it is built on: .exe on Windows, a plain program on macOS and Linux.
# The file gui.py is the entry point.
# PyInstaller finds the engine modules from the imports because they sit next to it.
# UnityPy and tpk_ar ship data files, and tkinterdnd2 ships the native drag-and-drop library.
# The library pymobiledevice3 loads its services by name.
# So those four are collected whole. lief is only imported at run time, so it is named as a hidden import.
# The engine starts worker processes.
# So gui.py calls multiprocessing.freeze_support(), and a frozen worker does not open another window.
from typing import List
import os
import subprocess
import sys

from pcbuild import UPDATER_FILES

# Folder this file is in: gui.py and the assets folder are found relative to it.
HERE = os.path.dirname(os.path.abspath(__file__))
# Name of the executable, without the extension the OS adds.
NAME = "CeruleanEternityInstaller"
# Where the executable goes when no folder is given: this project's own build folder on the developer's machine.
DEFAULT_OUT = "D:/Beacon/installer_build"
# Packages PyInstaller must copy completely, because they load data files or modules by name at run time.
COLLECT_ALL = ("UnityPy", "tpk_ar", "tkinterdnd2", "pymobiledevice3")


# The patching package (found through the repository folder) and the asset bundle edit files are carried too: the PC option applies the veil edit file at run time.
# The PyInstaller command line that builds the window into `out`, with its scratch files in `out`/work.
def command(out: str) -> List[str]:
    work = os.path.join(out, "work")
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed", "--name", NAME,
           "--distpath", out, "--workpath", work, "--specpath", work, "--paths", HERE, "--paths", os.path.dirname(HERE)]
    for package in COLLECT_ALL:
        cmd += ["--collect-all", package]
    cmd += ["--hidden-import", "lief", "--icon", os.path.join(HERE, "assets", "ce_icon.ico"),
            "--add-data", os.path.join(HERE, "assets") + os.pathsep + "assets",
            "--add-data", os.path.join(os.path.dirname(HERE), "patches", "assetbundle") + os.pathsep + os.path.join("patches", "assetbundle")]
    # The in-game updater's files for the PC kit are bundled as plain files (pcbuild.UPDATER_FILES), because the launcher runs them with the kit's own Python.
    for name in UPDATER_FILES:
        cmd += ["--add-data", os.path.join(HERE, name) + os.pathsep + "ce_update"]
    cmd.append(os.path.join(HERE, "gui.py"))
    return cmd


# Runs PyInstaller for `out` and exits with its status.
def main(out: str) -> None:
    cmd = command(out)
    print(" ".join(cmd), flush=True)
    sys.exit(subprocess.call(cmd))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_OUT)
