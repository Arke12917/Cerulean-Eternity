# Edit files for AssetBundles: the changes a patch makes to the objects inside one bundle, written as text.
# A bundle holds objects (a MonoBehaviour's fields, a TextAsset's text, textures, meshes). Two kinds can be written as readable text:
#   a field edit of an object that UnityPy can read as a tree (a MonoBehaviour, a prefab's components, the resource map), as `set`, `add` and `del` lines on a path;
#   a text edit of a TextAsset (a language table, a story table), as hunks of lines, in the same form as the Lua edit files.
# A texture, a mesh or a sound cannot be written as text; the installer ships those as data.
#
# The file is a list of blocks:
#   # comment lines (what the patch does and why)
#   patch: <number>
#   title: <one line>
#   targets: global cn ios            (optional, default all three)
#   bundle: <name of the bundle file>
#   object: <path id> <type> <name>    starts the edits of one object
#   = <path> => <json>                 sets a field (or a list item) to the value
#   + <path> => <json>                 puts a new item in a list at that index (or a new key into a dictionary)
#   - <path>                           takes an item out of a list or a key out of a dictionary
#   @@ label                           starts a text hunk (for a TextAsset); its lines start with space, - or +, like a Lua edit file
# A TextAsset can also be named by its path in the bundle's container (assets/lua/xls/.../x.txt), which does not depend on the numbering of the objects:
#   text-edit: <container path>        edits the text of a TextAsset the bundle has
#   text-take: <container path>        replaces the text of a TextAsset the bundle has with the donor bundle's text of that path, then edits it
#   text-copy: <container path>        adds a TextAsset whose text is the donor bundle's text of that path, edited
#   text-add: <container path> => "<json string>"   adds a TextAsset whose whole text is in the file (only for text that is our own)
# The first three are followed by `base: <sha256 of the text they start from>` and then the edit, as a list of line counts and new lines:
#   =<n>   keep the next n lines of the base text      -<n>   leave out the next n lines      +<text>   put this line in
# Nothing of the base text is quoted, only the lines that are new, so the file holds no text of the game: the player's own files supply it, and the hash says they are the right ones.
# The donor is the player's own copy of another build of the game (for the Global patches, the CN bundle).
# An added TextAsset is entered in the bundle's container and its preload table, the way the game's own tools do.
# A path is dotted names and list indexes: ResMap[8761].first, m_Texts[0].
# The edits of an object are applied in order, so a later path sees the list as the earlier edits left it.
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
import copy
import difflib
import hashlib
import json
import re

from patching import edits

# The ending of an edit file for bundles.
EXTENSION = ".abpatch"
# The clients, as in the Lua edit files.
TARGETS = edits.TARGETS
# What a path step looks like: a name, or a list index.
_STEP = re.compile(r"([^.\[\]]+)|\[(\d+)\]")


# One field edit: the operation (`=`, `+` or `-`), the path and the value (None for a `-`).
@dataclass
class FieldOp:
    mark: str
    path: str
    value: Any = None


# The edits of one object of a bundle: which object, and either field edits or text hunks.
@dataclass
class ObjectEdit:
    path_id: int
    type: str
    name: str
    ops: List[FieldOp] = field(default_factory=list)
    hunks: List[edits.Hunk] = field(default_factory=list)


# The edit of one TextAsset named by its container path: `mode` is "edit" (it exists), "take" (it exists, and gets the donor's text first), "copy" (a new one from the donor)
# or "add" (a new one with `text`). `base` is the sha256 of the text the delta starts from, and `delta` the line operations (mark `=`, `-` with a count, or `+` with a line).
@dataclass
class TextEdit:
    path: str
    mode: str
    text: str = ""
    base: str = ""
    delta: List[Tuple[str, Any]] = field(default_factory=list)


# The edits of one bundle, for the clients in `targets`.
@dataclass
class BundleEdit:
    bundle: str
    targets: Tuple[str, ...]
    objects: List[ObjectEdit] = field(default_factory=list)
    texts: List[TextEdit] = field(default_factory=list)


# One edit file: its number, title and comment, and the bundles it changes.
@dataclass
class BundlePatch:
    number: int
    title: str
    comment: List[str]
    bundles: List[BundleEdit] = field(default_factory=list)


