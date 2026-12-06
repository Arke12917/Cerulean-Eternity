# The edit file of one client patch (a `.luapatch` file), and how its edits change the decompiled Lua of a chunk.
# The file is plain text, so a reviewer reads what a patch does, and why, in one place. It is made of these lines.
#   `#` comment lines: what the patch does, why, and the root cause, as many as needed.
#   `patch: 143`: the number of the patch in the patch record.
#   `title: ...`: one line.
#   `pack: luagame`: the pack whose chunks it edits (luagame when left out).
#   `targets: global cn ios`: the clients it applies to (all three when left out).
#   `chunk: gamelogic/chapter/chapter_mgr.lua`: starts the edits of one chunk, and more `chunk:` blocks may follow.
#   `targets: cn`: inside a chunk block, narrows that block to these clients.
#   `@@ get_chapter_team_config`: starts a hunk, and the text after `@@` only tells the reader where it is.
#   ` unchanged line`: a hunk line starts with a space (unchanged), `-` (removed) or `+` (added).
#   `remove-chunk`: inside a chunk block instead of hunks, takes the chunk out of the pack.
#   `new-chunk`: inside a chunk block, adds a chunk the pack does not have; its one hunk is the chunk's whole source, every line `+`.
#   `strip-names`: inside a chunk block, decompiles the chunk without its debug information before the hunks are applied.
# A hunk is found in the decompiled source by its unchanged and removed lines, never by a line number.
# So one hunk fits the packs of all three clients, even when their line numbers differ.
# It must match in exactly one place, which is why it carries a few unchanged lines around the change.
# Only the changed lines and that context are in the file: the rest of the game's code stays in the player's own pack.
from dataclasses import dataclass, field
from typing import List, Optional, Tuple
import difflib
import re

# The clients a patch can apply to: the Global Android build, the CN Android build and the hybrid iOS build.
TARGETS = ("global", "cn", "ios")
# The pack a patch edits when its file does not say.
DEFAULT_PACK = "luagame"
# The line of a chunk block that takes the whole chunk out of the pack, in place of hunks.
REMOVE_CHUNK = "remove-chunk"
# The line of a chunk block that adds a chunk to the pack; its hunk is the new chunk's whole source, every line added.
NEW_CHUNK = "new-chunk"
# The line of a chunk block that says the chunk is decompiled without its debug information (local names) before its hunks are applied.
# The game's own chunk of some packs has no names, and a patched copy of it must read the same way each time it is decompiled.
STRIP_NAMES = "strip-names"
# The marks of a hunk line: unchanged, removed, added.
KEEP, DROP, ADD = " ", "-", "+"
# How many unchanged lines a made hunk starts with around its change.
DEFAULT_CONTEXT = 3
# The most unchanged lines a made hunk may grow to when a smaller one would match in more than one place.
MAX_CONTEXT = 40
# The most lines (old times new) that are diffed exactly by difflib in one piece; a bigger piece is cut at the anchors first.
# The exact diff takes time with the square of the lines, and the `}` lines of a data table repeat so often that a whole chunk takes hours.
EXACT_DIFF_CELLS = 4_000_000
# A line that starts a Lua function: `function name(` or `name = function(`. It gives a made hunk its label.
FUNCTION_LINE = re.compile(r"^\s*(?:local\s+)?function\s+([A-Za-z_][\w.:]*)|^\s*([A-Za-z_][\w.:]*)\s*=\s*function")


# Raised when an edit file is malformed or one of its hunks does not fit the source it is applied to.
class EditError(ValueError):
    pass


# One hunk: the lines of a change with their marks, and the label that says where it is.
@dataclass
class Hunk:
    # The text after `@@`, usually the name of the function the hunk is in.
    label: str
    # The lines as (mark, text) pairs; the mark is KEEP, DROP or ADD.
    lines: List[Tuple[str, str]] = field(default_factory=list)

    # The lines the hunk looks for in the source: the unchanged ones and the removed ones.
    def old_lines(self) -> List[str]:
        return [text for mark, text in self.lines if mark != ADD]

    # The lines that replace them: the unchanged ones and the added ones.
    def new_lines(self) -> List[str]:
        return [text for mark, text in self.lines if mark != DROP]


