# Builds the data files that are plain readings of config tables: for each file, recipes.json names the table behind each part of it and which fields of the table's rows it keeps.
# A part is "wrap" (the file's top-level key; "" when the file is the table itself); "fields" maps the name in the file to the field of the table row,
# "keys" ({"table": chunk, "field": name, optional "where" / "inner", see selected_keys}) keeps only the table keys that field of the other table points at; a field written as [chunk, "count"] is the number of rows the other table has under the same key.
# "not" ({"field": name, "value": v}) drops the rows whose field has that value (a placeholder row the game does not use). "output": "list" writes the part as a list of its rows in key order. "rows" says whether a key holds a list of rows ("list"), one row ("row"), or whichever the table has ("mixed"); "first" keeps only the first row of a key that holds several.
# A field written as [name, "text"] holds a language-table key that the file stores as its English text; [name, "list"] holds a list of such keys.
# The tables come from the client's config, read through configtree.py; the files are written below the gate folder that build.py names.
# A file is written only when its recipes cover every top-level key it has (the rest of a partly covered file is made by other code).
from typing import Any, Dict, List
import json
import os

import configtree

# The recipe file: {file under gate/: {"tops": its top-level keys, "wraps": {wrap: {"table": chunk name, "fields": {...}}}}}.
RECIPE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recipes.json")
# The raw language table that holds the English texts, below the work folder.
LANGUAGE_TABLE = "raw/multilingual/multilingual_en.txt"
# The folder the files are written to.
GATE = os.path.join(configtree.ROOT, "gate")


# Loads the recipes.
def recipes() -> Dict[str, Any]:
    with open(RECIPE_FILE, encoding="utf-8") as handle:
        return json.load(handle)


# The names of the files whose recipes cover every top-level key, relative to gate/.
def covered_files() -> List[str]:
    found = []
    for name, entry in recipes().items():
        wraps = set(entry["wraps"])
        if wraps == {""} or wraps == set(entry["tops"]):
            found.append(name)
    return sorted(found)


# The value the way the game's own table dump writes it: a table keyed 1..n becomes a list, an empty table becomes an empty list;
# with `pad`, a table whose whole-number keys have gaps also becomes a list, the gaps written as null (as long as the gaps are small).
def as_dumped(value: Any, pad: bool = False) -> Any:
    if isinstance(value, dict):
        if not value:
            return []
        if all(isinstance(k, int) and k >= 1 for k in value):
            top = max(value)
            if top == len(value) or (pad and top <= 4 * len(value) + 8):
                return [as_dumped(value.get(i), pad) for i in range(1, top + 1)]
        return {str(k): as_dumped(v, pad) for k, v in value.items()}
    return value


# The rows of a table keyed by whole numbers with gaps, the way the game's table dump lists them (when the table has a key 1; one that starts higher is an object):
# the keys up to a small limit as a list with null for each gap,
# then the rows with a larger key after them in key order. The limit (4 per row plus 8) is the largest gap the dump pads.
def sparse_rows(value: Dict[Any, Any]) -> List[Any]:
    limit = 4 * len(value) + 8
    small = [k for k in value if isinstance(k, int) and k <= limit]
    top = max(small) if small else 0
    return [value.get(i) for i in range(1, top + 1)] + [value[k] for k in sorted(k for k in value if k not in small)]


# The rows that one key of a table holds, as a list, and whether the key held several rows (a table of rows keyed 1..n) or one.
def key_rows(value: Any):
    if isinstance(value, dict) and value and all(isinstance(v, dict) for v in value.values()) and all(isinstance(k, int) for k in value):
        return [value[k] for k in sorted(value)], True
    if isinstance(value, dict):
        return [value], False
    return None, False


# Every whole number found anywhere in `value` (a number, a list or table of numbers, or rows holding them).
def numbers_in(value: Any, found: set) -> set:
    if isinstance(value, bool):
        return found
    if isinstance(value, (int, float)):
        found.add(int(value))
    elif isinstance(value, dict):
        for item in value.values():
            numbers_in(item, found)
    elif isinstance(value, list):
        for item in value:
            numbers_in(item, found)
    return found


