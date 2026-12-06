# Applies the DLL patches to a copy of a DLL of the game, one program after the other, in the order the server's build uses.
#   python patches/dll/dll_chain.py <updater|assembly> <global|cn|ios> <original dll> <patched dll to write> [<CN Assembly-CSharp.dll>]
# The DLLs are TextAssets of your own game (read them out with UnityPy, key 5f6c4e3f...):
#   updater:  `3_GameUpdate.dll` of the bundle b0f3320f...ab.
#   assembly: `8_Assembly-CSharp.dll` of the bundle 7e7a3c98...ab. Its `scenelight` step copies the SceneLight type out of the CN game's own
#             Assembly-CSharp.dll, which is the fifth argument (Global and iOS only).
# The original DLL is the one of the client's own game:
#   global: the Global game (Android).   cn: the CN game (Android).   ios: the CN app's own IPA (the hybrid iOS build is the CN app).
# Needs the .NET 8 SDK (`dotnet`). The programs are built into patches/dll/.build the first time.
# Each step is one mode of one program, described at the top of its Program.cs.
from typing import Dict, List, Tuple
import os
import shutil
import subprocess
import sys

# This folder, and where the built programs go.
HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(HERE, ".build")
# The programs: the folder of each project and the name of the DLL it builds.
PROJECTS = {"verlabel": "verlabel", "importhook": "importhook", os.path.join("importhook", "gate"): "ImportGate",
            "logopatch": "logopatch", "enumfix": "enumfix", "moviegate": "moviegate", "hivelogin": "hivelogin", "scenelight": "scenelight"}
# The import folder each client reads its update files from. "@dyn=" means: the folder the player chose with the folder chooser (the
# file BlackBeaconImport.path), else this fixed one. CN has its own folder because CN and Global use the same hashed names for other files.
# On iOS ("@ios") the folder comes from the native picker, so no folder is named here.
FOLDERS = {"global": "@dyn=/storage/emulated/0/Download/BlackBeaconImport/", "cn": "@dyn=/storage/emulated/0/Download/BlackBeaconImportCN/", "ios": "@ios"}

# One step: the program, its mode, and the extra arguments after the input and output files ("{folder}" and "{gate}" are filled in).
# `scenelight patch` takes the CN DLL before the input and output files, so "{cn_dll}" is put there (see _command).
Step = Tuple[str, str, List[str]]
# The steps of each client, in order.
#   moviegate (CN): the download-screen movie also plays for the TSI SDK.   enumfix (iOS): no enum as a generic argument.
#   logo / movie (iOS): the Global boot logo and the download-screen movie.   verlabel: the download-screen label.   iosinit: the iOS initials.
#   import / addressgate / gate: the import folder, the required address bundle and the import-folder rules.
IMPORT_STEPS: List[Step] = [("importhook", "import", ["{folder}"]), ("importhook", "addressgate", ["{folder}"]), ("importhook", "gate", ["{gate}"])]
STEPS: Dict[str, Dict[str, List[Step]]] = {
    "updater": {
        "global": [("verlabel", "verlabel", [])] + IMPORT_STEPS,
        "cn": [("moviegate", "", []), ("verlabel", "verlabel", [])] + IMPORT_STEPS,
        "ios": [("enumfix", "", []), ("logopatch", "logo", []), ("logopatch", "movie", []), ("verlabel", "verlabel", []), ("verlabel", "iosinit", [])] + IMPORT_STEPS,
    },
    # hivelogin (Global): the null PlayerInfo guard in HiveSDKManager.Login.   scenelight (Global, iOS): the SceneLight type of the CN build, which the
    # chapter 8 torch lighting needs. CN already has it, and has no other change.
    "assembly": {
        "global": [("hivelogin", "", []), ("scenelight", "patch", ["{cn_dll}"])],
        "cn": [],
        "ios": [("scenelight", "patch", ["{cn_dll}"])],
    },
}


# Runs a command and stops with its output when it fails. MSYS_NO_PATHCONV keeps Git Bash from rewriting the folder argument that starts with /storage.
def _run(command: List[str]) -> None:
    done = subprocess.run(command, capture_output=True, text=True, env=dict(os.environ, MSYS_NO_PATHCONV="1"))
    if done.returncode != 0:
        sys.exit(f"{' '.join(command)} failed:\n{done.stdout}{done.stderr}")


# Builds each program once; returns the path of the DLL of a built program by its DLL name.
def _build() -> Dict[str, str]:
    out = {}
    for folder, name in PROJECTS.items():
        target = os.path.join(BUILD, name)
        if not os.path.isfile(os.path.join(target, name + ".dll")):
            _run(["dotnet", "build", os.path.join(HERE, folder), "-c", "Release", "-o", target])
        out[name] = os.path.join(target, name + ".dll")
    return out


# The command of one step: the program, its mode, then the input and output files and the extra arguments.
# `scenelight patch` is the one program that wants its extra argument (the CN DLL) first.
def _command(programs: Dict[str, str], step: Step, fill: Dict[str, str], current: str, target: str) -> List[str]:
    program, mode, extra = step
    extras = [fill.get(item, item) for item in extra]
    files = extras + [current, target] if program == "scenelight" else [current, target] + extras
    return ["dotnet", programs[program]] + ([mode] if mode else []) + files


# Applies the steps of the client to `source` and writes `destination`.
def main() -> None:
    if len(sys.argv) not in (5, 6) or sys.argv[1] not in STEPS or sys.argv[2] not in FOLDERS:
        sys.exit(__doc__)
    kind, client, source, destination = sys.argv[1:5]
    steps = STEPS[kind][client]
    if any("{cn_dll}" in step[2] for step in steps) and len(sys.argv) != 6:
        sys.exit("the scenelight step needs the CN game's Assembly-CSharp.dll as the fifth argument")
    programs = _build()
    fill = {"{folder}": FOLDERS[client], "{gate}": programs["ImportGate"], "{cn_dll}": sys.argv[5] if len(sys.argv) == 6 else ""}
    current = source
    for number, step in enumerate(steps):
        target = f"{destination}.work{number}"
        _run(_command(programs, step, fill, current, target))
        if current != source:
            os.remove(current)
        current = target
    if current == source:
        shutil.copyfile(source, destination)
    else:
        shutil.move(current, destination)
    print(f"wrote {destination}")


if __name__ == "__main__":
    main()