# The hunks that edit one chunk, for the clients it applies to.
@dataclass
class ChunkEdit:
    # The name of the chunk in the pack, a path such as `gamelogic/chapter/chapter_mgr.lua`.
    chunk: str
    # The clients this block applies to.
    targets: Tuple[str, ...]
    # Its hunks, applied in this order.
    hunks: List[Hunk] = field(default_factory=list)
    # True when the block takes the chunk out of the pack (it then has no hunks).
    remove: bool = False
    # True when the block adds a chunk the pack does not have (its one hunk then has only added lines, the chunk's whole source).
    new: bool = False
    # True when the chunk is decompiled without its debug information first, so the hunks name its locals the way the decompiler does.
    stripped: bool = False


# A whole edit file.
@dataclass
class PatchFile:
    # The number of the patch; patches are applied in this order, because each is written against the result of the one before.
    number: int
    # The one-line title.
    title: str
    # The pack whose chunks it edits.
    pack: str
    # The comment lines, without their `#`.
    comment: List[str] = field(default_factory=list)
    # The edits of its chunks.
    edits: List[ChunkEdit] = field(default_factory=list)


# The clients named on a `targets:` line, checked against TARGETS.
def _parse_targets(value: str, line_no: int) -> Tuple[str, ...]:
    names = tuple(value.split())
    unknown = [name for name in names if name not in TARGETS]
    if not names or unknown:
        raise EditError(f"line {line_no}: targets must be some of {', '.join(TARGETS)}, got {value!r}")
    return names


# Takes one `key: value` header line (they come before the first `chunk:`) into `fields`.
def _read_header_line(text: str, line_no: int, fields: dict) -> None:
    key, sep, value = text.partition(":")
    key = key.strip()
    if not sep or key not in ("patch", "title", "pack", "targets"):
        raise EditError(f"line {line_no}: expected patch:, title:, pack:, targets: or chunk:, got {text!r}")
    fields[key] = value.strip()


# The hunk line `raw` as a (mark, text) pair. A truly empty line inside a hunk is a blank unchanged line (editors strip a lone space).
def _hunk_line(raw: str, line_no: int) -> Tuple[str, str]:
    if raw == "":
        return KEEP, ""
    if raw[0] not in (KEEP, DROP, ADD):
        raise EditError(f"line {line_no}: a hunk line starts with a space, - or +, got {raw!r}")
    return raw[0], raw[1:]


# Removes the blank lines that only separated the hunk from what follows it, then keeps the hunk if it has any line.
def _close_hunk(block: Optional[ChunkEdit], hunk: Optional[Hunk]) -> None:
    if block is None or hunk is None:
        return
    while hunk.lines and hunk.lines[-1] == (KEEP, ""):
        hunk.lines.pop()
    if not hunk.lines:
        raise EditError(f"the hunk {hunk.label!r} of {block.chunk} has no lines")
    block.hunks.append(hunk)


# The edit file `text` as a PatchFile.
def parse(text: str) -> PatchFile:
    fields: dict = {}
    comment: List[str] = []
    blocks: List[ChunkEdit] = []
    block: Optional[ChunkEdit] = None
    hunk: Optional[Hunk] = None
    for line_no, raw in enumerate(text.split("\n"), 1):
        if hunk is not None and not raw.startswith(("@@", "chunk:", "targets:", "#")):
            hunk.lines.append(_hunk_line(raw, line_no))
        elif raw.startswith("#"):
            comment.append(raw[1:].strip())
        elif raw.startswith("@@"):
            _close_hunk(block, hunk)
            if block is None:
                raise EditError(f"line {line_no}: a hunk must come after a chunk: line")
            hunk = Hunk(raw[2:].strip())
        elif raw.startswith("chunk:"):
            _close_hunk(block, hunk)
            hunk = None
            block = ChunkEdit(raw[len("chunk:"):].strip(), ())
            blocks.append(block)
        elif block is not None and raw.strip() == REMOVE_CHUNK:
            _close_hunk(block, hunk)
            hunk = None
            block.remove = True
        elif block is not None and raw.strip() == NEW_CHUNK:
            _close_hunk(block, hunk)
            hunk = None
            block.new = True
        elif block is not None and raw.strip() == STRIP_NAMES:
            _close_hunk(block, hunk)
            hunk = None
            block.stripped = True
        elif block is not None and raw.startswith("targets:"):
            _close_hunk(block, hunk)
            hunk = None
            block.targets = _parse_targets(raw[len("targets:"):], line_no)
        elif raw.strip():
            _read_header_line(raw, line_no, fields)
    _close_hunk(block, hunk)
    return _build(fields, comment, blocks)