# The keys a part keeps when it names a selector {"table": chunk, "field": name}: the table keys that the field of the selector table's rows points at.
# "where" ({"field": name, "value": v}) uses only the rows whose field has that value; "inner" (same form plus "pick") reads a field that holds a list of
# small tables, and uses the "pick" field of those whose "field" has the value.
def selected_keys(selector: Dict[str, Any], table: Dict[Any, Any]) -> set:
    pointed: set = set()
    for value in configtree.load_table(selector["table"]).values():
        rows, _ = key_rows(value)
        for row in rows or []:
            if "where" in selector and row.get(selector["where"]["field"]) != selector["where"]["value"]:
                continue
            found = row.get(selector["field"])
            if "inner" in selector:
                inner = selector["inner"]
                found = [item.get(inner["pick"]) for item in (found or {}).values() if item.get(inner["field"]) == inner["value"]]
            numbers_in(found, pointed)
    return pointed & set(table)


# Reads one recipe part: {key: row} (a key with several rows gives the list of them).
def read_part(part: Dict[str, Any], language: Dict[str, str]) -> Dict[str, Any]:
    table = configtree.load_table(part["table"])
    keep = selected_keys(part["keys"], table) if "keys" in part else None
    counted: Dict[str, Dict[Any, Any]] = {}
    made: Dict[str, Any] = {}
    for key, value in table.items():
        if keep is not None and key not in keep:
            continue
        rows, several = key_rows(value)
        if rows is None:
            continue
        as_object = several and part.get("sparse") == "list" and 1 not in value
        if several and part.get("sparse") == "list" and not as_object:
            rows = sparse_rows(value)
        if "not" in part:
            rows = [row for row in rows if row.get(part["not"]["field"]) != part["not"]["value"]]
            if not rows:
                continue
        out_rows = []
        for source in rows:
            if source is None:
                out_rows.append(None)
                continue
            row = {}
            pad = part.get("sparse") == "list"
            if part["fields"] == "*":
                out_rows.append({str(name): language.get(str(item), item) if name in part.get("text", ()) else as_dumped(item, pad) for name, item in source.items()})
                continue
            for name, spec in part["fields"].items():
                if not isinstance(spec, str) and spec[1] == "count":
                    other = counted.setdefault(spec[0], configtree.load_table(spec[0]))
                    row[name] = len(key_rows(other.get(key))[0] or [])
                    continue
                field, kind = (spec, "") if isinstance(spec, str) else (spec[0], spec[1])
                if field not in source or source[field] is None:
                    continue
                item = source[field]
                if kind == "list":
                    row[name] = [language.get(str(x), x) for x in as_dumped(item)]
                elif kind == "text":
                    row[name] = language.get(str(item), item)
                else:
                    row[name] = as_dumped(item, pad)
            out_rows.append(row)
        if as_object:
            made[str(key)] = {str(k): row for k, row in zip(sorted(value), out_rows)}
            continue
        made[str(key)] = out_rows[0] if part["rows"] == "first" else out_rows if (several or part["rows"] == "list") else out_rows[0]
    return made


# The English language table as {key text: text}; a line break is written as a space, the way the game's own dump does.
def language_table() -> Dict[str, str]:
    table = configtree.load_table(LANGUAGE_TABLE)
    return {str(k): v.replace("\n", " ") for k, v in table.items() if isinstance(v, str)}


# The part as the file holds it: {key: row}, or a list of the rows in key order when the part says "output": "list".
def as_output(part: Dict[str, Any], made: Dict[str, Any]) -> Any:
    if part.get("output") == "list":
        return [made[key] for key in sorted(made, key=int)]
    return made


# The data of one part of a recipe file, as the file holds it (for code that writes a file partly from recipes and partly by hand).
def part_data(name: str, wrap: str) -> Any:
    part = recipes()[name]["wraps"][wrap]
    return as_output(part, read_part(part, language_table()))


# Builds every covered file; returns how many were written.
def build() -> int:
    language = language_table()
    count = 0
    for name in covered_files():
        parts = recipes()[name]["wraps"]
        data: Dict[str, Any] = {}
        if "" in parts:
            data = as_output(parts[""], read_part(parts[""], language))
        else:
            data = {wrap: as_output(part, read_part(part, language)) for wrap, part in parts.items()}
        path = os.path.join(GATE, name.replace("/", os.sep))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=1)
        count += 1
    return count


if __name__ == "__main__":
    print(build(), "files from recipes")
