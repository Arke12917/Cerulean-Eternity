# Builds gate/data/placeholder_items.json: the ids of the game's developer placeholder items, which an account must never hold.
# The tables come from the client's own config, read through configtree.py; the file is written below the gate folder that build.py names.
from typing import Any, Dict
import json
import os
import re

import configtree

# The file this builder writes.
OUT = os.path.join(configtree.ROOT, "gate", "data", "placeholder_items.json")
# The English name the game gives the placeholder items (a note to its own staff).
PLACEHOLDER_TEXT = "Don't put items in"
# The raw config table that holds the English text of the items.
TEXT_TABLE = "assets/lua/xls/multilingual/multilingual_en.txt"
# One entry of a language table: its key and its text.
ENTRY = re.compile(r'\["(\d+)"\]="((?:[^"\\]|\\.)*)"')


# The ids of the items whose name is the placeholder text.
def build() -> list:
    text = configtree.text(TEXT_TABLE).decode("utf-8", "replace")
    names = {key for key, value in ENTRY.findall(text) if value == PLACEHOLDER_TEXT}
    items = configtree.load_table("XLS/item/item.lua")
    return sorted(row["Id"] for row in items.values() if str(row.get("Name")) in names)


if __name__ == "__main__":
    ids = build()
    with open(OUT, "w", encoding="utf-8") as handle:
        json.dump({"items": ids}, handle)
    print(len(ids), "placeholder items", ids, "->", OUT)
