# Builds the in-game updater's release files: the update steps and the signed index that lists them.
# A step (installer/updstep.py) holds the changes between two consecutive releases of one target.
# The index lists all steps in order, so a game that is several releases behind applies them one after the other.
# Index layout: UTF-8 text, one `key=value` line each, in the order written below. The game reads it with plain string splitting.
#   CEUI1 (first line), target, baseline, latest, notes, then one `step=` line per step:
#   step=from stamp|to stamp|size|sha256|url|more urls...
#   change=step number (1 is the first step)|file name|flags|md5 before|md5 after|size after   (one per file per step; an empty md5 means the file did not exist / is removed)
# The change lines let the game check every launch which release each file is really at, from the files themselves, without downloading a step.
# Every update is mandatory: the game compares the server's manifest with its own record of the files, so a game whose files differ from the manifest cannot play.
# The index is therefore published at the moment the server's manifest changes, and the game offers only Download and Quit.
# `baseline` is the stamp a fresh install has: the first step goes from it. `latest` is the stamp after the last step.
# The signature of the index is made over its exact bytes (installer/updsign.py).
from typing import Callable, Dict, List, NamedTuple, Optional, Tuple
import hashlib
import os
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chunkdelta
import updstep

# The first line of an index; a reader refuses any other, so an old game does not misread a newer layout.
INDEX_MAGIC = "CEUI1"
# A file smaller than this is sent whole: a delta of a tiny file saves nothing and costs build time.
MIN_DELTA_SIZE = 64 * 1024
# A file larger than this is sent whole: the pure-Python delta maker is too slow on it (about a second per MB), and such files rarely change by a few bytes.
MAX_DELTA_SIZE = 64 * 1024 * 1024
# The zlib level of whole files in a step: the highest, because steps are downloaded and size matters more than build time.
COMPRESS_LEVEL = 9

# A manifest as {file name: (md5 in lower case, size)}, the part of update_version_md5 the builder needs.
Manifest = Dict[str, Tuple[str, int]]
# A function that returns the bytes of the file `name` with the given lower-case md5, or None when this release set does not have it.
Reader = Callable[[str, str], Optional[bytes]]


# One step as the index lists it.
class StepInfo(NamedTuple):
    from_stamp: str
    to_stamp: str
    size: int               # Bytes of the step file.
    sha256: str             # SHA-256 of the step file, lower-case hex: this is what the signed index vouches for.
    urls: List[str]         # Where the step file can be downloaded, tried in order.


# One file's change in one step as the index lists it.
class Change(NamedTuple):
    step_no: int            # 1-based position of the step in the index.
    name: str
    flags: int              # updstep flags (FLAG_ADDRESS).
    base_md5: str           # md5 before the step, "" when the file did not exist.
    new_md5: str            # md5 after the step, "" when the step removes the file.
    new_size: int


# A parsed index.
class Index(NamedTuple):
    target: str
    baseline: str
    latest: str
    notes: str
    steps: List[StepInfo]
    changes: List[Change]


# The index text for `target` with its steps and their file changes in order.
def write_index(target: str, baseline: str, notes: str, steps: List[StepInfo], changes: List[Change]) -> bytes:
    lines = [INDEX_MAGIC, "target=" + target, "baseline=" + baseline, "latest=" + (steps[-1].to_stamp if steps else baseline), "notes=" + notes.replace("\n", " / ")]
    for s in steps:
        lines.append("step=" + "|".join([s.from_stamp, s.to_stamp, str(s.size), s.sha256] + s.urls))
    for c in changes:
        lines.append("change=" + "|".join([str(c.step_no), c.name, str(c.flags), c.base_md5, c.new_md5, str(c.new_size)]))
    return ("\n".join(lines) + "\n").encode("utf-8")