# The steps of a path as a list of names (str) and indexes (int).
def split_path(path: str) -> List[Any]:
    steps: List[Any] = []
    pos = 0
    for match in _STEP.finditer(path):
        if match.start() != pos and not (pos < len(path) and path[pos] == "."):
            raise edits.EditError(f"cannot read the path {path!r}")
        pos = match.end()
        steps.append(match.group(1) if match.group(1) is not None else int(match.group(2)))
    if not steps or pos != len(path):
        raise edits.EditError(f"cannot read the path {path!r}")
    return steps


# A value read out of a tree as something JSON can write: bytes become {"$bytes": hex}.
def to_json(value: Any) -> Any:
    if isinstance(value, (bytes, bytearray)):
        return {"$bytes": bytes(value).hex()}
    if isinstance(value, dict):
        return {key: to_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_json(item) for item in value]
    return value


# The reverse of to_json.
def from_json(value: Any) -> Any:
    if isinstance(value, dict):
        if set(value) == {"$bytes"}:
            return bytes.fromhex(value["$bytes"])
        return {key: from_json(item) for key, item in value.items()}
    if isinstance(value, list):
        return [from_json(item) for item in value]
    return value


# The container and the last step of a path in the tree `root`.
def _locate(root: Any, path: str) -> Tuple[Any, Any]:
    steps = split_path(path)
    node = root
    for step in steps[:-1]:
        try:
            node = node[step]
        except (KeyError, IndexError, TypeError):
            raise edits.EditError(f"the path {path!r} does not lead anywhere") from None
    return node, steps[-1]


# `node` with the item at `steps` set to `value`, and the new node returned.
# UnityPy reads a pair such as a material's (property name, number) as a tuple, which cannot be assigned into.
# So a tuple on the way is rebuilt with the new item, and the node above it is set to the rebuilt one.
def _assign(node: Any, steps: List[Any], value: Any) -> Any:
    item = value if len(steps) == 1 else _assign(node[steps[0]], steps[1:], value)
    if isinstance(node, tuple):
        return tuple(item if index == steps[0] else old for index, old in enumerate(node))
    node[steps[0]] = item
    return node


# The tree with the field edits applied, in order.
def apply_ops(tree: Any, ops: List[FieldOp]) -> Any:
    for op in ops:
        container, last = _locate(tree, op.path)
        value = from_json(op.value)
        if op.mark == "=":
            if isinstance(last, int):
                if last >= len(container):
                    raise edits.EditError(f"{op.path}: the list has {len(container)} items")
            elif last not in container:
                raise edits.EditError(f"{op.path}: there is no such field")
            tree = _assign(tree, split_path(op.path), value)
        elif op.mark == "+":
            if isinstance(last, int):
                if last > len(container):
                    raise edits.EditError(f"{op.path}: the list has {len(container)} items")
                container.insert(last, value)
            else:
                if last in container:
                    raise edits.EditError(f"{op.path}: the field already exists")
                container[last] = value
        else:
            try:
                del container[last]
            except (KeyError, IndexError):
                raise edits.EditError(f"{op.path}: there is nothing to take out") from None
    return tree


# The path of a child: `path` and a dictionary key or a list index.
def _child(path: str, step: Any) -> str:
    if isinstance(step, int):
        return f"{path}[{step}]"
    return f"{path}.{step}" if path else step


# The field edits that turn the tree `old` into `new`; `old` itself is changed to `new` as it goes, so the edits can be replayed in order.
def make_ops(old: Any, new: Any, path: str = "") -> List[FieldOp]:
    if old == new:
        return []
    if isinstance(old, dict) and isinstance(new, dict):
        ops: List[FieldOp] = []
        for key in list(old):
            if key not in new:
                ops.append(FieldOp("-", _child(path, key)))
        for key in new:
            if key not in old:
                ops.append(FieldOp("+", _child(path, key), new[key]))
            else:
                ops += make_ops(old[key], new[key], _child(path, key))
        return ops
    if isinstance(old, list) and isinstance(new, list):
        return _list_ops(old, new, path)
    return [FieldOp("=", path, new)]


