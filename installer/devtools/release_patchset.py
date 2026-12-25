# The maintainer's tool for the server side of a new patch set. It runs on the maintainer's computer only; the game and the installer never contain it.
# A patch set changes a few files of the game (rows of the update manifest) and gets a new stamp.
# Three steps of the release were done by hand before this tool, and each is one command here:
#   manifests         the new AWS manifests: the live manifest of each target with only the changed rows swapped to the new payload's rows,
#                     plus the descriptor and patch_set.json that go with them.
#   publish-updates   the in-game updater's files to the `updates` release: the step files first, then the indexes and signatures,
#                     so an index never points at a step that is not there yet.
#   deploy-aws        backs the live files up, installs the new manifests, sets the new stamp and restarts the services, then reads the live descriptors back.
# A command that changes something outside this computer only shows its plan until `--go` is given.
# Usage: python release_patchset.py <command> --help
# The order of a whole release is in RELEASE_RUNBOOK.md next to this file.
from typing import Any, Callable, Dict, List, Optional, Tuple
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import payload as payload_mod
import servermanifest
import updatecheck

# The targets that have an update server (the PC game has no manifest on the server: its files come from the updater only).
TARGETS = ("global", "cn", "ios")
# The manifest file name on the server and in a payload.
MANIFEST = "update_version_md5"
# The descriptor of the manifest: the small file a game asks first, with the manifest's md5.
DESCRIPTOR = "update_version_md5.md5"
# The patch set record next to the manifest, read by the manifest builder and by people.
PATCH_SET = "patch_set.json"
# The shape of a patch set stamp, as the gate compares it with the game's res_version.
STAMP_PATTERN = re.compile(r"^HY-\d{4}\.\d{2}\.\d{2}-\d+$")
# Folder on the server that holds the manifest files of each target: /srv/beacon/<target>/.
SERVER_ROOT = "/srv/beacon"
# The server's settings file that holds res_version_stamps.
SERVER_SETTINGS = "/opt/cerulean-eternity/settings.json"
# The services restarted after a deploy: the game server and one resource server per target.
SERVICES = ("cerulean-eternity", "cerulean-eternity-resources-global", "cerulean-eternity-resources-cn", "cerulean-eternity-resources-ios")
# Suffixes of the updater's index and signature files; every other file in the folder is a step.
INDEX_SUFFIXES = (".txt", ".sig")

# One row change: the file name's (md5, size) in the new payload.
Rows = Dict[str, Tuple[str, int]]
# A function that runs one command line and returns its exit code (replaced in the tests).
Runner = Callable[[List[str]], int]


# The text of the file at `path`, read without changing its line endings.
def read_text(path: str) -> str:
    with open(path, "r", encoding="utf-8", newline="") as handle:
        return handle.read()


# Writes `text` to `path` as UTF-8 without changing its line endings.
def write_text(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)


# The new manifest bytes and descriptor bytes of the live manifest `live_text` with the rows in `rows` swapped to their new md5 and size.
# The live text must survive a read and write unchanged, so that nothing but the named rows can differ afterwards.
# A row that the live manifest does not list is refused: a new file is a different kind of release.
def swap_rows(live_text: str, rows: Rows) -> Tuple[bytes, bytes]:
    again = json.dumps(json.loads(live_text), separators=(",", ":"), ensure_ascii=False)
    if again != live_text:
        raise SystemExit("the live manifest does not survive a read and write unchanged, so it cannot be edited safely")
    try:
        return servermanifest.build(live_text.encode("utf-8"), rows)
    except KeyError as error:
        raise SystemExit(str(error)) from error


# Raises SystemExit unless `new_text` lists the same files as `live_text` and differs from it in exactly the rows named `names`.
def check_only_differs(live_text: str, new_text: str, names: List[str]) -> None:
    live, new = json.loads(live_text)["Versions"], json.loads(new_text)["Versions"]
    if set(live) != set(new):
        raise SystemExit("the new manifest lists other files than the live one")
    changed = sorted(name for name in live if live[name] != new[name])
    if changed != sorted(names):
        raise SystemExit("the rows that differ are %s, not the named %s" % (changed, sorted(names)))


# The patch_set.json text: the live record with the new stamp and the new manifest's md5.
def patch_set_text(live_record: str, stamp: str, manifest_md5: str) -> str:
    record = json.loads(live_record)
    record["PatchSet"], record["Md5"] = stamp, manifest_md5
    return json.dumps(record, indent=1)


# The (md5, size) of each file named in `names` as the payload at `path` stores it.
# Every name must be a row of the payload; a copy row has the same file as the player's, so it is read from its own fields too.
def payload_rows(path: str, names: List[str]) -> Rows:
    rows = payload_mod.Reader(path).index["rows"]
    missing = [name for name in names if name not in rows]
    if missing:
        raise SystemExit("%s has no row for %s" % (path, missing))
    return {name: (rows[name]["md5"], rows[name]["size"]) for name in names}