# The PatchFile of the header `fields`, the `comment` and the chunk `blocks`.
# A block without its own `targets:` takes the patch's.
def _build(fields: dict, comment: List[str], blocks: List[ChunkEdit]) -> PatchFile:
    if not fields.get("patch", "").isdigit():
        raise EditError("the file needs a `patch: <number>` line")
    patch_targets = _parse_targets(fields["targets"], 0) if "targets" in fields else TARGETS
    for block in blocks:
        block.targets = block.targets or patch_targets
        if block.remove == bool(block.hunks):
            raise EditError(f"the chunk block {block.chunk!r} needs either hunks or `{REMOVE_CHUNK}`, and not both")
        if block.new and (len(block.hunks) != 1 or any(mark != ADD for mark, _ in block.hunks[0].lines)):
            raise EditError(f"the chunk block {block.chunk!r} adds a chunk, so it needs one hunk of added lines only")
        if block.new and block.stripped:
            raise EditError(f"the chunk block {block.chunk!r} adds a chunk, so there is nothing to decompile without names")
    return PatchFile(int(fields["patch"]), fields.get("title", ""), fields.get("pack", DEFAULT_PACK), comment, blocks)


# The edit file text of `patch`: the inverse of parse.
def render(patch: PatchFile) -> str:
    out = [f"# {line}".rstrip() for line in patch.comment]
    out += [f"patch: {patch.number}", f"title: {patch.title}"]
    if patch.pack != DEFAULT_PACK:
        out.append(f"pack: {patch.pack}")
    for block in patch.edits:
        out.append(f"chunk: {block.chunk}")
        if block.targets != TARGETS:
            out.append("targets: " + " ".join(block.targets))
        if block.remove:
            out.append(REMOVE_CHUNK)
        if block.new:
            out.append(NEW_CHUNK)
        if block.stripped:
            out.append(STRIP_NAMES)
        for hunk in block.hunks:
            out.append(f"@@ {hunk.label}".rstrip())
            out += [mark + text for mark, text in hunk.lines]
    return "\n".join(out) + "\n"


# True when the block applies to the client `target`.
def applies_to(edit: ChunkEdit, target: str) -> bool:
    return target in edit.targets


# The places in `lines` where the `old` block of lines starts. Trailing white space does not count, indentation does.
def _find(lines: List[str], old: List[str]) -> List[int]:
    wanted = [text.rstrip() for text in old]
    first = wanted[0]
    return [i for i in range(len(lines) - len(old) + 1)
            if lines[i].rstrip() == first and [text.rstrip() for text in lines[i:i + len(old)]] == wanted]


# `lines` with the one hunk applied; it must match in exactly one place.
def _apply_hunk(lines: List[str], hunk: Hunk) -> List[str]:
    old = hunk.old_lines()
    if not old:
        raise EditError(f"the hunk {hunk.label!r} has no unchanged or removed line, so it cannot be placed")
    found = _find(lines, old)
    if len(found) != 1:
        where = "nowhere" if not found else f"in {len(found)} places"
        raise EditError(f"the hunk {hunk.label!r} matches {where} (it starts with {old[0].strip()!r}): "
                        "the source is not the one it was written against, or it needs more unchanged lines")
    start = found[0]
    return lines[:start] + hunk.new_lines() + lines[start + len(old):]


# `source` with the `hunks` applied in order, each to the result of the one before.
def apply_hunks(source: str, hunks: List[Hunk]) -> str:
    lines = source.split("\n")
    for hunk in hunks:
        lines = _apply_hunk(lines, hunk)
    return "\n".join(lines)