# The edits that turn the list `old` into `new`: items that are the same are kept, items that differ only inside are edited in place.
def _list_ops(old: List[Any], new: List[Any], path: str) -> List[FieldOp]:
    keys_old = [json.dumps(to_json(item), sort_keys=True) for item in old]
    keys_new = [json.dumps(to_json(item), sort_keys=True) for item in new]
    ops: List[FieldOp] = []
    matcher = difflib.SequenceMatcher(None, keys_old, keys_new, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        if tag == "replace" and i2 - i1 == j2 - j1:
            for offset in range(i2 - i1):
                ops += make_ops(old[i1 + offset], new[j1 + offset], f"{path}[{j1 + offset}]")
            continue
        for _ in range(i2 - i1):
            ops.append(FieldOp("-", f"{path}[{j1}]"))
        for offset in range(j2 - j1):
            ops.append(FieldOp("+", f"{path}[{j1 + offset}]", new[j1 + offset]))
    return ops


# The text of an edit file.
def render(patch: BundlePatch) -> str:
    out = [f"# {line}" if line else "#" for line in patch.comment]
    out += [f"patch: {patch.number}", f"title: {patch.title}"]
    for bundle in patch.bundles:
        out.append(f"bundle: {bundle.bundle}")
        if bundle.targets != TARGETS:
            out.append("targets: " + " ".join(bundle.targets))
        for obj in bundle.objects:
            out.append(f"object: {obj.path_id} {obj.type} {obj.name}")
            for op in obj.ops:
                out.append(f"{op.mark} {op.path}" + (f" => {json.dumps(to_json(op.value), ensure_ascii=False)}" if op.mark != "-" else ""))
            for hunk in obj.hunks:
                out.append(f"@@ {hunk.label}")
                out += [f"{mark}{text}" for mark, text in hunk.lines]
        for text_edit in bundle.texts:
            out.append(f"text-{text_edit.mode}: {text_edit.path}" + (f" => {json.dumps(text_edit.text)}" if text_edit.mode == "add" else ""))
            if text_edit.mode != "add":
                out.append(f"base: {text_edit.base}")
                out += [f"{mark}{value}" for mark, value in text_edit.delta]
    return "\n".join(out) + "\n"


# The edit file in `text`.
def parse(text: str) -> BundlePatch:
    patch = BundlePatch(0, "", [])
    bundle: Optional[BundleEdit] = None
    obj: Optional[ObjectEdit] = None
    holder: Any = None
    in_delta = False
    hunk: Optional[edits.Hunk] = None
    seen_patch = False
    for number, raw in enumerate(text.split("\n"), 1):
        if hunk is not None and raw[:1] in (" ", "-", "+"):
            hunk.lines.append((raw[0], raw[1:]))
            continue
        if in_delta and (raw.startswith("+") or re.fullmatch(r"[=-][0-9]+", raw.rstrip("\r"))):
            holder.delta.append((raw[0], raw[1:] if raw[0] == "+" else int(raw[1:])))
            continue
        line = raw.rstrip()
        if not line:
            continue
        if line.startswith("#"):
            if not seen_patch:
                patch.comment.append(line[2:] if line.startswith("# ") else line[1:])
            continue
        hunk = None
        if line.startswith("patch:"):
            patch.number, seen_patch = int(line[6:]), True
        elif line.startswith("title:"):
            patch.title = line[6:].strip()
        elif line.startswith("bundle:"):
            bundle = BundleEdit(line[7:].strip(), TARGETS)
            patch.bundles.append(bundle)
            obj = holder = None
        elif line.startswith("targets:") and bundle is not None:
            bundle.targets = tuple(line[8:].split())
            if not set(bundle.targets) <= set(TARGETS):
                raise edits.EditError(f"line {number}: unknown client in {line!r}")
        elif line.startswith("object:") and bundle is not None:
            parts = line[7:].split(None, 2)
            obj = ObjectEdit(int(parts[0]), parts[1], parts[2] if len(parts) > 2 else "")
            bundle.objects.append(obj)
            holder = obj
        elif line.startswith("text-") and bundle is not None and line.split(":", 1)[0] in ("text-edit", "text-take", "text-copy", "text-add"):
            head, _, rest = line.partition(":")
            path, _, value = rest.strip().partition(" => ")
            holder = TextEdit(path, head[5:], json.loads(value) if head == "text-add" else "")
            bundle.texts.append(holder)
            obj = None
            in_delta = False
        elif line.startswith("base:") and isinstance(holder, TextEdit):
            holder.base = line[5:].strip()
            in_delta = True
        elif line.startswith("@@") and isinstance(holder, ObjectEdit):
            hunk = edits.Hunk(line[2:].strip(), [])
            holder.hunks.append(hunk)
        elif line[:2] in ("= ", "+ ", "- ") and obj is not None and holder is obj:
            path, _, value = line[2:].partition(" => ")
            obj.ops.append(FieldOp(line[0], path, json.loads(value) if line[0] != "-" else None))
        else:
            raise edits.EditError(f"line {number}: cannot read {raw!r}")
    if not seen_patch or not patch.bundles:
        raise edits.EditError("an edit file needs a `patch:` line and a `bundle:` block")
    return patch


# The objects of an opened bundle by path id (UnityPy objects).
def objects_of(env: Any) -> Dict[int, Any]:
    return {obj.path_id: obj for obj in env.objects}


# The text of a TextAsset as a str.
def text_of(asset: Any) -> str:
    script = asset.m_Script
    return script if isinstance(script, str) else bytes(script).decode("utf-8", "surrogateescape")


# The types whose bytes cannot be written as text: they are compared as bytes and never edited.
BINARY_TYPES = ("Texture2D", "Mesh", "AudioClip", "Sprite", "SpriteAtlas", "AssetBundle", "Shader")


# The AssetBundle object of the opened bundle `env`, its tree, and the container as {path: path id}.
def container_of(env: Any) -> Tuple[Any, Dict[str, Any], Dict[str, int]]:
    ab = next((obj for obj in env.objects if obj.type.name == "AssetBundle"), None)
    if ab is None:
        return None, {}, {}
    tree = ab.read_typetree()
    return ab, tree, {path: entry["asset"]["m_PathID"] for path, entry in tree["m_Container"]}


# The name the game gives a TextAsset: the file name of its container path without the ending.
def text_name(path: str) -> str:
    return path.rsplit("/", 1)[-1].rsplit(".", 1)[0]


# The text of the TextAsset named by the container path `path` in the opened bundle `env`, or None.
def text_at(env: Any, path: str) -> Optional[str]:
    _, _, paths = container_of(env)
    if path not in paths:
        return None
    return text_of(objects_of(env)[paths[path]].read())


# Puts a new TextAsset into the bundle: a copy of `template` (any TextAsset of the bundle) with the new id, name and text.
def add_text_object(env: Any, template: Any, path_id: int, name: str, text: str) -> None:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        raise edits.EditError(f"{name}: the text is not valid UTF-8") from None
    new = copy.copy(template)
    new.path_id = path_id
    next(iter(env.file.files.values())).objects[path_id] = new
    tree = template.read_typetree()
    tree["m_Name"], tree["m_Script"] = name, text
    new.save_typetree(tree)


# Applies the edits of one bundle to the opened bundle `env` (UnityPy); returns the number of objects changed or added.
# `donor` is the opened donor bundle for `text-copy` edits.
def apply_bundle(env: Any, edit: BundleEdit, donor: Any = None) -> int:
    by_id = objects_of(env)
    for obj_edit in edit.objects:
        if obj_edit.path_id not in by_id:
            raise edits.EditError(f"{edit.bundle}: there is no object {obj_edit.path_id}")
        target = by_id[obj_edit.path_id]
        if target.type.name != obj_edit.type:
            raise edits.EditError(f"{edit.bundle}: object {obj_edit.path_id} is a {target.type.name}, the file says {obj_edit.type}")
        if obj_edit.hunks:
            asset = target.read()
            asset.m_Script = edits.apply_hunks(text_of(asset), obj_edit.hunks)
            asset.save()
        else:
            target.save_typetree(apply_ops(target.read_typetree(), obj_edit.ops))
    if edit.texts:
        apply_texts(env, edit, donor)
    return len(edit.objects) + len(edit.texts)


# The sha256 of a text, as hex: how a text edit says which text it starts from.
def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()


# The line operations that turn the text `old` into `new`: keep, leave out and put in lines. Nothing of `old` is quoted.
def make_delta(old: str, new: str) -> List[Tuple[str, Any]]:
    a, b = old.split("\n"), new.split("\n")
    ops: List[Tuple[str, Any]] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            ops.append(("=", i2 - i1))
            continue
        if i2 > i1:
            ops.append(("-", i2 - i1))
        ops += [("+", line) for line in b[j1:j2]]
    return ops


# The text `old` with the line operations of the edit applied. The text must be the one the edit starts from (its hash), and must be used up exactly.
def apply_delta(old: str, text_edit: TextEdit) -> str:
    if text_hash(old) != text_edit.base:
        raise edits.EditError(f"{text_edit.path}: this is not the text the patch was made from (another build of the game?)")
    lines, at, out = old.split("\n"), 0, []
    for mark, value in text_edit.delta:
        if mark == "+":
            out.append(value)
        elif mark == "=":
            out += lines[at:at + value]
            at += value
        else:
            at += value
    if at != len(lines):
        raise edits.EditError(f"{text_edit.path}: the edit used {at} of {len(lines)} lines")
    return "\n".join(out)


# The text of `path` in the donor bundle; an error when no donor was given or it lacks the path.
def _donor_text(edit: BundleEdit, donor: Any, path: str) -> str:
    if donor is None:
        raise edits.EditError(f"{edit.bundle}: {path} comes from the donor bundle, and none was given")
    body = text_at(donor, path)
    if body is None:
        raise edits.EditError(f"{edit.bundle}: the donor bundle has no {path}")
    return body


# Applies the TextAsset edits (named by container path) of `edit`: edits the existing ones, adds the new ones and enters them in the container.
def apply_texts(env: Any, edit: BundleEdit, donor: Any) -> None:
    ab, tree, paths = container_of(env)
    by_id = objects_of(env)
    template = next((obj for obj in by_id.values() if obj.type.name == "TextAsset"), None)
    next_id = max(by_id) + 1
    for text_edit in edit.texts:
        if text_edit.mode in ("edit", "take"):
            if text_edit.path not in paths:
                raise edits.EditError(f"{edit.bundle}: the container has no {text_edit.path}")
            asset = by_id[paths[text_edit.path]].read()
            body = text_of(asset)
            if text_edit.mode == "take":
                body = _donor_text(edit, donor, text_edit.path)
            asset.m_Script = apply_delta(body, text_edit)
            asset.save()
            continue
        if text_edit.path in paths:
            raise edits.EditError(f"{edit.bundle}: the container already has {text_edit.path}")
        if text_edit.mode == "copy":
            body = apply_delta(_donor_text(edit, donor, text_edit.path), text_edit)
        else:
            body = text_edit.text
        if template is None:
            raise edits.EditError(f"{edit.bundle}: the bundle has no TextAsset to copy the layout from")
        add_text_object(env, template, next_id, text_name(text_edit.path), body)
        slot = len(tree["m_PreloadTable"])
        pointer = {"m_FileID": 0, "m_PathID": next_id}
        tree["m_PreloadTable"].append(dict(pointer))
        tree["m_Container"].append((text_edit.path, {"preloadIndex": slot, "preloadSize": 1, "asset": dict(pointer)}))
        paths[text_edit.path] = next_id
        next_id += 1
    ab.save_typetree(tree)


# The edits that turn the object `old` into `new` (both UnityPy objects), or None when they are the same.
def make_object(old: Any, new: Any) -> Optional[ObjectEdit]:
    if old.type.name == "TextAsset":
        old_text, new_text = text_of(old.read()), text_of(new.read())
        if old_text == new_text:
            return None
        name = old.read().m_Name
        return ObjectEdit(old.path_id, "TextAsset", name, [], edits.make_hunks(old_text, new_text))
    if old.type.name in BINARY_TYPES:
        return None
    tree_old, tree_new = to_json(old.read_typetree()), to_json(new.read_typetree())
    ops = make_ops(tree_old, tree_new)
    if not ops:
        return None
    name = tree_old.get("m_Name", "") if isinstance(tree_old, dict) else ""
    return ObjectEdit(old.path_id, old.type.name, name or "-", ops)


# The objects of an opened bundle by key: ("c", container path) for an object the container names, else ("i", path id).
# The container path does not depend on how a build numbered its objects.
def keyed_objects(env: Any) -> Dict[Tuple[str, Any], Any]:
    _, _, paths = container_of(env)
    by_id = objects_of(env)
    named = {pid: path for path, pid in paths.items()}
    return {(("c", named[pid]) if pid in named else ("i", pid)): obj for pid, obj in by_id.items()}


# The objects of the bundle `new_env` that differ from `old_env` and cannot be written as text: (key, type) pairs.
# A TextAsset that is new is not one of them: it is a `text-copy` or a `text-add`.
def binary_changes(old_env: Any, new_env: Any) -> List[Tuple[Any, str]]:
    old, new = keyed_objects(old_env), keyed_objects(new_env)
    found = []
    for key in sorted(set(old) | set(new), key=str):
        if key in old and key in new:
            if old[key].type.name in BINARY_TYPES and old[key].type.name != "AssetBundle" and old[key].get_raw_data() != new[key].get_raw_data():
                found.append((key, old[key].type.name))
        elif key in new and new[key].type.name != "TextAsset":
            found.append((key, new[key].type.name))
        elif key in old and old[key].type.name != "AssetBundle":
            found.append((key, old[key].type.name))
    return found


# The edits that turn the opened bundle `old_env` into `new_env`.
# A TextAsset the container names is written as a `text-` edit by its path; the other objects by path id.
# A new TextAsset is a `text-copy` when the donor bundle holds the same path (with hunks when the text differs there), else a `text-add`.
def make_bundle(bundle: str, targets: Tuple[str, ...], old_env: Any, new_env: Any, donor_env: Any = None) -> BundleEdit:
    old, new = keyed_objects(old_env), keyed_objects(new_env)
    edit = BundleEdit(bundle, targets)
    for key in sorted(set(old) & set(new), key=str):
        if key[0] == "c" and old[key].type.name == "TextAsset":
            old_text, new_text = text_of(old[key].read()), text_of(new[key].read())
            if old_text != new_text:
                own = make_delta(old_text, new_text)
                donor_text = text_at(donor_env, key[1]) if donor_env is not None else None
                if donor_text is not None:
                    taken = make_delta(donor_text, new_text)
                    if sum(1 for op in taken if op[0] == "+") < sum(1 for op in own if op[0] == "+"):
                        edit.texts.append(TextEdit(key[1], "take", "", text_hash(donor_text), taken))
                        continue
                edit.texts.append(TextEdit(key[1], "edit", "", text_hash(old_text), own))
            continue
        found = make_object(old[key], new[key])
        if found is not None:
            edit.objects.append(found)
    for key in new:
        if key[0] != "c" or key in old or new[key].type.name != "TextAsset":
            continue
        new_text = text_of(new[key].read())
        donor_text = text_at(donor_env, key[1]) if donor_env is not None else None
        if donor_text is None:
            edit.texts.append(TextEdit(key[1], "add", new_text))
        else:
            edit.texts.append(TextEdit(key[1], "copy", "", text_hash(donor_text), make_delta(donor_text, new_text)))
    return edit


# How the objects of two opened bundles compare: the number that are the same, and the keys of those that differ (an object's tree, its text, or its raw bytes).
# Objects are matched by container path where the container names them, so two builds with other numbering compare.
# The AssetBundle object itself is left out: its container is checked through the paths.
def compare_envs(first: Any, second: Any) -> Tuple[int, List[Any]]:
    a, b = keyed_objects(first), keyed_objects(second)
    same, different = 0, []
    for key in sorted(set(a) | set(b), key=str):
        if key not in a or key not in b:
            if not ((a.get(key) or b.get(key)).type.name == "AssetBundle"):
                different.append(key)
            continue
        kind = a[key].type.name
        if kind == "AssetBundle":
            continue
        if kind != b[key].type.name:
            ok = False
        elif kind == "TextAsset":
            ok = text_of(a[key].read()) == text_of(b[key].read())
        elif kind in BINARY_TYPES:
            ok = a[key].get_raw_data() == b[key].get_raw_data()
        else:
            ok = to_json(a[key].read_typetree()) == to_json(b[key].read_typetree())
        if ok:
            same += 1
        else:
            different.append(key)
    return same, different
