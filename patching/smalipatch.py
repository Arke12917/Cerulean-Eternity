# Edit files for the Java code of the Android app (the classes in its .dex files), as smali: the readable form of Dalvik code.
# A patch replaces the whole body of one method, or puts lines into a method after one of its instructions (`insert`). The method's `.method` line names it exactly (modifiers, name, parameter types, return type),
# so a patch can never land in another overload, and a method that is not there stops the patch.
#
# The file is a list of blocks:
#   # comment lines (what the patch does and why)
#   patch: <number>
#   title: <one line>
#   dex: classes4.dex                 the dex file inside the APK
#   targets: global                   (optional, default all three)
#   class: Lcom/wellbia/xigncode/XigncodeClient;
#   method: .method public initialize(Landroid/app/Activity;)I
#       .registers 2                  the new body, one line each, until the line `end`
#       const/4 v0, 0x0
#       return v0
#   end
#   class: Lcom/hive/HiveUnityPlayerActivity;
#   insert: .method protected onCreate(Landroid/os/Bundle;)V @@ invoke-super {p0, p1}, Lcom/unity3d/player/UnityPlayerActivity;->onCreate(Landroid/os/Bundle;)V
#       invoke-static {p0}, Lcom/beacon/picker/BBPicker;->start(Landroid/app/Activity;)V
#   end
# An `insert` puts its lines after the one instruction written after ` @@ ` (it must be in the method exactly once); the rest of the method is untouched.
# The apply step needs `baksmali` and `smali` (the smali project's tools) on the path: it disassembles the dex, replaces the methods, and assembles it again.
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
import os
import shutil
import subprocess
import tempfile

from patching import edits

# The ending of an edit file for smali.
EXTENSION = ".smalipatch"
# The clients, as in the Lua edit files.
TARGETS = edits.TARGETS


# One method edit: the class, the `.method` line, and the lines of the new body.
# `after` is empty for a replacement of the whole body, else the instruction the lines are put after.
@dataclass
class MethodEdit:
    cls: str
    header: str
    body: List[str] = field(default_factory=list)
    after: str = ""


# The edits of one dex file, for the clients in `targets`.
@dataclass
class DexEdit:
    dex: str
    targets: Tuple[str, ...]
    methods: List[MethodEdit] = field(default_factory=list)


# One edit file: its number, title and comment, and the dex files it changes.
@dataclass
class SmaliPatch:
    number: int
    title: str
    comment: List[str]
    dexes: List[DexEdit] = field(default_factory=list)


# The text of an edit file.
def render(patch: SmaliPatch) -> str:
    out = [f"# {line}" if line else "#" for line in patch.comment]
    out += [f"patch: {patch.number}", f"title: {patch.title}"]
    for dex in patch.dexes:
        out.append(f"dex: {dex.dex}")
        if dex.targets != TARGETS:
            out.append("targets: " + " ".join(dex.targets))
        for method in dex.methods:
            out += [f"class: {method.cls}", f"insert: {method.header} @@ {method.after}" if method.after else f"method: {method.header}"]
            out += [f"    {line}" if line else "" for line in method.body]
            out.append("end")
    return "\n".join(out) + "\n"


# The edit file in `text`.
def parse(text: str) -> SmaliPatch:
    patch = SmaliPatch(0, "", [])
    dex: Optional[DexEdit] = None
    current: Optional[MethodEdit] = None
    cls = ""
    seen_patch = False
    for number, raw in enumerate(text.split("\n"), 1):
        if current is not None:
            if raw.strip() == "end":
                while current.body and not current.body[-1]:
                    current.body.pop()
                current = None
            else:
                current.body.append(raw[4:] if raw.startswith("    ") else raw.strip())
            continue
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            if not seen_patch:
                patch.comment.append(line[2:] if line.startswith("# ") else line[1:])
        elif line.startswith("patch:"):
            patch.number, seen_patch = int(line[6:]), True
        elif line.startswith("title:"):
            patch.title = line[6:].strip()
        elif line.startswith("dex:"):
            dex = DexEdit(line[4:].strip(), TARGETS)
            patch.dexes.append(dex)
        elif line.startswith("targets:") and dex is not None:
            dex.targets = tuple(line[8:].split())
            if not set(dex.targets) <= set(TARGETS):
                raise edits.EditError(f"line {number}: unknown client in {line!r}")
        elif line.startswith("class:"):
            cls = line[6:].strip()
        elif line.startswith("method:") and dex is not None and cls:
            current = MethodEdit(cls, line[7:].strip())
            dex.methods.append(current)
        elif line.startswith("insert:") and dex is not None and cls and " @@ " in line:
            header, _, after = line[7:].strip().partition(" @@ ")
            current = MethodEdit(cls, header.strip(), [], after.strip())
            dex.methods.append(current)
        else:
            raise edits.EditError(f"line {number}: cannot read {raw!r}")
    if current is not None:
        raise edits.EditError("a method body is not closed by `end`")
    if not seen_patch or not patch.dexes:
        raise edits.EditError("an edit file needs a `patch:` line and a `dex:` block")
    return patch