# `source` with each fix hunk applied where it matches; a hunk that matches nowhere is skipped.
# A fix repairs a place where the decompiler writes wrong Lua, and a later patch may have rewritten that place so the fault is gone.
# A fix that matches in more than one place cannot be told apart, so that is an error.
def apply_fixes(source: str, hunks: List[Hunk]) -> str:
    lines = source.split("\n")
    for hunk in hunks:
        found = _find(lines, hunk.old_lines())
        if len(found) > 1:
            raise EditError(f"the fix {hunk.label!r} matches in {len(found)} places (it starts with {hunk.old_lines()[0].strip()!r})")
        if found:
            lines = _apply_hunk(lines, hunk)
    return "\n".join(lines)


# For each line of `lines`, the name of the function it is in: the nearest function line at or above it, or an empty label.
# It is made once for all lines, because looking up each hunk's label by walking up the file takes a very long time on a big data table.
def _labels(lines: List[str]) -> List[str]:
    out: List[str] = []
    current = ""
    for line in lines:
        match = FUNCTION_LINE.match(line)
        if match:
            current = match.group(1) or match.group(2)
        out.append(current)
    return out


# One step of a diff, as difflib writes it: the kind (`equal` or a change) and the line ranges it covers in the old and the new lines.
Opcode = Tuple[str, int, int, int, int]


# The longest run of lines that appear once in both lists and keep their order (the anchors of a patience diff), as (old, new) positions.
# A line that is unique on both sides and found in the same order can only be the same line, so the diff is fixed there.
def _anchors(old: List[str], new: List[str], i1: int, i2: int, j1: int, j2: int) -> List[Tuple[int, int]]:
    count_old: dict = {}
    for i in range(i1, i2):
        count_old[old[i]] = count_old.get(old[i], 0) + 1
    count_new: dict = {}
    where_new: dict = {}
    for j in range(j1, j2):
        count_new[new[j]] = count_new.get(new[j], 0) + 1
        where_new[new[j]] = j
    pairs = [(i, where_new[old[i]]) for i in range(i1, i2) if count_old[old[i]] == 1 and count_new.get(old[i]) == 1]
    # The longest increasing run of new positions, by the usual patience sort.
    tails: List[int] = []
    tail_pair: List[int] = []
    previous = [-1] * len(pairs)
    for index, (_i, j) in enumerate(pairs):
        low, high = 0, len(tails)
        while low < high:
            middle = (low + high) // 2
            if tails[middle] < j:
                low = middle + 1
            else:
                high = middle
        if low > 0:
            previous[index] = tail_pair[low - 1]
        if low == len(tails):
            tails.append(j)
            tail_pair.append(index)
        else:
            tails[low] = j
            tail_pair[low] = index
    chain: List[Tuple[int, int]] = []
    index = tail_pair[-1] if tail_pair else -1
    while index >= 0:
        chain.append(pairs[index])
        index = previous[index]
    return chain[::-1]


# Appends to `out` the steps that turn old[i1:i2] into new[j1:j2].
# The lines both ends share are skipped, the middle is cut at the anchors, and what is left between two anchors is diffed by difflib.
def _diff_region(old: List[str], new: List[str], i1: int, i2: int, j1: int, j2: int, out: List[Opcode]) -> None:
    start_i, start_j = i1, j1
    while i1 < i2 and j1 < j2 and old[i1] == new[j1]:
        i1 += 1
        j1 += 1
    if i1 > start_i:
        out.append(("equal", start_i, i1, start_j, j1))
    end_i, end_j = i2, j2
    while i1 < i2 and j1 < j2 and old[i2 - 1] == new[j2 - 1]:
        i2 -= 1
        j2 -= 1
    if i1 < i2 or j1 < j2:
        if (i2 - i1) * (j2 - j1) <= EXACT_DIFF_CELLS:
            matcher = difflib.SequenceMatcher(None, old[i1:i2], new[j1:j2], autojunk=False)
            out += [(tag, i1 + a1, i1 + a2, j1 + b1, j1 + b2) for tag, a1, a2, b1, b2 in matcher.get_opcodes()]
        else:
            anchors = _anchors(old, new, i1, i2, j1, j2)
            if not anchors:
                out.append(("replace", i1, i2, j1, j2))
            position_i, position_j = i1, j1
            for anchor_i, anchor_j in anchors:
                _diff_region(old, new, position_i, anchor_i, position_j, anchor_j, out)
                out.append(("equal", anchor_i, anchor_i + 1, anchor_j, anchor_j + 1))
                position_i, position_j = anchor_i + 1, anchor_j + 1
            if anchors:
                _diff_region(old, new, position_i, i2, position_j, j2, out)
    if i2 < end_i:
        out.append(("equal", i2, end_i, j2, end_j))


