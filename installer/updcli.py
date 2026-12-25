# The maintainer's command line for the in-game updater's release files. It runs on the maintainer's computer only; the game never contains it.
#   keygen  --private FILE --public FILE         makes the signing key pair (refuses to overwrite).
#   build   ...                                  builds the next step from two manifests and appends it to the index, then signs the index.
#   verify  --index FILE --sig FILE --public HEX checks an index the way the game does.
# The private key is a file outside every repository; this tool never prints it.
from typing import List, Optional
import argparse
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import updpc
import updrelease
import updsign

# Names of the files written per release: the step, the index and the index signature (target and stamp are filled in).
STEP_NAME = "%s-%s.ceus"
INDEX_NAME = "index_%s.txt"
SIGNATURE_NAME = "index_%s.sig"


# The manifest in a game's `update_version_md5` file as {name: (lower-case md5, size)}.
def load_manifest(path: str) -> updrelease.Manifest:
    with open(path, encoding="utf-8") as fh:
        versions = json.load(fh)["Versions"]
    return {name: (row["Md5"].lower(), row["Size"]) for name, row in versions.items()}


# A Reader that looks for a file in each of `roots` in order and returns the first whose md5 matches, so a patched overlay can sit in front of the original files.
def root_reader(roots: List[str]) -> updrelease.Reader:
    def read(name: str, want: str) -> Optional[bytes]:
        for root in roots:
            path = os.path.join(root, name)
            if os.path.isfile(path):
                with open(path, "rb") as fh:
                    data = fh.read()
                if hashlib.md5(data).hexdigest() == want:
                    return data
        return None
    return read


# The arguments of the command line.
def parse(argv: List[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Release files of the in-game updater")
    sub = p.add_subparsers(dest="command", required=True)
    k = sub.add_parser("keygen")
    k.add_argument("--private", required=True)
    k.add_argument("--public", required=True)
    i = sub.add_parser("init", help="the first index of a target: no steps yet, the baseline is the newest release")
    i.add_argument("--target", required=True, help="global, cn, ios or pc")
    i.add_argument("--baseline", required=True, help="the stamp a fresh install has")
    i.add_argument("--key", required=True, help="the private key file")
    i.add_argument("--out", required=True)
    b = sub.add_parser("build")
    b.add_argument("--target", required=True, help="global, cn, ios or pc")
    b.add_argument("--baseline", required=True, help="the stamp a fresh install has")
    b.add_argument("--from-stamp", required=True)
    b.add_argument("--to-stamp", required=True)
    b.add_argument("--old-manifest", required=True)
    b.add_argument("--new-manifest", required=True)
    b.add_argument("--old-root", action="append", required=True)
    b.add_argument("--new-root", action="append", required=True)
    b.add_argument("--address-file", action="append", default=[])
    b.add_argument("--pc-scripts", help="the Monolith scripts folder: the steps then carry the PC form of the files (target pc)")
    b.add_argument("--notes", default="")
    b.add_argument("--url-base", action="append", required=True, help="where the step is published; the step file name is appended")
    b.add_argument("--previous-index", help="the index of the release before, whose steps are kept")
    b.add_argument("--key", required=True, help="the private key file")
    b.add_argument("--out", required=True)
    v = sub.add_parser("verify")
    v.add_argument("--index", required=True)
    v.add_argument("--sig", required=True)
    v.add_argument("--public", required=True, action="append", help="a public key as hex")
    return p.parse_args(argv)


# Writes a new key pair to the two files; refuses to replace an existing private key, because losing it strands every installed game.
def keygen(private: str, public: str) -> None:
    if os.path.exists(private):
        raise SystemExit("refusing to overwrite " + private)
    pem, raw = updsign.generate()
    with open(private, "w", encoding="utf-8") as fh:
        fh.write(pem)
    with open(public, "w", encoding="utf-8") as fh:
        fh.write(raw.hex() + "\n")
    print("public key", raw.hex())


# Builds the step, appends it to the previous index's steps, writes the three files into `out` and signs the index.
def build(a: argparse.Namespace) -> None:
    old, new = load_manifest(a.old_manifest), load_manifest(a.new_manifest)
    read_old, read_new = root_reader(a.old_root), root_reader(a.new_root)
    if a.pc_scripts:
        transform = updpc.load_transform(a.pc_scripts)
        read_old, read_new = updpc.pc_reader(read_old, transform), updpc.pc_reader(read_new, transform)
    step = updrelease.build_step(old, new, read_old, read_new, a.address_file, a.from_stamp, a.to_stamp)
    name = STEP_NAME % (a.target, a.to_stamp)
    info, data = updrelease.describe(step, [base.rstrip("/") + "/" + name for base in a.url_base])
    steps: List[updrelease.StepInfo] = []
    changes: List[updrelease.Change] = []
    if a.previous_index:
        with open(a.previous_index, "rb") as fh:
            previous = updrelease.read_index(fh.read())
        steps, changes = previous.steps, previous.changes
    index = updrelease.write_index(a.target, a.baseline, a.notes, steps + [info], changes + updrelease.changes_of(step, len(steps) + 1))
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, name), "wb") as fh:
        fh.write(data)
    with open(a.key, encoding="utf-8") as fh:
        signature = updsign.sign(fh.read(), index)
    with open(os.path.join(a.out, INDEX_NAME % a.target), "wb") as fh:
        fh.write(index)
    with open(os.path.join(a.out, SIGNATURE_NAME % a.target), "wb") as fh:
        fh.write(signature)
    print("step %s: %d bytes, %d files" % (name, len(data), len(step.entries)))


# Writes and signs the first index of a target into the folder `a.out`: it lists no step, because a fresh install of the newest release has nothing to update.
# Why it exists: the first release only brings the updater itself (through the installer), so there is no earlier release to build a step from.
def init(a: argparse.Namespace) -> None:
    index = updrelease.write_index(a.target, a.baseline, "", [], [])
    os.makedirs(a.out, exist_ok=True)
    with open(a.key, encoding="utf-8") as fh:
        signature = updsign.sign(fh.read(), index)
    with open(os.path.join(a.out, INDEX_NAME % a.target), "wb") as fh:
        fh.write(index)
    with open(os.path.join(a.out, SIGNATURE_NAME % a.target), "wb") as fh:
        fh.write(signature)
    print("index %s: baseline %s, no steps" % (a.target, a.baseline))


# Checks an index and its signature against the given public keys (hex), the way the game does.
def verify(a: argparse.Namespace) -> bool:
    with open(a.index, "rb") as fh:
        index = fh.read()
    with open(a.sig, "rb") as fh:
        signature = fh.read()
    ok = updsign.verify([bytes.fromhex(k) for k in a.public], index, signature)
    print("signature", "valid" if ok else "INVALID")
    return ok


# Runs the chosen command; returns the process exit code.
def main(argv: List[str]) -> int:
    a = parse(argv)
    if a.command == "keygen":
        keygen(a.private, a.public)
    elif a.command == "init":
        init(a)
    elif a.command == "build":
        build(a)
    else:
        return 0 if verify(a) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
