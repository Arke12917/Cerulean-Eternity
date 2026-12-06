# Edit files for native libraries (the .so files of the Android app): a few bytes changed at fixed places.
# A native patch is too small and too exact for a diff of source: it is the place, the bytes the library has there, and the bytes it gets.
# The bytes the library has are checked first, so a patch for one build of the game never lands in another build by accident.
#
# The file is a list of blocks:
#   # comment lines (what the patch does and why)
#   patch: <number>
#   title: <one line>
#   targets: global cn                 (optional, default all three)
#   file: <path of the library inside the APK>
#   at 0x2AB92DC  <old bytes in hex> -> <new bytes in hex>   # what the code there is
from dataclasses import dataclass, field
from typing import List, Optional, Tuple
import re

from patching import edits

# The ending of an edit file for native libraries.
EXTENSION = ".nativepatch"
# The clients, as in the Lua edit files.
TARGETS = edits.TARGETS
# One edit line: the offset, the old bytes, the new bytes, and an optional note.
_AT = re.compile(r"^at\s+(0x[0-9A-Fa-f]+|\d+)\s+([0-9A-Fa-f]+)\s*->\s*([0-9A-Fa-f]+)\s*(?:#\s*(.*))?$")


# One change: the offset in the file, the bytes that must be there, the bytes to write, and a note.
@dataclass
class Change:
    offset: int
    old: bytes
    new: bytes
    note: str = ""


# The changes of one library, for the clients in `targets`.
@dataclass
class LibraryEdit:
    file: str
    targets: Tuple[str, ...]
    changes: List[Change] = field(default_factory=list)


# One edit file: its number, title and comment, and the libraries it changes.
@dataclass
class NativePatch:
    number: int
    title: str
    comment: List[str]
    libraries: List[LibraryEdit] = field(default_factory=list)


# The text of an edit file.
def render(patch: NativePatch) -> str:
    out = [f"# {line}" if line else "#" for line in patch.comment]
    out += [f"patch: {patch.number}", f"title: {patch.title}"]
    for library in patch.libraries:
        out.append(f"file: {library.file}")
        if library.targets != TARGETS:
            out.append("targets: " + " ".join(library.targets))
        for change in library.changes:
            out.append(f"at 0x{change.offset:X}  {change.old.hex()} -> {change.new.hex()}" + (f"   # {change.note}" if change.note else ""))
    return "\n".join(out) + "\n"


# The edit file in `text`.
def parse(text: str) -> NativePatch:
    patch = NativePatch(0, "", [])
    library: Optional[LibraryEdit] = None
    seen_patch = False
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            if not seen_patch:
                patch.comment.append(line[2:] if line.startswith("# ") else line[1:])
            continue
        if line.startswith("patch:"):
            patch.number, seen_patch = int(line[6:]), True
        elif line.startswith("title:"):
            patch.title = line[6:].strip()
        elif line.startswith("file:"):
            library = LibraryEdit(line[5:].strip(), TARGETS)
            patch.libraries.append(library)
        elif line.startswith("targets:") and library is not None:
            library.targets = tuple(line[8:].split())
            if not set(library.targets) <= set(TARGETS):
                raise edits.EditError(f"line {number}: unknown client in {line!r}")
        elif library is not None and _AT.match(line):
            match = _AT.match(line)
            old, new = bytes.fromhex(match.group(2)), bytes.fromhex(match.group(3))
            if len(old) != len(new):
                raise edits.EditError(f"line {number}: the old and the new bytes must be the same length")
            library.changes.append(Change(int(match.group(1), 0), old, new, (match.group(4) or "").strip()))
        else:
            raise edits.EditError(f"line {number}: cannot read {raw!r}")
    if not seen_patch or not patch.libraries:
        raise edits.EditError("an edit file needs a `patch:` line and a `file:` block")
    return patch


# The library `data` with the changes applied. A place whose bytes are not the old bytes stops the patch.
def apply(data: bytes, changes: List[Change], name: str = "library") -> bytes:
    out = bytearray(data)
    for change in changes:
        found = bytes(out[change.offset:change.offset + len(change.old)])
        if found != change.old:
            raise edits.EditError(f"{name}: at 0x{change.offset:X} the bytes are {found.hex()}, the patch expects {change.old.hex()} (another build of the game?)")
        out[change.offset:change.offset + len(change.new)] = change.new
    return bytes(out)


# How many bytes `make` compares at once while looking for the first difference.
BLOCK = 4096


# The offsets of the bytes that differ in `old` and `new` (the same length), in order. Equal blocks are skipped whole, because the files are tens of megabytes.
def _differing(old: bytes, new: bytes) -> List[int]:
    found: List[int] = []
    for start in range(0, len(old), BLOCK):
        if old[start:start + BLOCK] != new[start:start + BLOCK]:
            found += [at for at in range(start, min(start + BLOCK, len(old))) if old[at] != new[at]]
    return found


# The changes that turn `old` into `new` (two builds of one library, the same length): one change for every run of bytes that differ.
# Differing bytes closer than `join` bytes to each other are one change.
def make(old: bytes, new: bytes, join: int = 4) -> List[Change]:
    if len(old) != len(new):
        raise edits.EditError("the two libraries are not the same length")
    changes: List[Change] = []
    run: List[int] = []
    for at in _differing(old, new) + [-1]:
        if run and (at < 0 or at - run[-1] > join):
            changes.append(Change(run[0], old[run[0]:run[-1] + 1], new[run[0]:run[-1] + 1]))
            run = []
        if at >= 0:
            run.append(at)
    return changes
