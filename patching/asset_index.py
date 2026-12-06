# The two asset index tables of the luaconfig pack, as row edits instead of edit files of source.
#   BundleRef/assettobundle.lua: the path of an asset -> the bundle file that holds it.
#   BundleRef/bundle_deps.lua: a bundle file -> the bundle files it needs loaded with it, in order.
# What a client's build changes in them is a few thousand rows out of tens of thousands. Written as source edits that would be hundreds of
# thousands of lines, because a table that was compiled without its debug information decompiles to one assignment per step.
# So a client's changes are kept as a file of rows, `asset_index_<client>.luaindex` in the patch folder:
#   # comment lines
#   chunk: BundleRef/assettobundle.lua
#   - <key> => <value the row has now>
#   + <key> => <value the row gets>
# A row that changes has a `-` line and then a `+` line. `apply` reads the table, applies the rows, and writes the table out again as source.
# The result is checked by value (`compare`), not by instructions: the two builds of a table differ in their instructions, never in their rows.
from typing import Dict, List, Tuple
import os

from patching import edits
from patching.toolchain import Tools

# The chunks that are index tables, and how each one's value is read: "text" is one bundle file, "list" is several, joined by commas.
INDEX_CHUNKS = {"BundleRef/assettobundle.lua": "text", "BundleRef/bundle_deps.lua": "list"}
# What stands between a row's key and its value in a file of rows.
SEPARATOR = " => "
# The name of a client's file of rows in the patch folder (the client is put in place of {}) and its ending.
FILE_NAME = "asset_index_{}.luaindex"
# The marks of a row line: the row is taken away, or put in.
REMOVE, ADD = "-", "+"

Rows = Dict[str, str]
# One line of a file of rows: the mark, the key and the value.
Line = Tuple[str, str, str]


# The path of the file of rows of the client `target` in the patch folder `folder`.
def delta_path(folder: str, target: str) -> str:
    return os.path.join(folder, FILE_NAME.format(target))


# The rows of the index chunk `bytecode` as a dictionary from key to value.
def read_rows(tools: Tools, bytecode: bytes) -> Rows:
    return dict(tools.table_rows(bytecode))


# The lines that turn the rows `old` into the rows `new`, sorted by key, a changed row as its `-` line and then its `+` line.
def make_lines(old: Rows, new: Rows) -> List[Line]:
    lines: List[Line] = []
    for key in sorted(set(old) | set(new)):
        if old.get(key) == new.get(key):
            continue
        if key in old:
            lines.append((REMOVE, key, old[key]))
        if key in new:
            lines.append((ADD, key, new[key]))
    return lines


# The text of a file of rows: a comment, then each chunk's lines. `blocks` maps a chunk name to its lines; a chunk with none is left out.
def render(comment: List[str], blocks: Dict[str, List[Line]]) -> str:
    out = [f"# {line}" if line else "#" for line in comment]
    for chunk in sorted(blocks):
        if blocks[chunk]:
            out.append(f"chunk: {chunk}")
            out += [f"{mark} {key}{SEPARATOR}{value}" for mark, key, value in blocks[chunk]]
    return "\n".join(out) + "\n"


# The lines of each chunk in the text of a file of rows.
def parse(text: str) -> Dict[str, List[Line]]:
    blocks: Dict[str, List[Line]] = {}
    chunk = None
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("chunk:"):
            chunk = line[len("chunk:"):].strip()
            if chunk not in INDEX_CHUNKS:
                raise edits.EditError(f"line {number}: {chunk!r} is not an index chunk")
            blocks.setdefault(chunk, [])
        elif line[0] in (REMOVE, ADD) and chunk is not None and SEPARATOR in line:
            key, _, value = line[2:].partition(SEPARATOR)
            blocks[chunk].append((line[0], key, value))
        else:
            raise edits.EditError(f"line {number}: cannot read {raw!r}")
    return blocks


# The rows `rows` with the lines applied: a `-` line must match the row as it is, and a `+` line must not find the row there.
def apply_lines(rows: Rows, lines: List[Line], chunk: str) -> Rows:
    result = dict(rows)
    for mark, key, value in lines:
        if mark == REMOVE:
            if result.get(key) != value:
                raise edits.EditError(f"{chunk}: row {key!r} is {result.get(key)!r}, the file expects {value!r}")
            del result[key]
        else:
            if key in result:
                raise edits.EditError(f"{chunk}: row {key!r} already exists")
            result[key] = value
    return result


# A text as a Lua string literal.
def _quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


# The Lua source of the table `rows` of the chunk `chunk`, sorted by key, which returns it.
def render_source(rows: Rows, chunk: str) -> str:
    out = ["return {"]
    for key in sorted(rows):
        if INDEX_CHUNKS[chunk] == "list":
            items = [item for item in rows[key].split(",") if item]
            out.append(f"  [{_quote(key)}] = {{" + ", ".join(_quote(item) for item in items) + "},")
        else:
            out.append(f"  [{_quote(key)}] = {_quote(rows[key])},")
    out.append("}")
    return "\n".join(out) + "\n"


# `chunks` (the pack's chunks as a list of (name, bytecode)) with each index chunk that the file of rows changes written out again.
def apply_file(chunks: List[Tuple[str, bytes]], text: str, tools: Tools) -> List[Tuple[str, bytes]]:
    blocks = parse(text)
    result = []
    for name, body in chunks:
        if blocks.get(name):
            rows = apply_lines(read_rows(tools, body), blocks[name], name)
            body = tools.compile(render_source(rows, name), name)
        result.append((name, body))
    missing = [name for name in blocks if name not in {n for n, _ in chunks}]
    if missing:
        raise edits.EditError(f"the pack has no chunk {missing[0]!r}")
    return result


# The file of rows that turns the index chunks of the pack `old` into those of `new` (both as lists of (name, bytecode)).
def make_file(old: List[Tuple[str, bytes]], new: List[Tuple[str, bytes]], tools: Tools, comment: List[str]) -> str:
    old_by_name, new_by_name = dict(old), dict(new)
    blocks = {}
    for name in INDEX_CHUNKS:
        if name in old_by_name and name in new_by_name:
            blocks[name] = make_lines(read_rows(tools, old_by_name[name]), read_rows(tools, new_by_name[name]))
    return render(comment, blocks)
