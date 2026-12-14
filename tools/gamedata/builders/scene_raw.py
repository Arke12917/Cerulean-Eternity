# Builds gate/data/room_events/raw/<folder>.<scene id>.json: the scene script of each room the server plays, as the client's own scene_logic table.
# Which scenes: the names listed in expected_files.txt under data/room_events/raw (the rooms of the story chapters); each is read from raw/scene_logic/<folder>/<scene id>.txt.
# The table is written the way the server reads it: a table keyed 1..n is a list, anything else an object keyed by the key's text;
# the one exception is "FinishiConditionDict" (the game's spelling), whose keys are the condition numbers and which stays an object even when they run 1..n.
from typing import Any, Dict, List
import json
import os

import configtree

# The list of files the server needs, one path per line, relative to gate/.
EXPECTED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "expected_files.txt")
# The part of a path that the scene files share.
PREFIX = "data/room_events/raw/"
# The key that stays an object even when its keys run 1..n.
KEEP_OBJECT = "FinishiConditionDict"
# The folder the files are written to.
OUT = os.path.join(configtree.ROOT, "gate", "data", "room_events", "raw")


# The scene file names (like "Sc0102.10120101.json") that the server needs.
def scene_names() -> List[str]:
    with open(EXPECTED, encoding="utf-8") as handle:
        return sorted(line.strip()[len(PREFIX):] for line in handle if line.strip().startswith(PREFIX))


# `value` the way it is written: a table keyed 1..n becomes a list, any other table an object; `keep_object` leaves a 1..n table as an object.
def as_written(value: Any, keep_object: bool = False) -> Any:
    if not isinstance(value, dict):
        return value
    if not keep_object and value and sorted(value, key=str) == sorted(range(1, len(value) + 1), key=str) and all(isinstance(k, int) for k in value):
        return [as_written(value[i]) for i in range(1, len(value) + 1)]
    return {str(k): as_written(v) for k, v in value.items()}


# Builds every scene file whose source table is in the client's config; returns how many were written.
def build() -> int:
    os.makedirs(OUT, exist_ok=True)
    count = 0
    for name in scene_names():
        folder, scene_id = name[: -len(".json")].split(".", 1)
        source = "raw/scene_logic/%s/%s.txt" % (folder.lower(), scene_id)
        if not os.path.exists(os.path.join(configtree.WORK, source)):
            print("no scene table for", name)
            continue
        table = configtree.load_table(source)
        data: Dict[str, Any] = {str(k): as_written(v, k == KEEP_OBJECT) for k, v in table.items()}
        with open(os.path.join(OUT, name), "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=1)
        count += 1
    return count


if __name__ == "__main__":
    print(build(), "scene files")
