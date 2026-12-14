# Builds gate/data/avatar_buddies.json: which character each avatar belongs to; an avatar not in the table belongs to no character.
# The tables come from the client's own config, read through configtree.py; the file is written below the gate folder that build.py names.
from typing import Any, Dict
import json
import os

import configtree

# The file this builder writes.
OUT = os.path.join(configtree.ROOT, "gate", "data", "avatar_buddies.json")


# {avatar item id: character id} for the avatars that belong to a character.
def build() -> Dict[str, int]:
    rows = configtree.load_table("XLS/player/player_avatar.lua")
    return {str(row["Id"]): row["BuddyID"] for row in rows.values() if row.get("BuddyID")}


if __name__ == "__main__":
    data = build()
    with open(OUT, "w", encoding="utf-8") as handle:
        json.dump({"avatars": data}, handle, sort_keys=True)
    print(len(data), "avatars with a character ->", OUT)
