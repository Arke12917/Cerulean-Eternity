# Applies the in-game updater's steps to an installed game's update folder. This is the reference the C# code in the game must match.
# The PC launcher can run it as it is. The rules, in order:
#   1. What is installed is read from the files themselves, never from a note of what was done: each file the index tracks is hashed and
#      compared with the md5s the index's change lines give for every release. A half-finished install, an older file copied back by the game's
#      own import, or an update that was never run all show up the same way: the file is not at its final md5.
#   2. A file not at its final md5 is rebuilt from the release it is really at (a file of the update folder, or else the same file in the import
#      folder the game copies from), through every later step. A file that is none of the known releases is never touched.
#   3. A step is only used when the signed index lists it and its SHA-256 matches, and only the steps a file needs are downloaded.
#   4. The new files are built in memory and checked against their md5 and size before any file of the game is touched.
#   5. The changed files are written with the old copies kept in a backup folder and a journal, so a crash or an error puts the old files back.
#   6. The game's own manifest records are set to the final md5s, because the game only loads a file whose md5 equals its record row.
#   7. A file that exists only in the import folder (a fresh or half-finished install from an older payload) is rebuilt there, in place of the old
#      copy, and the game's own import then copies the right file as it always does; the game has no record row for it yet, so writing it into the
#      update folder would make the game fetch it from the server.
#   8. A stale copy in the import folder of a file rebuilt in the update folder is deleted, as the game does itself for files it has taken over:
#      otherwise the game would meet a file of the right size but the wrong md5 there and try to download it from the server.
from typing import Callable, Dict, List, NamedTuple, Optional, TextIO
import hashlib
import os
import re
import shutil
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chunkdelta
import updrelease
import updstep

# The folder inside the update folder where the old copies and the journal are kept; it exists only while an update is applied.
WORK_DIR = ".ceu"
# Names inside WORK_DIR: the old copies, and the list of files a commit has started on.
BACKUP_DIR = "backup"
JOURNAL = "journal.txt"
# The row text a record gets for a file that was not in it, in the order and spelling of the game's own manifest rows.
NEW_ROW = '"%s":{"Md5":"%s","Size":%d,"ResCategory":0,"Language":null},'
# Where new rows are inserted in a record: right after the start of the Versions object, which is where every row is.
VERSIONS_OPEN = '"Versions":{'
# The row of one file in a record: group 1 is the md5, group 2 the size and group 3 anything after the size (language and so on).
ROW_PATTERN = r'"%s":\{"Md5":"([0-9A-Fa-f]{32})","Size":(\d+)(,[^}]*)?\},?'

# A function that downloads the first working one of the given URLs and returns its bytes; raises OSError when none works.
Fetch = Callable[[List[str]], bytes]
# A progress callback: (message, fraction between 0 and 1).
Progress = Callable[[str, float], None]


# One file that has to be rebuilt: where its bytes come from now and the changes still to apply to them in step order.
class Task(NamedTuple):
    name: str
    source: str                         # Path of the file to start from, "" when the file does not exist yet (a file the update adds).
    in_import: bool                     # True when the source is the copy in the import folder, which is then where the result goes.
    chain: List[updrelease.Change]      # The changes after the release the source is at; the last one is the final state.


# What looking at the installed files found.
class Assessment(NamedTuple):
    tasks: List[Task]                   # Files to rebuild.
    rows: List[updrelease.Change]       # The final change of files that are right but whose record row is not.
    left: List[str]                     # Address files a player's own server makes different: left as they are.
    absent: List[str]                   # Files that are neither in the update folder nor anywhere known: the game's own copy or download has to bring them first.
    wrong: List[str]                    # Files that are none of the releases the index knows: not touched, the update cannot go on.


# The lower-case md5 of the file at `path`, or "" when there is no such file.
def file_md5(path: str) -> str:
    if not os.path.isfile(path):
        return ""
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# The index's changes grouped by file name, each group in step order.
def group_changes(index: updrelease.Index) -> Dict[str, List[updrelease.Change]]:
    groups: Dict[str, List[updrelease.Change]] = {}
    for c in sorted(index.changes, key=lambda c: c.step_no):
        groups.setdefault(c.name, []).append(c)
    return groups


# The changes of `chain` still to apply to a file whose md5 is `md5`: the ones after the release it is at, all of them when it is the first release; None when it is none of them.
# An empty md5 (no file) is the first release only when the file did not exist then.
def remaining(chain: List[updrelease.Change], md5: str) -> Optional[List[updrelease.Change]]:
    for j in range(len(chain) - 1, -1, -1):
        if md5 and chain[j].new_md5 == md5:
            return chain[j + 1:]
    if chain[0].base_md5 == md5:
        return list(chain)
    return None