# The path of the smali file of the class `cls` (written `Lpkg/Name;`) in the disassembled tree `root`.
def class_file(root: str, cls: str) -> str:
    if not (cls.startswith("L") and cls.endswith(";")):
        raise edits.EditError(f"the class {cls!r} is not written as Lpackage/Name;")
    return os.path.join(root, *cls[1:-1].split("/")) + ".smali"


# The text of a smali file with the method replaced, or with the lines put in after one instruction. The method is found by its exact `.method` line.
def replace_method(source: str, edit: MethodEdit) -> str:
    lines = source.split("\n")
    starts = [i for i, line in enumerate(lines) if line.strip() == edit.header]
    if len(starts) != 1:
        raise edits.EditError(f"{edit.cls}: the method {edit.header!r} is found {len(starts)} times, it must be found once")
    start = starts[0]
    end = next((i for i in range(start, len(lines)) if lines[i].strip() == ".end method"), None)
    if end is None:
        raise edits.EditError(f"{edit.cls}: the method {edit.header!r} has no `.end method`")
    body = [f"    {line}" if line else "" for line in edit.body]
    if edit.after:
        spots = [i for i in range(start, end) if lines[i].strip() == edit.after]
        if len(spots) != 1:
            raise edits.EditError(f"{edit.cls}: the instruction {edit.after!r} is found {len(spots)} times in the method, it must be found once")
        return "\n".join(lines[:spots[0] + 1] + [""] + body + lines[spots[0] + 1:])
    return "\n".join(lines[:start + 1] + body + lines[end:])


# Applies the method replacements of `edit` to the disassembled tree `root`.
def apply_tree(root: str, edit: DexEdit) -> int:
    for method in edit.methods:
        path = class_file(root, method.cls)
        if not os.path.isfile(path):
            raise edits.EditError(f"the dex has no class {method.cls}")
        with open(path, "r", encoding="utf-8", newline="") as handle:
            source = handle.read()
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(replace_method(source, method))
    return len(edit.methods)


# Runs a command and stops with its message when it fails.
def _run(command: List[str]) -> None:
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise edits.EditError(f"{command[0]} failed: {(result.stdout + result.stderr).strip()[-400:]}")


# The dex file `source` with the edits applied, written to `destination`: disassemble, replace the methods, assemble.
def apply_dex(source: str, destination: str, edit: DexEdit, api: Optional[int] = None) -> int:
    work = tempfile.mkdtemp(prefix="smalipatch")
    try:
        tree = os.path.join(work, "smali")
        _run(["baksmali", "disassemble", source, "-o", tree] + (["-a", str(api)] if api else []))
        count = apply_tree(tree, edit)
        _run(["smali", "assemble", tree, "-o", destination] + (["-a", str(api)] if api else []))
        return count
    finally:
        shutil.rmtree(work, ignore_errors=True)


# The smali text of the class files of two disassembled trees that are not the same: a dictionary from the class path to the pair of texts.
def differing_classes(first: str, second: str) -> Dict[str, Tuple[str, str]]:
    found: Dict[str, Tuple[str, str]] = {}
    for folder, _, files in os.walk(first):
        for name in files:
            relative = os.path.relpath(os.path.join(folder, name), first)
            other = os.path.join(second, relative)
            with open(os.path.join(folder, name), "r", encoding="utf-8", newline="") as handle:
                a = handle.read()
            b = None
            if os.path.isfile(other):
                with open(other, "r", encoding="utf-8", newline="") as handle:
                    b = handle.read()
            if a != b:
                found[relative] = (a, b or "")
    return found


# The body text of the method of `source` whose `.method` line is `header` (the lines between the header and `.end method`), without line numbers and blank lines,
# or None when it is not there.
def method_text(source: str, header: str) -> Optional[List[str]]:
    lines = source.split("\n")
    for i, line in enumerate(lines):
        if line.strip() == header:
            end = next((j for j in range(i, len(lines)) if lines[j].strip() == ".end method"), len(lines))
            return [x.strip() for x in lines[i + 1:end] if x.strip() and not x.strip().startswith((".line", ".prologue"))]
    return None