# Writes the new manifest, descriptor and patch_set.json of `target` into `out_dir`/<target>/ and returns the manifest's md5.
# `live_dir`/<target>/ holds the three live files, as pulled from the server before the release.
def build_target(live_dir: str, out_dir: str, target: str, rows: Rows, stamp: str) -> str:
    live = os.path.join(live_dir, target)
    live_text = read_text(os.path.join(live, MANIFEST))
    manifest, descriptor = swap_rows(live_text, rows)
    check_only_differs(live_text, manifest.decode("utf-8"), list(rows))
    md5 = hashlib.md5(manifest).hexdigest()
    folder = os.path.join(out_dir, target)
    os.makedirs(folder, exist_ok=True)
    for name, data in ((MANIFEST, manifest), (DESCRIPTOR, descriptor)):
        with open(os.path.join(folder, name), "wb") as handle:
            handle.write(data)
    write_text(os.path.join(folder, PATCH_SET), patch_set_text(read_text(os.path.join(live, PATCH_SET)), stamp, md5))
    return md5


# The `manifests` command: the new manifest files of every target that has a payload.
def cmd_manifests(args: argparse.Namespace) -> None:
    check_stamp(args.stamp)
    for target, path in parse_pairs(args.payload).items():
        rows = payload_rows(path, args.row)
        md5 = build_target(args.live, args.out, target, rows, args.stamp)
        print("%s: %d row(s) swapped, manifest md5 %s, written to %s" % (target, len(rows), md5, os.path.join(args.out, target)))


# Raises SystemExit when `stamp` is not shaped like a patch set stamp.
def check_stamp(stamp: str) -> None:
    if not STAMP_PATTERN.match(stamp):
        raise SystemExit("%r is not a patch set stamp (the shape is HY-YYYY.MM.DD-N)" % stamp)


# The {target: path} of arguments written `target=path`; a target that is not one of ours is refused.
def parse_pairs(items: List[str]) -> Dict[str, str]:
    pairs: Dict[str, str] = {}
    for item in items:
        target, _, path = item.partition("=")
        if target not in TARGETS or not path:
            raise SystemExit("%r is not <global|cn|ios>=<path>" % item)
        pairs[target] = path
    return pairs


# The `gh release upload` command lines that publish the updater files in `folder`, in the order they must run.
# The step files come first and the indexes and signatures last, because a game that reads a new index at once must find its steps.
def updates_commands(repo: str, tag: str, folder: str) -> List[List[str]]:
    names = sorted(name for name in os.listdir(folder) if os.path.isfile(os.path.join(folder, name)))
    steps = [os.path.join(folder, name) for name in names if not name.endswith(INDEX_SUFFIXES)]
    indexes = [os.path.join(folder, name) for name in names if name.endswith(INDEX_SUFFIXES)]
    if not indexes:
        raise SystemExit("%s holds no index or signature file" % folder)
    commands = []
    for group in (steps, indexes):
        if group:
            commands.append(["gh", "release", "upload", tag, "-R", repo, "--clobber"] + group)
    return commands


# Runs `commands` one after the other with `runner`, and stops at the first one that fails.
def run_all(commands: List[List[str]], runner: Runner) -> None:
    for command in commands:
        code = runner(command)
        if code != 0:
            raise SystemExit("command failed with exit code %d: %s" % (code, " ".join(command[:6])))


# Runs one command line and returns its exit code.
def run_command(command: List[str]) -> int:
    return subprocess.call(command)


# The `publish-updates` command: shows the upload plan, and runs it with --go.
def cmd_publish_updates(args: argparse.Namespace, runner: Runner = run_command) -> None:
    commands = updates_commands(args.repo, args.tag, args.folder)
    for command in commands:
        print("plan:", " ".join(command[:7]), "... (%d file(s))" % (len(command) - 7))
    if args.go:
        run_all(commands, runner)
        print("published")
    else:
        print("nothing was uploaded: add --go to do it")


# The shell script that runs on the server: backs the live files up, installs the new manifests, replaces the old stamp in the settings and restarts the services.
# `uploaded` is the folder on the server that holds the new files, in the same <target>/ layout.
# A stamp that is not shaped like one is refused here, because it goes into a command that edits the live settings.
def remote_script(uploaded: str, old_stamp: str, new_stamp: str, backup: str) -> str:
    check_stamp(old_stamp)
    check_stamp(new_stamp)
    lines = ["set -e", "mkdir -p %s" % backup]
    for target in TARGETS:
        lines.append("mkdir -p %s/%s" % (backup, target))
        files = " ".join("%s/%s/%s" % (SERVER_ROOT, target, name) for name in (MANIFEST, DESCRIPTOR, PATCH_SET))
        lines.append("cp -p %s %s/%s/" % (files, backup, target))
    lines.append("sudo cp -p %s %s/settings.json" % (SERVER_SETTINGS, backup))
    for target in TARGETS:
        new_files = " ".join("%s/%s/%s" % (uploaded, target, name) for name in (MANIFEST, DESCRIPTOR, PATCH_SET))
        lines.append("sudo install -o beacon -g beacon -m 644 %s %s/%s/" % (new_files, SERVER_ROOT, target))
    lines.append("sudo sed -i 's/%s/%s/g' %s" % (old_stamp.replace(".", "\\."), new_stamp, SERVER_SETTINGS))
    lines.append("sudo grep -n 'HY-' %s" % SERVER_SETTINGS)
    lines.append("sudo systemctl restart %s" % " ".join(SERVICES))
    lines.append("sleep 3")
    lines.append("systemctl is-active %s" % " ".join(SERVICES))
    return "\n".join(lines) + "\n"


