# The story rewards and how each stands.

import os
from typing import Optional

import gamedata
from core import claim_states

# A reward that is a weapon; the other kind is a bag item.
WEAPON_AWARD = "weapon"


# The rewards from the game's data, each unlocked by finishing one story stage; empty (with a warning) if unreadable.
def _load() -> list:
    path = os.path.join(gamedata.DATA_DIR, "activity_journey.json")
    try:
        return gamedata.read_json(path)["journeys"]
    except Exception as error:
        print(f"[gate] WARNING: could not load {path}: {error}; Memory of Babel Tower's claim list will be empty")
        return []


# Every story reward, in the game's order.
JOURNEYS = _load()


# The reward with this id, or None.
def find(journey_id: Optional[int]) -> Optional[dict]:
    return next((journey for journey in JOURNEYS if journey["id"] == journey_id), None)


# One reward's state: claimed, ready (its stage is finished) or not yet.
def state_of(journey: dict, finished_nodes: set, claimed: set) -> int:
    return claim_states.of(journey["node_id"] in finished_nodes, journey["id"] in claimed)
