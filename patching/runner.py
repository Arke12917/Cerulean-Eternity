# Applies a folder of edit files to a pack's chunks, one patch at a time, in the order of their numbers.
# Each patch was written against the decompiled source of the chunk as the patches before it left it.
# So the runner decompiles the CURRENT chunk for every patch, applies the hunks, and compiles.
# It keeps the new bytecode for the next patch.
# That compile and decompile between patches is what the patch record calls the round trip.
# A chunk that has been compiled stripped decompiles with different local names than the original.
# Later patches use those names.
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
import hashlib
import os

from patching import edits, verify
from patching.toolchain import Tools

# The ending of an edit file.
EXTENSION = ".luapatch"
# The file in a patch folder that holds the decompiler fixes: edits to the decompiled source that every patch is written against.
# It is an edit file with `patch: 0`, and its blocks name the chunks whose decompile is wrong Lua.
FIXES_FILE = "decompiler_fixes.luafix"
# The chunks of a pack in order, as (name, bytes) pairs (installer/packfile.py).
Chunks = List[Tuple[str, bytes]]
# The decompiler fixes, as the hunks of each chunk that has any.
Fixes = Dict[str, List[edits.Hunk]]


# What one block of one patch did to one chunk.
@dataclass
class Applied:
    # The number of the patch.
    patch: int
    # The name of the chunk.
    chunk: str
    # How many hunks it applied.
    hunks: int
    # What the comparison of the chunk's listings before and after found; None when the patch removed the chunk.
    isolation: Optional[verify.Isolation]
    # The md5 of the new chunk, upper case: the value the patch record keeps to prove a rebuild.
    md5: str


# The edit files in `folder`, parsed and sorted by patch number. A repeated number or an unreadable file raises an EditError.
def load_folder(folder: str) -> List[edits.PatchFile]:
    patches: Dict[int, edits.PatchFile] = {}
    for name in sorted(os.listdir(folder)):
        if not name.endswith(EXTENSION):
            continue
        with open(os.path.join(folder, name), "r", encoding="utf-8") as handle:
            try:
                patch = edits.parse(handle.read())
            except edits.EditError as error:
                raise edits.EditError(f"{name}: {error}") from error
        if patch.number in patches:
            raise edits.EditError(f"{name}: the patch number {patch.number} is used twice")
        patches[patch.number] = patch
    return [patches[number] for number in sorted(patches)]


# The decompiler fixes in `folder`, by chunk name; none when the folder has no fixes file.
# unluac writes Lua that does not compile for a few functions (it drops the `end` of an `if`, for one).
# A fix rewrites such a place so the source compiles, and it keeps the same code as the game's own function.
def load_fixes(folder: str) -> Fixes:
    path = os.path.join(folder, FIXES_FILE)
    if not os.path.isfile(path):
        return {}
    with open(path, "r", encoding="utf-8") as handle:
        try:
            parsed = edits.parse(handle.read())
        except edits.EditError as error:
            raise edits.EditError(f"{FIXES_FILE}: {error}") from error
    fixes: Fixes = {}
    for block in parsed.edits:
        fixes.setdefault(block.chunk, []).extend(block.hunks)
    return fixes


# The Lua source of the chunk `body` named `chunk`, with its decompiler fixes applied.
# Every patch is written against this text, and so is every edit file `make` writes.
def decompile(tools: Tools, body: bytes, chunk: str, fixes: Fixes) -> str:
    source = tools.decompile(body)
    return edits.apply_fixes(source, fixes[chunk]) if chunk in fixes else source


# The chunk named `name` and its position in `chunks`; a patch for a chunk the pack does not have raises an EditError.
def _locate(chunks: Chunks, name: str, patch: int) -> int:
    for position, (chunk_name, _body) in enumerate(chunks):
        if chunk_name == name:
            return position
    raise edits.EditError(f"patch {patch}: the pack has no chunk {name!r}")


# Applies one block to the chunk it names and returns the new bytecode with what happened.
def _apply_block(body: bytes, patch: edits.PatchFile, block: edits.ChunkEdit, tools: Tools, fixes: Fixes) -> Tuple[bytes, Applied]:
    # A block that says `strip-names` reads the chunk without its debug information, so its locals have the decompiler's own names.
    source = decompile(tools, tools.strip(body) if block.stripped else body, block.chunk, fixes)
    try:
        edited = edits.apply_hunks(source, block.hunks)
    except edits.EditError as error:
        raise edits.EditError(f"patch {patch.number}, chunk {block.chunk}: {error}") from error
    base = tools.compile(source, block.chunk)
    # Only the functions the edit changed are taken from the new compile; every other function keeps the game's own bytes.
    new_body = tools.keep_original(body, base, tools.compile(edited, block.chunk))
    # Both listings are stripped first, because line numbers and names would otherwise differ in every function after the edit.
    isolation = verify.compare(tools.listing(tools.strip(body)), tools.listing(tools.strip(new_body)))
    return new_body, Applied(patch.number, block.chunk, len(block.hunks), isolation, hashlib.md5(new_body).hexdigest().upper())


# `chunks` after every patch of the pack `pack` that applies to the client `target`, with a record of each step.
# `patches` must already be in the order they are applied (load_folder sorts them).
# `fixes` repair the decompile of the chunks they name before each patch is applied (load_fixes reads them).
def apply_patches(chunks: Chunks, patches: List[edits.PatchFile], target: str, pack: str, tools: Tools,
                  fixes: Optional[Fixes] = None) -> Tuple[Chunks, List[Applied]]:
    current = list(chunks)
    fixes = fixes or {}
    done: List[Applied] = []
    for patch in patches:
        if patch.pack != pack:
            continue
        for block in patch.edits:
            if not edits.applies_to(block, target):
                continue
            if block.new:
                if any(name == block.chunk for name, _body in current):
                    raise edits.EditError(f"patch {patch.number}: the pack already has a chunk {block.chunk!r}")
                text = "\n".join(text for _mark, text in block.hunks[0].lines)
                body = tools.compile(text, block.chunk)
                current.append((block.chunk, body))
                done.append(Applied(patch.number, block.chunk, 1, None, hashlib.md5(body).hexdigest().upper()))
                continue
            position = _locate(current, block.chunk, patch.number)
            if block.remove:
                del current[position]
                done.append(Applied(patch.number, block.chunk, 0, None, ""))
                continue
            new_body, record = _apply_block(current[position][1], patch, block, tools, fixes)
            current[position] = (block.chunk, new_body)
            done.append(record)
    return current, done
