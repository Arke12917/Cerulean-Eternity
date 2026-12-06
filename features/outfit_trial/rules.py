# The outfit trials, their two rewards and how each stands.

import os
from typing import Optional

import gamedata
from core import claim_states

# The two reward slots in the claim message ("activity_arg"): the item reward, and the outfit some trials add.
ITEM_REWARD = 1      # what the screen's main claim button (BtnRecive) sends
OUTFIT_REWARD = 2    # what its second claim button (BtnWeaponRecive) sends


# {activity id: trial} from the game's data: its stage, item rewards and, for some, an outfit ("second_award_item").
# It is empty, with a warning, if the file cannot be read.
def _load() -> dict:
    path = os.path.join(gamedata.DATA_DIR, "skin_tryout.json")
    try:
        return {int(key): trial for key, trial in gamedata.read_json(path)["activities"].items()}
    except Exception as error:
        print(f"[gate] WARNING: could not load {path}: {error}; Outfit Trial claim will be inert")
        return {}


# Every outfit trial by its activity id.
TRIALS = _load()


# Why this slot cannot be claimed, or None. `claimed` lists the claimed slots; `passed` whether the stage was passed.
def refusal(trial: dict, slot, claimed, passed: bool) -> Optional[str]:
    if slot == OUTFIT_REWARD and trial.get("second_award_item") is None:
        return "has no second award"
    if slot not in (ITEM_REWARD, OUTFIT_REWARD):
        return f"bad activity_arg={slot}"
    if slot in claimed:
        return f"arg={slot} already claimed"
    if not passed:
        return f"trial episode {trial['episode_id']} not passed yet"
    return None


# The states of (the item reward, the outfit). A trial without an outfit always shows that slot as not earned.
def reward_states(trial: dict, passed: bool, claimed: set) -> tuple[int, int]:
    items = claim_states.of(passed, ITEM_REWARD in claimed)
    if trial.get("second_award_item") is None:
        return items, claim_states.UNCOMPLETE
    return items, claim_states.of(passed, OUTFIT_REWARD in claimed)