# The md5 of `name` in the record text, lower case, or "" when the record has no such row.
def record_md5(text: str, name: str) -> str:
    found = re.search(ROW_PATTERN % re.escape(name), text)
    return found.group(1).lower() if found else ""


# True when every record that exists has the row of `name` at `md5` (a removed file, md5 "", has no row).
def records_agree(game_dir: str, records: List[str], name: str, md5: str) -> bool:
    for record in records:
        path = os.path.join(game_dir, record)
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                if record_md5(fh.read(), name) != md5:
                    return False
    return True


# Looks at every file the index tracks and sorts it into the groups of Assessment. `import_dir` is the folder the game copies files from, or "".
def assess(index: updrelease.Index, game_dir: str, records: List[str], import_dir: str) -> Assessment:
    a = Assessment([], [], [], [], [])
    for name, chain in group_changes(index).items():
        final = chain[-1].new_md5
        path = os.path.join(game_dir, name)
        have = file_md5(path)
        if have == final:
            if not records_agree(game_dir, records, name, final):
                a.rows.append(chain[-1])
            continue
        todo, source = remaining(chain, have), path
        other = os.path.join(import_dir, name) if import_dir else ""
        if other and os.path.isfile(other) and (todo is None or not have):
            copy = remaining(chain, file_md5(other))
            if copy is not None:
                todo, source = copy, other
        if todo is None:
            (a.left if chain[0].flags & updstep.FLAG_ADDRESS else a.absent if not have else a.wrong).append(name)
        elif todo:
            a.tasks.append(Task(name, source if os.path.isfile(source) else "", source == other, todo))
    return a


# True when `a` has anything to do.
def pending(a: Assessment) -> bool:
    return bool(a.tasks or a.rows)


# The bytes that `entry` turns `data` (None for no file) into, checked against the entry's md5 and size and against the md5 of `data` it was made for.
def build_new(entry: updstep.Entry, data: Optional[bytes]) -> Optional[bytes]:
    have = hashlib.md5(data).hexdigest() if data is not None else ""
    if have != entry.base_md5:
        raise ValueError("the file %s is not the one the update was made for" % entry.name)
    if entry.op == updstep.OP_REMOVE:
        return None
    if entry.op == updstep.OP_FULL:
        out = zlib.decompress(entry.blob)
    else:
        out = chunkdelta.apply(data or b"", entry.blob)
    if hashlib.md5(out).hexdigest() != entry.new_md5 or len(out) != entry.new_size:
        raise ValueError("the rebuilt file %s is not the one the step promises" % entry.name)
    return out


# `text` (a game manifest record) with the row of `name` changed to md5 `md5` and `size`, added when missing, or removed when `md5` is empty.
def patch_record(text: str, name: str, md5: str, size: int) -> str:
    row = re.compile(ROW_PATTERN % re.escape(name))
    found = row.search(text)
    if not md5:
        return row.sub("", text, count=1) if found else text
    if found:
        return text[:found.start()] + re.sub(r'"Md5":"[0-9A-Fa-f]{32}","Size":\d+', '"Md5":"%s","Size":%d' % (md5.upper(), size), found.group(0), count=1) + text[found.end():]
    at = text.index(VERSIONS_OPEN) + len(VERSIONS_OPEN)
    return text[:at] + NEW_ROW % (name, md5.upper(), size) + text[at:]