# The steps that turn `old` into `new`, with neighbours of the same kind joined, so the groups below see long runs.
def _opcodes(old: List[str], new: List[str]) -> List[Opcode]:
    raw: List[Opcode] = []
    _diff_region(old, new, 0, len(old), 0, len(new), raw)
    joined: List[Opcode] = []
    for tag, i1, i2, j1, j2 in raw:
        if i1 == i2 and j1 == j2:
            continue
        if joined and (joined[-1][0] == "equal") == (tag == "equal"):
            joined[-1] = (tag if tag == "equal" else "replace", joined[-1][1], i2, joined[-1][3], j2)
        else:
            joined.append((tag, i1, i2, j1, j2))
    return joined


# The steps cut into groups of changes with `context` unchanged lines around each (the same rule as difflib's get_grouped_opcodes).
def _grouped(codes: List[Opcode], context: int) -> List[List[Opcode]]:
    codes = list(codes) or [("equal", 0, 1, 0, 1)]
    if codes[0][0] == "equal":
        tag, i1, i2, j1, j2 = codes[0]
        codes[0] = (tag, max(i1, i2 - context), i2, max(j1, j2 - context), j2)
    if codes[-1][0] == "equal":
        tag, i1, i2, j1, j2 = codes[-1]
        codes[-1] = (tag, i1, min(i2, i1 + context), j1, min(j2, j1 + context))
    groups: List[List[Opcode]] = []
    group: List[Opcode] = []
    for tag, i1, i2, j1, j2 in codes:
        if tag == "equal" and i2 - i1 > 2 * context:
            group.append((tag, i1, min(i2, i1 + context), j1, min(j2, j1 + context)))
            groups.append(group)
            group = []
            i1, j1 = max(i1, i2 - context), max(j1, j2 - context)
        group.append((tag, i1, i2, j1, j2))
    if group and not (len(group) == 1 and group[0][0] == "equal"):
        groups.append(group)
    return groups


# The hunks of the groups of changes in `codes` (from _opcodes) between `old_lines` and `new_lines`, each with `context` unchanged lines around it.
# The steps are found once by the caller, because finding them is the slow part and the same for every `context`.
def _hunks_with_context(codes: List[Opcode], old_lines: List[str], new_lines: List[str], labels: List[str], context: int) -> List[Hunk]:
    hunks: List[Hunk] = []
    for group in _grouped(codes, context):
        hunk = Hunk(labels[min(group[0][1] + context, len(labels) - 1)] if labels else "")
        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                hunk.lines += [(KEEP, text) for text in old_lines[i1:i2]]
                continue
            hunk.lines += [(DROP, text) for text in old_lines[i1:i2]]
            hunk.lines += [(ADD, text) for text in new_lines[j1:j2]]
        hunks.append(hunk)
    return hunks


# The hunks that turn `old_source` into `new_source`, with as few unchanged lines as still make every hunk match in one place.
# It proves that by applying them, so what it returns always reproduces `new_source`.
def make_hunks(old_source: str, new_source: str) -> List[Hunk]:
    old_lines, new_lines = old_source.split("\n"), new_source.split("\n")
    codes = _opcodes(old_lines, new_lines)
    labels = _labels(old_lines)
    for context in range(DEFAULT_CONTEXT, MAX_CONTEXT + 1):
        hunks = _hunks_with_context(codes, old_lines, new_lines, labels, context)
        try:
            if apply_hunks(old_source, hunks) == new_source:
                return hunks
        except EditError:
            continue
    raise EditError(f"no set of hunks with up to {MAX_CONTEXT} unchanged lines places every change in one place")
