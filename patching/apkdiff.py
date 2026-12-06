# Compares two Android apps (APK files) by what the phone reads from them: the decoded manifest, the resource table and the list of files.
# It is how the CN app, which the installer builds with a per-file delta, is written down as a readable list of changes instead of as bytes:
# the list says what differs between the player's own CN app and the one the installer makes, and this check proves the list is complete.
# The decoding is done by `aapt2` (Android build tools); it is needed only to write and to check an edit file, never to install.
#
# The file is a list of blocks:
#   # comment lines (what the changes are and why)
#   patch: <number>
#   title: <one line>
#   targets: cn
#   rename: <old package name> -> <new package name>      (the package name is replaced everywhere in the decoded text before comparing)
#   manifest:
#   + <a decoded manifest line that the built app has and the original has not>
#   - <a line that the original has and the built app has not>
#   resources: ...                                         (the same, for the resource table)
#   files: ...                                             (the same, for the names of the files in the APK; `+ name` / `- name` / `~ name` for a changed file)
from dataclasses import dataclass, field
from difflib import unified_diff
from typing import Dict, List, Optional, Tuple
import re
import subprocess
import zipfile

from patching import edits

# The ending of this kind of edit file.
EXTENSION = ".apkdiff"
# The clients, as in the other edit files.
TARGETS = edits.TARGETS
# The three parts that are compared, in the order they are written.
SECTIONS = ("manifest", "resources", "files")
# The signature files of an APK: every build signs the app again, so they are never part of a comparison.
SIGNATURE_FILES = re.compile(r"^META-INF/[^/]+\.(SF|RSA|DSA|EC|MF)$")
# The `(line=N)` that the manifest dump prints after an element: the build tool does not keep line numbers, so they differ and mean nothing.
_LINE_NUMBER = re.compile(r" \(line=\d+\)")
# `="value" (Raw: "value")` is how the dump prints a string attribute, and `=value` how it prints the same attribute after a rebuild.
_RAW_VALUE = re.compile(r'="([^"]*)" \(Raw: "[^"]*"\)')
# The word the dump of a resource table puts after a name that is public; a rebuild marks every entry, so the word is dropped.
_PUBLIC = " PUBLIC"
# The qualifier the build tool adds to the folder names of resources that older phones also read (`drawable-hdpi-v4`).
V4_QUALIFIER = "-v4"
# The two spellings of one API level (`13` and `13.0.0`) that two versions of the build tool write into the manifest.
API_NAME_LONG, API_NAME_SHORT = "=13.0.0", "=13"


# One block of expected differences: the lines the built app has (`+`) and the lines the original has (`-`).
@dataclass
class Section:
    added: List[str] = field(default_factory=list)
    removed: List[str] = field(default_factory=list)
    changed: List[str] = field(default_factory=list)


# One edit file: its number, title and comment, the package rename, and the expected differences of each part.
@dataclass
class ApkDiff:
    number: int
    title: str
    comment: List[str]
    targets: Tuple[str, ...] = TARGETS
    rename: Optional[Tuple[str, str]] = None
    sections: Dict[str, Section] = field(default_factory=lambda: {name: Section() for name in SECTIONS})


# The text `aapt2 dump <what> <apk>` prints. `what` is "xmltree --file AndroidManifest.xml" or "resources".
def _aapt(apk: str, *what: str) -> List[str]:
    done = subprocess.run(["aapt2", "dump", *what, apk], capture_output=True, text=True, errors="replace")
    if done.returncode != 0:
        raise edits.EditError(f"aapt2 failed on {apk}: {done.stderr.strip()[:200]}")
    return done.stdout.splitlines()


# The lines of the decoded manifest, without the parts that only the build tool decides (line numbers, the way a value is printed).
def manifest_lines(apk: str) -> List[str]:
    out = []
    for line in _aapt(apk, "xmltree", "--file", "AndroidManifest.xml"):
        line = _RAW_VALUE.sub(r"=\1", _LINE_NUMBER.sub("", line.rstrip()))
        out.append(line.replace(API_NAME_LONG, API_NAME_SHORT))
    return out


# The lines of the decoded resource table: every resource and the file or value it has, without the `PUBLIC` marks and without the `-v4` qualifier.
def resource_lines(apk: str) -> List[str]:
    return [line.rstrip().replace(_PUBLIC, "").replace(V4_QUALIFIER, "") for line in _aapt(apk, "resources")]


# The files of the APK as {name: (crc, size)}, without the signature files.
def file_table(apk: str) -> Dict[str, Tuple[int, int]]:
    with zipfile.ZipFile(apk) as z:
        return {i.filename: (i.CRC, i.file_size) for i in z.infolist() if not i.is_dir() and not SIGNATURE_FILES.match(i.filename)}


