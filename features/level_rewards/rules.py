# The Seer level rewards.

import os
from typing import Optional

import gamedata

# The event's activity number, used if its file cannot be read.
DEFAULT_ACTIVITY_ID = 7


# (activity id, reward rows) from the game's data; each row is a Seer level and its items.
# If the file cannot be read there are no rows, and a warning is printed.
def _load() -> tuple[int, list]:
    path = os.path.join(gamedata.DATA_DIR, "level_welfare.json")
    try:
        data = gamedata.read_json(path)
        return data["activity_id"], data["levels"]
    except Exception as error:
        print(f"[gate] WARNING: could not load {path}: {error}; Vision Expansion's reward list will be empty")
        return DEFAULT_ACTIVITY_ID, []


# The activity number the game puts in this screen's messages, and the reward rows.
ACTIVITY_ID, LEVELS = _load()


# The reward row with this id, or None.
def find(reward_id: Optional[int]) -> Optional[dict]:
    return next((row for row in LEVELS if row["id"] == reward_id), None)