# The Index in `data`; raises ValueError for anything that is not an index of this layout.
def read_index(data: bytes) -> Index:
    lines = data.decode("utf-8").split("\n")
    if not lines or lines[0] != INDEX_MAGIC:
        raise ValueError("not an update index")
    fields: Dict[str, str] = {}
    steps: List[StepInfo] = []
    changes: List[Change] = []
    for line in lines[1:]:
        if not line:
            continue
        key, _, value = line.partition("=")
        if key == "step":
            p = value.split("|")
            steps.append(StepInfo(p[0], p[1], int(p[2]), p[3], p[4:]))
        elif key == "change":
            p = value.split("|")
            changes.append(Change(int(p[0]), p[1], int(p[2]), p[3], p[4], int(p[5])))
        else:
            fields[key] = value
    return Index(fields["target"], fields["baseline"], fields["latest"], fields.get("notes", ""), steps, changes)


# The files that differ between two manifests: (changed or added names, removed names), each sorted so a build is repeatable.
def diff_manifests(old: Manifest, new: Manifest) -> Tuple[List[str], List[str]]:
    changed = sorted(n for n, v in new.items() if old.get(n, ("", 0))[0] != v[0])
    removed = sorted(n for n in old if n not in new)
    return changed, removed


# The entry that turns `old_bytes` (None for a new file) into `new_bytes`: a delta when it is smaller than the whole file, else the whole file.
def make_entry(name: str, old_bytes: Optional[bytes], new_bytes: bytes, flags: int) -> updstep.Entry:
    new_md5 = hashlib.md5(new_bytes).hexdigest()
    whole = zlib.compress(new_bytes, COMPRESS_LEVEL)
    best = (updstep.OP_FULL, whole)
    if old_bytes is not None and MIN_DELTA_SIZE <= len(new_bytes) <= MAX_DELTA_SIZE and len(old_bytes) <= MAX_DELTA_SIZE:
        delta = chunkdelta.make(old_bytes, new_bytes)
        if len(delta) < len(whole):
            best = (updstep.OP_DELTA, delta)
    base_md5 = hashlib.md5(old_bytes).hexdigest() if old_bytes is not None else ""
    return updstep.Entry(name, best[0], flags, base_md5, new_md5, len(new_bytes), best[1])


# The step from the release described by `old` to the one described by `new`.
# `read_old` and `read_new` return the bytes of a file of each release (see Reader). `address_files` are the names that carry the server address.
# Raises ValueError when a file the step needs cannot be read or its md5 is not the manifest's, so a step is never built from the wrong files.
def build_step(old: Manifest, new: Manifest, read_old: Reader, read_new: Reader, address_files: List[str], from_stamp: str, to_stamp: str) -> updstep.Step:
    changed, removed = diff_manifests(old, new)
    entries: List[updstep.Entry] = []
    for name in changed:
        new_bytes = read_new(name, new[name][0])
        if new_bytes is None:
            raise ValueError("the new release has no file %s with md5 %s" % (name, new[name][0]))
        old_bytes = read_old(name, old[name][0]) if name in old else None
        if name in old and old_bytes is None:
            raise ValueError("the old release has no file %s with md5 %s" % (name, old[name][0]))
        entries.append(make_entry(name, old_bytes, new_bytes, updstep.FLAG_ADDRESS if name in address_files else 0))
    for name in removed:
        entries.append(updstep.Entry(name, updstep.OP_REMOVE, 0, old[name][0], "", 0, b""))
    return updstep.Step(from_stamp, to_stamp, entries)


# The index line of a built step stored at `urls`, so the caller does not hash and size it by hand.
def describe(step: updstep.Step, urls: List[str]) -> Tuple[StepInfo, bytes]:
    data = updstep.write(step)
    return StepInfo(step.from_stamp, step.to_stamp, len(data), hashlib.sha256(data).hexdigest(), urls), data


# The index's change lines for the entries of `step`, which is the step number `step_no`.
def changes_of(step: updstep.Step, step_no: int) -> List[Change]:
    return [Change(step_no, e.name, e.flags, e.base_md5, e.new_md5, e.new_size) for e in step.entries]