# The lines that differ between two lists of lines, as ("+", line) for a line only the built app has and ("-", line) for one only the original has.
def _line_changes(old: List[str], new: List[str]) -> Tuple[List[str], List[str]]:
    added, removed = [], []
    for line in unified_diff(old, new, n=0, lineterm=""):
        if line.startswith(("---", "+++", "@@")):
            continue
        (added if line[0] == "+" else removed).append(line[1:])
    return added, removed


# The differences between the original app `base` and the built app `built`, as the sections an edit file holds, with the package name of `base` renamed.
def differences(base: str, built: str, rename: Optional[Tuple[str, str]] = None) -> Dict[str, Section]:
    def renamed(lines: List[str]) -> List[str]:
        return [line.replace(rename[0], rename[1]) for line in lines] if rename else lines
    found = {name: Section() for name in SECTIONS}
    found["manifest"].added, found["manifest"].removed = _line_changes(renamed(manifest_lines(base)), manifest_lines(built))
    found["resources"].added, found["resources"].removed = _line_changes(renamed(resource_lines(base)), resource_lines(built))
    old, new = file_table(base), file_table(built)
    # A file that moved only by the `-v4` qualifier is the same file: it is compared under the name without the qualifier.
    new_names = {name.replace(V4_QUALIFIER, ""): name for name in new}
    found["files"].added = sorted(name for name in new if name not in old and name.replace(V4_QUALIFIER, "") not in old)
    found["files"].removed = sorted(name for name in old if name not in new and name not in new_names)
    found["files"].changed = sorted(name for name in old if (name in new and old[name] != new[name]) or (name in new_names and old[name] != new[new_names[name]]))
    return found


# The text of an edit file.
def render(patch: ApkDiff) -> str:
    out = [f"# {line}" if line else "#" for line in patch.comment]
    out += [f"patch: {patch.number}", f"title: {patch.title}"]
    if patch.targets != TARGETS:
        out.append("targets: " + " ".join(patch.targets))
    if patch.rename:
        out.append(f"rename: {patch.rename[0]} -> {patch.rename[1]}")
    for name in SECTIONS:
        section = patch.sections[name]
        if section.added or section.removed or section.changed:
            out.append(f"{name}:")
            out += [f"+ {line}" for line in section.added] + [f"- {line}" for line in section.removed] + [f"~ {line}" for line in section.changed]
    return "\n".join(out) + "\n"


# The edit file in `text`.
def parse(text: str) -> ApkDiff:
    patch = ApkDiff(0, "", [])
    current: Optional[Section] = None
    seen_patch = False
    for number, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        if raw.startswith("#"):
            if not seen_patch:
                patch.comment.append(raw[2:] if raw.startswith("# ") else raw[1:])
            continue
        if raw.startswith("patch:"):
            patch.number, seen_patch = int(raw[6:]), True
        elif raw.startswith("title:"):
            patch.title = raw[6:].strip()
        elif raw.startswith("targets:"):
            patch.targets = tuple(raw[8:].split())
            if not set(patch.targets) <= set(TARGETS):
                raise edits.EditError(f"line {number}: unknown client in {raw!r}")
        elif raw.startswith("rename:") and "->" in raw:
            old, _, new = raw[7:].partition("->")
            patch.rename = (old.strip(), new.strip())
        elif raw.rstrip().endswith(":") and raw.rstrip()[:-1] in SECTIONS:
            current = patch.sections[raw.rstrip()[:-1]]
        elif current is not None and raw[:2] in ("+ ", "- ", "~ "):
            {"+": current.added, "-": current.removed, "~": current.changed}[raw[0]].append(raw[2:])
        else:
            raise edits.EditError(f"line {number}: cannot read {raw!r}")
    if not seen_patch:
        raise edits.EditError("an edit file needs a `patch:` line")
    return patch


# The problems of the edit file `patch` against the real pair of apps: every difference found that the file does not list, and every one it lists that is not found.
# An empty list means the file describes the built app completely.
def check(patch: ApkDiff, base: str, built: str) -> List[str]:
    found = differences(base, built, patch.rename)
    problems = []
    for name in SECTIONS:
        for mark, mine, theirs in (("+", found[name].added, patch.sections[name].added), ("-", found[name].removed, patch.sections[name].removed),
                                   ("~", found[name].changed, patch.sections[name].changed)):
            problems += [f"{name}: {mark} {line!r} is a difference that the file does not list" for line in mine if line not in theirs]
            problems += [f"{name}: {mark} {line!r} is listed but the built app has no such difference" for line in theirs if line not in mine]
    return problems