# Writes `data` to `path`, creating the folder. The file is written in place and not renamed over, because a virus scanner can refuse a rename over a game file.
def _write(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


# Puts back every file the journal in `work` names from the backup folder (or deletes it when it was new), then removes `work`. Used after an error and at the next start after a crash.
def recover(game_dir: str, work: str) -> None:
    journal = os.path.join(work, JOURNAL)
    if os.path.isfile(journal):
        with open(journal, encoding="utf-8") as fh:
            names = [n for n in fh.read().split("\n") if n]
        for name in names:
            saved = os.path.join(work, BACKUP_DIR, name)
            target = os.path.join(game_dir, name)
            if os.path.isfile(saved):
                shutil.copyfile(saved, target)
            elif os.path.isfile(target):
                os.remove(target)
    shutil.rmtree(work, ignore_errors=True)


# The numbers of the steps the tasks need, in order: only the steps that carry a change of a file that must be rebuilt.
def step_numbers(tasks: List[Task]) -> List[int]:
    return sorted({c.step_no for t in tasks for c in t.chain})


# The steps the tasks need, downloaded, checked against the signed index and parsed, as {step number: {file name: entry}}.
def fetch_steps(index: updrelease.Index, tasks: List[Task], fetch: Fetch, progress: Optional[Progress]) -> Dict[int, Dict[str, updstep.Entry]]:
    numbers = step_numbers(tasks)
    steps: Dict[int, Dict[str, updstep.Entry]] = {}
    for n, no in enumerate(numbers):
        info = index.steps[no - 1]
        if progress:
            progress("Downloading %s (%d of %d)" % (info.to_stamp, n + 1, len(numbers)), n / len(numbers))
        data = fetch(info.urls)
        if len(data) != info.size or hashlib.sha256(data).hexdigest() != info.sha256:
            raise ValueError("the downloaded update for %s does not match the signed index" % info.to_stamp)
        steps[no] = {e.name: e for e in updstep.read(data).entries}
    return steps


# The final bytes of every task (None for a removed file), built through all its changes in memory.
def build_all(tasks: List[Task], steps: Dict[int, Dict[str, updstep.Entry]]) -> Dict[str, Optional[bytes]]:
    out: Dict[str, Optional[bytes]] = {}
    for t in tasks:
        data: Optional[bytes] = None
        if t.source:
            with open(t.source, "rb") as fh:
                data = fh.read()
        for c in t.chain:
            data = build_new(steps[c.step_no][t.name], data)
        out[t.name] = data
    return out


# Writes the built files and deletes the removed ones. Each old file is saved into the backup folder first and only then named in the journal, so the journal never names a file that has no backup but existed.
def _commit(built: Dict[str, Optional[bytes]], game_dir: str, work: str, journal: TextIO) -> None:
    for name, data in built.items():
        path = os.path.join(game_dir, name)
        if os.path.isfile(path):
            os.makedirs(os.path.dirname(os.path.join(work, BACKUP_DIR, name)), exist_ok=True)
            shutil.copyfile(path, os.path.join(work, BACKUP_DIR, name))
        journal.write(name + "\n")
        journal.flush()
        if data is None:
            if os.path.isfile(path):
                os.remove(path)
        else:
            _write(path, data)


# Sets the rows of `finals` (the final change of each touched file) in each record file, saving the record into the backup folder first.
def _update_records(finals: List[updrelease.Change], game_dir: str, work: str, journal: TextIO, records: List[str]) -> None:
    for record in records:
        path = os.path.join(game_dir, record)
        if not os.path.isfile(path):
            continue
        os.makedirs(os.path.join(work, BACKUP_DIR), exist_ok=True)
        shutil.copyfile(path, os.path.join(work, BACKUP_DIR, record))
        journal.write(record + "\n")
        journal.flush()
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        for c in finals:
            text = patch_record(text, c.name, c.new_md5, c.new_size)
        _write(path, text.encode("utf-8"))


# Deletes the copies in `import_dir` of the given files whose md5 is not the final one, as the game itself deletes a file it has taken over. A file that cannot be deleted is left: the game then meets it as it did before.
def clean_import(finals: List[updrelease.Change], import_dir: str) -> None:
    for c in finals:
        path = os.path.join(import_dir, c.name)
        if import_dir and os.path.isfile(path) and file_md5(path) != c.new_md5:
            try:
                os.remove(path)
            except OSError:
                pass


# Replaces the file at `path` with `data` by writing a neighbour first, so a crash never leaves half a file under the real name (a half file is none of the releases and would block the next update).
# Falls back to writing in place when the rename is refused (a virus scanner can do that).
def write_beside(path: str, data: bytes) -> None:
    temp = path + ".ceu-tmp"
    _write(temp, data)
    try:
        os.replace(temp, path)
    except OSError:
        _write(path, data)
        os.remove(temp)


# Brings the game in `game_dir` up to the latest release of `index`: whatever files are not at their final state are rebuilt (see the rules at the top).
# `fetch` downloads a step from its URLs. Returns the names left alone because of a player's own server.
# Raises ValueError, with nothing changed, when a file is none of the releases of the index or a download does not match the signed index.
def update(index: updrelease.Index, game_dir: str, fetch: Fetch, records: List[str], import_dir: str = "", progress: Optional[Progress] = None) -> List[str]:
    work = os.path.join(game_dir, WORK_DIR)
    recover(game_dir, work)
    a = assess(index, game_dir, records, import_dir)
    if a.wrong:
        raise ValueError("these files are not the ones this update was made for: " + ", ".join(a.wrong[:5]))
    if not pending(a):
        return a.left
    built = build_all(a.tasks, fetch_steps(index, a.tasks, fetch, progress))
    here = [t for t in a.tasks if not t.in_import]
    finals = [t.chain[-1] for t in here] + a.rows
    try:
        os.makedirs(os.path.join(work, BACKUP_DIR), exist_ok=True)
        with open(os.path.join(work, JOURNAL), "w", encoding="utf-8") as journal:
            _commit({t.name: built[t.name] for t in here}, game_dir, work, journal)
            _update_records(finals, game_dir, work, journal, records)
    except BaseException:
        recover(game_dir, work)
        raise
    shutil.rmtree(work, ignore_errors=True)
    for t in a.tasks:
        if t.in_import and built[t.name] is not None:
            write_beside(os.path.join(import_dir, t.name), built[t.name])
    clean_import(finals, import_dir)
    return a.left
