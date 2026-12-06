# What the Android app (MainActivity.java) calls: the installer engine of installer/, run on the phone by Chaquopy.
# The function describe(payload_path) returns JSON text for the window.
# It holds the payload's target, default server, APK count and the input rows to show.
# The function run(args_json, listener) returns the exit code of install.run (0 = every file written and checked).
# The listener's method line(text) receives each progress line.
# The engine is the desktop one (choices.engine_inputs and install.run), copied from installer/ at build time.
# On the phone the engine runs in one process, because Android cannot start the engine's worker processes reliably.
# So jobs = 1 runs every row in this process (install._built).
# UnityPy's four native modules (texture2ddecoder, etcpak, astc_encoder, fmod_toolkit) have no Android build.
# They are never used, since the installer reads and writes bundle nodes and does not decode textures or sound.
# So they are replaced by empty modules BEFORE UnityPy is imported.
from typing import Any, Dict, List
import json
import os
import shutil
import sys
import tempfile
import types

# The native modules of UnityPy that Android has no build of, which are stubbed out because the installer never calls them.
STUBBED_MODULES = ("texture2ddecoder", "etcpak", "astc_encoder", "fmod_toolkit")
# Exit code of a run that did not start because the input was not complete or the target cannot be built here.
EXIT_REFUSED = 2
# Exit code of a run that did not start because the output folder has too little free space.
EXIT_NO_SPACE = 3
# Exit code of a run that stopped on an error.
EXIT_ERROR = 1
# Bytes in a gigabyte as the disk-space message counts them.
GB = 1e9

for _name in STUBBED_MODULES:
    sys.modules.setdefault(_name, types.ModuleType(_name))

import choices  # noqa: E402
import payload as payload_mod  # noqa: E402


# The input rows of `target` as the window needs them: a list of {key, kind, title, help}.
def _slot_rows(target: str) -> List[Dict[str, str]]:
    return [{"key": k, "kind": kind, "title": title, "help": text} for k, kind, title, text in choices.target_slots(target)]


# JSON text describing the payload at `payload_path` for the window; raises when the file is not an installer payload.
def describe(payload_path: str) -> str:
    reader = payload_mod.Reader(payload_path)
    try:
        index = reader.index
    finally:
        reader.close()
    target = index["target"]
    return json.dumps({
        "target": target,
        "name": choices.TARGET_NAMES.get(target, target),
        "default_server": index.get("default_server"),
        "apks": len(index.get("apks", [])),
        "files": len(index["rows"]),
        "slots": _slot_rows(target),
    })


# JSON text with the name and the input rows of `target`.
# The window shows them as soon as the player picks what to install, before any payload is read.
def slots(target: str) -> str:
    return json.dumps({"name": choices.TARGET_NAMES.get(target, target), "slots": _slot_rows(target)})


# The path of payload_<target>.bbp in the first of the folders (a JSON list) that has it, else an empty string.
def find_payload(target: str, dirs_json: str) -> str:
    return choices.find_payload(target, json.loads(dirs_json)) or ""


# Why a run cannot start, as (exit code, message), or None when it can.
# `index` is the payload's index and `args` the run's arguments.
def _refusal(index: Dict[str, Any], args: Dict[str, Any]) -> Any:
    target = index["target"]
    if target == "ios":
        return EXIT_REFUSED, "The iOS build is made on a computer: it needs the desktop installer (the unsigned IPA is assembled there and signed with your own Apple ID)."
    lacking = choices.missing_slots(target, args["values"])
    if lacking:
        return EXIT_REFUSED, "Still needed: " + ", ".join(lacking)
    enough, need, free = choices.free_space_ok(index, args["mode"], args["out"])
    if not enough:
        return EXIT_NO_SPACE, "Not enough space in the output folder: needs about %.1f GB, %.1f GB free." % (need / GB, free / GB)
    return None


# Runs the installer for the arguments in `args_json` and returns the exit code.
# The arguments are payload, values {slot key: path}, out, mode, server, own_manifest, keystore, work.
# Optional ones are a luakey path and `only` row-name prefixes, both for tests.
# `listener.line(text)` receives each progress line.
def run(args_json: str, listener: Any) -> int:
    args = json.loads(args_json)
    say = listener.line
    reader = payload_mod.Reader(args["payload"])
    try:
        index = reader.index
    finally:
        reader.close()
    refusal = _refusal(index, args)
    if refusal:
        say(refusal[1])
        return refusal[0]
    work = tempfile.mkdtemp(prefix="bb_inputs_", dir=args.get("work"))
    try:
        inputs, apks, metadata = choices.engine_inputs(index["target"], args["values"], work)
        manifest_dir = os.path.join(args["out"], "server_manifest") if args.get("own_manifest") else None
        import install
        return install.run(args["payload"], inputs, args["out"], args["mode"], args.get("luakey"), 1, progress=say, metadata=metadata, apk_inputs=apks,
                           keystore=args.get("keystore"), server=args.get("server") or None, server_manifest=manifest_dir, only=tuple(args.get("only") or ()))
    except Exception as e:
        say("ERROR: %s: %s" % (type(e).__name__, e))
        return EXIT_ERROR
    finally:
        shutil.rmtree(work, ignore_errors=True)
