# Checks that every file row of a payload still matches the manifest the payload was made against.
# Each payload stores the update server's manifest as it was when the payload was made (`server_manifest`).
# A row whose md5 or size differs from that manifest was built from an OLDER copy of a served file.
# That happens when a file was redeployed after the payload was made, and the installer would then fail on that row.
# Rows that depend on the server address are skipped, because their bytes differ per server.
# Run it after every deploy that touches a served file.
# Usage: python check_payload.py payload_global.bbp [payload_cn.bbp ...]; the exit code is 1 when any row differs.
from typing import List, Optional, Tuple
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import payload as payload_mod
import servermanifest

# One disagreeing row: (file name, row kind, the payload's md5, the manifest's md5).
Mismatch = Tuple[str, str, str, str]
# How many disagreeing rows are listed per payload; more than this is noise.
LISTED = 20


# The rows of the payload at `path` that disagree with the payload's own manifest.
def check(path: str) -> List[Mismatch]:
    reader = payload_mod.Reader(path)
    try:
        manifest = json.loads(reader.blob(reader.index["server_manifest"]).decode("utf-8"))["Versions"]
        found: List[Mismatch] = []
        for name, row in reader.index["rows"].items():
            if servermanifest.depends_on_server(row):
                continue
            listed = manifest.get(name)
            if listed is not None and (listed["Md5"].upper(), listed["Size"]) != (row["md5"].upper(), row["size"]):
                found.append((name, row["k"], row["md5"], listed["Md5"].upper()))
        return found
    finally:
        reader.close()


# Prints the result for each payload named on the command line and exits 1 when any row differs.
def main(argv: Optional[List[str]] = None) -> None:
    total = 0
    for path in (sys.argv[1:] if argv is None else argv):
        bad = check(path)
        total += len(bad)
        print("%s: %s" % (path, "all rows match the manifest" if not bad else "%d row(s) DIFFER from the manifest" % len(bad)))
        for name, kind, mine, theirs in bad[:LISTED]:
            print("   %s (%s): payload %s, manifest %s" % (name, kind, mine[:8], theirs[:8]))
    sys.exit(1 if total else 0)


if __name__ == "__main__":
    main()