# The expected manifest md5 of each target in `out_dir`, read from the descriptor files the `manifests` command wrote.
def expected_descriptors(out_dir: str) -> Dict[str, str]:
    return {target: json.loads(read_text(os.path.join(out_dir, target, DESCRIPTOR)))["Md5"] for target in TARGETS}


# Reads the live descriptor of each target from the server at `host` and returns the targets whose manifest md5 is not the expected one.
def wrong_descriptors(host: str, expected: Dict[str, str], reader: Callable[[str, int], Dict[str, Any]] = updatecheck.live_descriptor) -> List[str]:
    return [target for target, md5 in expected.items() if reader(host, updatecheck.PORTS[target]).get("Md5") != md5]


# The ssh and scp command lines that put the new files on the server and run the remote script (its text is piped in by the caller).
def deploy_commands(host: str, user: str, key: str, out_dir: str, uploaded: str) -> List[List[str]]:
    target = "%s@%s" % (user, host)
    options = ["-i", key]
    commands: List[List[str]] = [["ssh"] + options + [target, "mkdir -p " + " ".join("%s/%s" % (uploaded, t) for t in TARGETS)]]
    for t in TARGETS:
        files = [os.path.join(out_dir, t, name) for name in (MANIFEST, DESCRIPTOR, PATCH_SET)]
        commands.append(["scp"] + options + files + ["%s:%s/%s/" % (target, uploaded, t)])
    return commands


# The `deploy-aws` command: shows the plan, and with --go copies the files, runs the remote script and reads the live descriptors back.
def cmd_deploy_aws(args: argparse.Namespace, runner: Runner = run_command) -> None:
    uploaded = "/home/%s/new_%s" % (args.user, args.new_stamp.replace(".", "").replace("-", "_"))
    backup = "/home/%s/backup_%s" % (args.user, args.new_stamp.replace(".", "").replace("-", "_"))
    script = remote_script(uploaded, args.old_stamp, args.new_stamp, backup)
    commands = deploy_commands(args.host, args.user, args.key, args.out, uploaded)
    print("plan: copy the new files of %s to %s, then run on the server:\n%s" % (args.out, uploaded, script))
    if not args.go:
        print("nothing was changed: add --go to do it")
        return
    run_all(commands, runner)
    run_all([["ssh", "-i", args.key, "%s@%s" % (args.user, args.host), "bash -s"]], lambda command: subprocess.run(command, input=script.encode("utf-8")).returncode)
    wrong = wrong_descriptors(args.host, expected_descriptors(args.out))
    if wrong:
        raise SystemExit("the live descriptor is not the new one for: %s" % ", ".join(wrong))
    print("deployed; the live descriptors match the new manifests")


# The command line of the tool.
def parse_args(argv: Optional[List[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="The server side of a new patch set")
    sub = parser.add_subparsers(dest="command", required=True)
    m = sub.add_parser("manifests", help="the new AWS manifests from the live ones and the new payloads")
    m.add_argument("--live", required=True, help="a folder with <target>/{update_version_md5,update_version_md5.md5,patch_set.json} as pulled from the server")
    m.add_argument("--payload", action="append", required=True, help="<global|cn|ios>=<the new payload file>, once per target")
    m.add_argument("--row", action="append", required=True, help="the file name of a changed row, once per file")
    m.add_argument("--stamp", required=True, help="the new patch set stamp")
    m.add_argument("--out", required=True, help="where the new files are written")
    m.set_defaults(handler=cmd_manifests)
    u = sub.add_parser("publish-updates", help="upload the updater's step, index and signature files to a release")
    u.add_argument("--repo", required=True, help="the GitHub repository, owner/name")
    u.add_argument("--tag", required=True, help="the tag of the updates release")
    u.add_argument("--folder", required=True, help="the folder of updcli.py's output")
    u.add_argument("--go", action="store_true", help="really upload; without it only the plan is shown")
    u.set_defaults(handler=cmd_publish_updates)
    d = sub.add_parser("deploy-aws", help="install the new manifests and the new stamp on the server")
    d.add_argument("--host", required=True)
    d.add_argument("--user", required=True)
    d.add_argument("--key", required=True, help="the ssh private key file")
    d.add_argument("--out", required=True, help="the folder the manifests command wrote")
    d.add_argument("--old-stamp", required=True)
    d.add_argument("--new-stamp", required=True)
    d.add_argument("--go", action="store_true", help="really deploy; without it only the plan is shown")
    d.set_defaults(handler=cmd_deploy_aws)
    return parser.parse_args(argv)


# Runs the command named first on the command line.
def main(argv: Optional[List[str]] = None) -> None:
    args = parse_args(argv)
    args.handler(args)


if __name__ == "__main__":
    main()
