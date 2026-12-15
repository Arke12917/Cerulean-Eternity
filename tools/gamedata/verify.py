# Compares the data files a build wrote with another set of the same files (for example the files of a working server), by value.
# Two JSON files are the same when they hold the same values: line endings, key order and a top-level "_comment" do not count.
# A Python-literal table (gate/data/tables/*.txt) is the same when it holds the same values.
# Usage: python verify.py <built gate folder> <other gate folder>
from typing import Any, List, Optional, Tuple
import ast
import json
import os
import sys

# What counts as the same although it is written differently (the server reads each form the same way, see features/room_scripts/tables.py):
# an empty list and an empty object; a "FinishiConditionDict" written as a list padded with null and as an object keyed by the condition number;
# and two decimal numbers within 1e-5 of each other (an older dump kept six digits); whole numbers must be equal.
# The key that holds a file's own description; it says how the file was made, not what the game has, so it is not compared.
COMMENT_KEY = "_comment"
# A top-level "source" that is text is a note on where the file came from (an older tool wrote it), so it is not compared either.
SOURCE_KEY = "source"
# How many differences of one file are listed: the first ones show the kind of difference. The line of the file also says how many there are in all,
# because a short list hid that 18 skills of one file differed when only the first was named.
SHOWN = 3
# How many path steps name one entry of a file when the differences are counted by entry: "/skills/102903" is an entry of skill_levels.json.
ENTRY_DEPTH = 2


# The values of the data file at `path`: JSON, or a Python literal for the .txt tables.
def load(path: str) -> Any:
    with open(path, "rb") as handle:
        text = handle.read().decode("utf-8")
    return ast.literal_eval(text) if path.endswith(".txt") else json.loads(text)


# The key whose value may be a list or an object (see above).
CONDITIONS_KEY = "FinishiConditionDict"
# The relative difference below which two numbers are the same.
NUMBER_TOLERANCE = 1e-5


# `value` with the tolerated differences removed: an empty container is an empty list and a conditions list is the object of its non-null entries.
def canonical(value: Any, key: str = "") -> Any:
    if isinstance(value, list) and key == CONDITIONS_KEY:
        value = {str(i + 1): item for i, item in enumerate(value) if item is not None}
    if isinstance(value, dict):
        return {k: canonical(v, k) for k, v in value.items()} if value else []
    if isinstance(value, list):
        return [canonical(v) for v in value]
    return value


# `value` without its top-level comment.
def without_comment(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: item for key, item in value.items() if key != COMMENT_KEY and not (key == SOURCE_KEY and isinstance(item, str))}
    return value


# The places where `a` and `b` differ, as (path, a's value, b's value), up to `limit` of them; `found` collects them.
def differences(a: Any, b: Any, path: str = "", found: Optional[List[Tuple[str, str, str]]] = None,
                limit: int = SHOWN) -> List[Tuple[str, str, str]]:
    found = [] if found is None else found
    if len(found) >= limit:
        return found
    both_numbers = isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool)
    if type(a) is not type(b) and not both_numbers:
        found.append((path, repr(a)[:60], repr(b)[:60]))
    elif isinstance(a, dict):
        for key in sorted(set(a) | set(b), key=str):
            if key not in a:
                found.append((path + "/" + str(key), "<missing>", repr(b[key])[:50]))
            elif key not in b:
                found.append((path + "/" + str(key), repr(a[key])[:50], "<missing>"))
            else:
                differences(a[key], b[key], path + "/" + str(key), found, limit)
            if len(found) >= limit:
                break
    elif isinstance(a, list):
        if len(a) != len(b):
            found.append((path, "length %d" % len(a), "length %d" % len(b)))
        for index, (x, y) in enumerate(zip(a, b)):
            differences(x, y, "%s[%d]" % (path, index), found, limit)
            if len(found) >= limit:
                break
    elif a != b and not (both_numbers and isinstance(a, float) and isinstance(b, float) and abs(a - b) <= NUMBER_TOLERANCE * max(abs(a), abs(b))):
        found.append((path, repr(a)[:60], repr(b)[:60]))
    return found


# The text that says how many differences there are in all and in how many entries, or nothing when the listed ones are all.
# `found` is every difference of one file; the entry of a difference is the first ENTRY_DEPTH steps of its path.
def tally(found: List[Tuple[str, str, str]]) -> str:
    if len(found) <= SHOWN:
        return ""
    entries = {"/".join(path.split("/")[:ENTRY_DEPTH + 1]) for path, _, _ in found}
    return "  [%d differences in all, in %d entries]" % (len(found), len(entries))


# Compares every file of `built` with the file of the same name in `other`; prints one line per file and returns how many differ or are missing.
def compare(built: str, other: str) -> int:
    bad = 0
    for root, _, names in os.walk(built):
        for name in sorted(names):
            if not name.endswith((".json", ".txt")):
                continue
            path = os.path.join(root, name)
            relative = os.path.relpath(path, built)
            twin = os.path.join(other, relative)
            if not os.path.exists(twin):
                print("NOT IN OTHER  %s" % relative)
                bad += 1
                continue
            found = differences(canonical(without_comment(load(path))), canonical(without_comment(load(twin))), limit=sys.maxsize)
            if found:
                bad += 1
                print("DIFFERS       %s  %s%s" % (relative, "; ".join("%s: %s != %s" % item for item in found[:SHOWN]), tally(found)))
            else:
                print("same          %s" % relative)
    return bad


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python verify.py <built gate folder> <other gate folder>")
    sys.exit(1 if compare(sys.argv[1], sys.argv[2]) else 0)
