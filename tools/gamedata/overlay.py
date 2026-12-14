# Overlays: the hand-written part of a data file, kept apart from the part that is read from the client.
# A builder makes the file from the client's config; the overlay file overlays/<path of the file below gate/> then adds the fields that only a person can write
# (labels, notes, which entries the server wires). The overlay never changes a value the builder made: a field the builder already has must be equal, otherwise the build stops.
#
# Overlay file format (JSON):
#   "_comment": what the file adds and why it cannot be read from the client.
#   "match":    {path: field}  for each list of rows in the file: the field that tells one row from another ("tasks": "id"; a path is the keys from the top, joined by "/").
#   "add":      the fields to add, in the shape of the file: an object is merged key by key, a list of rows is merged row by row through its "match" field, any other value is set.
#   "override": {"reason": why, "set": {...}} the few values that are written over what the builder made, in the same shape as "add". The reason is required: it says what in the server needs
#               the value to differ from the client's.
from typing import Any, Dict, List
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
# The folder of the overlay files; the layout below it is the layout of gate/.
OVERLAY_DIR = os.path.join(HERE, "overlays")


# The overlay files, as paths relative to gate/ with forward slashes.
def overlay_files() -> List[str]:
    found = []
    for root, _, names in os.walk(OVERLAY_DIR):
        for name in names:
            found.append(os.path.relpath(os.path.join(root, name), OVERLAY_DIR).replace(os.sep, "/"))
    return sorted(found)


# `base` with `extra` merged in; `path` is where in the file the value is (for the match table and the error messages). Raises ValueError when the overlay
# disagrees with what the builder made or names a row the builder did not make.
def merge(base: Any, extra: Any, match: Dict[str, str], path: str = "") -> Any:
    if isinstance(extra, dict):
        if not isinstance(base, dict):
            raise ValueError("%s: the overlay has an object where the built file has %r" % (path or "/", type(base).__name__))
        out = dict(base)
        for key, value in extra.items():
            out[key] = merge(base[key], value, match, path + "/" + key) if key in base else value
        return out
    if isinstance(extra, list) and path.lstrip("/") in match:
        field = match[path.lstrip("/")]
        if not isinstance(base, list):
            raise ValueError("%s: the overlay has a list of rows where the built file has %r" % (path, type(base).__name__))
        rows = {row[field]: index for index, row in enumerate(base) if isinstance(row, dict) and field in row}
        out = [dict(row) if isinstance(row, dict) else row for row in base]
        for row in extra:
            if row[field] not in rows:
                raise ValueError("%s: the overlay row with %s %r has no built row" % (path, field, row[field]))
            index = rows[row[field]]
            out[index] = merge(out[index], row, match, path)
        return out
    if base != extra:
        raise ValueError("%s: the overlay says %r where the builder made %r" % (path or "/", extra, base))
    return base


# `base` with the values of `extra` written over it (rows of a list are found through the match table, like merge); a value that is not in `base` is added.
def replace(base: Any, extra: Any, match: Dict[str, str], path: str = "") -> Any:
    if isinstance(extra, dict) and isinstance(base, dict):
        out = dict(base)
        for key, value in extra.items():
            out[key] = replace(base[key], value, match, path + "/" + key) if key in base else value
        return out
    if isinstance(extra, list) and isinstance(base, list) and path.lstrip("/") in match:
        field = match[path.lstrip("/")]
        rows = {row[field]: index for index, row in enumerate(base) if isinstance(row, dict) and field in row}
        out = list(base)
        for row in extra:
            if row[field] not in rows:
                raise ValueError("%s: the override row with %s %r has no built row" % (path, field, row[field]))
            out[rows[row[field]]] = replace(out[rows[row[field]]], row, match, path)
        return out
    return extra


# Applies the overlay of `name` (a path below gate/) to the file of that name in the folder `gate`, if there is an overlay; returns whether there was one.
def apply(gate: str, name: str) -> bool:
    source = os.path.join(OVERLAY_DIR, name.replace("/", os.sep))
    target = os.path.join(gate, name.replace("/", os.sep))
    if not os.path.exists(source) or not os.path.exists(target):
        return False
    with open(source, encoding="utf-8") as handle:
        overlay = json.load(handle)
    with open(target, encoding="utf-8") as handle:
        data = json.load(handle)
    data = merge(data, overlay.get("add", {}), overlay.get("match", {}))
    if "override" in overlay:
        if not overlay["override"].get("reason"):
            raise ValueError("%s: an override needs a reason" % name)
        data = replace(data, overlay["override"]["set"], overlay.get("match", {}))
    with open(target, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=1)
    return True


# The part of `other` that `built` does not have, in the shape of `other`: the fields that are missing, and the rows (found by the match table) that carry such fields.
# Used to write an overlay from a file that was made by hand: build the derived part first, then ask what is left. Returns None when nothing is left.
def difference(built: Any, other: Any, match: Dict[str, str], path: str = "") -> Any:
    if isinstance(other, dict) and isinstance(built, dict):
        left = {}
        for key, value in other.items():
            if key == "_comment" and not path:
                continue
            if key not in built:
                left[key] = value
            else:
                part = difference(built[key], value, match, path + "/" + key)
                if part is not None:
                    left[key] = part
        return left or None
    if isinstance(other, list) and isinstance(built, list) and path.lstrip("/") in match:
        field = match[path.lstrip("/")]
        rows = {row[field]: row for row in built if isinstance(row, dict) and field in row}
        left = []
        for row in other:
            if isinstance(row, dict) and row.get(field) in rows:
                part = difference(rows[row[field]], row, match, path)
                if part is not None:
                    left.append({field: row[field], **part})
        return left or None
    return None
