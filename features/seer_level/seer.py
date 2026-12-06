# Account level and experience.

import os

import state_store
import gamedata

# The Seer level tables, taken from the game's own config.
_PATH = os.path.join(gamedata.DATA_DIR, "seer_levels.json")
# The Seer level rows, the systems that open at a level and the one-time reward of each level.
DATA = gamedata.read_json(_PATH)

# Level -> its row of the game's player upgrade table.
LEVELS = {r["level"]: r for r in DATA["levels"]}
# The highest Seer level, which is the last row of the table.
MAX_LEVEL = max(LEVELS)
# Level -> the experience needed to leave it.
NEED_EXP = {lv: r["need_exp"] for lv, r in LEVELS.items()}
# System id -> the Seer level at which it opens, for the systems whose only condition is that level.
SYS_LEVELS = {int(k): int(v) for k, v in DATA["sys_open_levels"].items()}
# System id -> the story node that opens it once finished (condition type 1083 of the game's system table).
SYS_NODES = {int(k): int(v) for k, v in DATA.get("sys_open_nodes", {}).items()}
# The item id of Seer experience: any grant of this item raises the level.
EXP_ITEM = 1
# Journey id -> its row, the one-time reward of a Seer level.
JOURNEY = {r["id"]: r for r in DATA["journey"]}
# The states of a journey reward: not reached yet, reached and not claimed, and claimed.
# They are the game's own states 0, 1 and 2.
JOURNEY_UNCOMPLETE, JOURNEY_COMPLETE, JOURNEY_GAINED = 0, 1, 2


# The Seer level and experience of the account, as a table with "lv" and "exp".
def load(account_id: str) -> dict:
    return state_store.get_seer(account_id, NEED_EXP, MAX_LEVEL)


# The Seer level in an already loaded `profile`, 1 for an account that never gained any experience.
def level_in_profile(profile: dict) -> int:
    return int((profile.get("seer") or {}).get("lv") or 1)


# Adds `amount` experience to the account, raising its level as far as the experience reaches, and gives the new state.
def add_exp(account_id: str, amount: int) -> dict:
    return state_store.add_seer_exp(account_id, int(amount), NEED_EXP, MAX_LEVEL)


# Sets the account to the level `lv` with `exp` experience, and gives the new state.
def set_level(account_id, lv, exp: int = 0):
    return state_store.set_seer(account_id, int(lv), int(exp), NEED_EXP, MAX_LEVEL)


# The ids of the systems still closed at the level `lv`, sorted.
def open_systems(lv: int) -> list:
    return sorted(sid for sid, need in SYS_LEVELS.items() if lv < need)


# The ids of the systems that finishing the story node `node` opens, sorted.
def systems_opened_by_node(node: int) -> list:
    return sorted(sid for sid, opening in SYS_NODES.items() if opening == int(node))


# The ids of the systems that open when the level goes from `old_lv` to `new_lv`, sorted.
def newly_open_systems(old_lv: int, new_lv: int) -> list:
    return sorted(sid for sid, need in SYS_LEVELS.items() if old_lv < need <= new_lv)


# The ids of the journey rewards the account has claimed, as a set.
def journey_claimed(account_id: str) -> set:
    return set(state_store.get_journey_claimed(account_id))


# The state of the journey reward `row` for an account at level `lv` that has claimed the ids in `claimed`.
def journey_state(row: dict, lv: int, claimed: set) -> int:
    if row["id"] in claimed:
        return JOURNEY_GAINED
    return JOURNEY_COMPLETE if lv >= row["level"] else JOURNEY_UNCOMPLETE


# The journey rewards in the form the game lists them, each with its level and its state for the account.
def journey_levels(account_id: str) -> list:
    lv, claimed = load(account_id)["lv"], journey_claimed(account_id)
    return [{"level": i, "state": journey_state(r, lv, claimed)} for i, r in sorted(JOURNEY.items())]


# Claims the journey reward `journey_id`, giving (0, the items) when it was reached and not yet claimed.
# Gives (1, an empty list) for an unknown reward or one that is not claimable.
def journey_claim(account_id: str, journey_id: int) -> tuple:
    row = JOURNEY.get(int(journey_id))
    if row is None or journey_state(row, load(account_id)["lv"], journey_claimed(account_id)) != JOURNEY_COMPLETE:
        return 1, []
    state_store.mark_journey_claimed(account_id, row["id"])
    return 0, [tuple(x) for x in row["items"]]


# The ids of the journey rewards that the level going from `old_lv` to `new_lv` reaches, sorted.
def journeys_reached(old_lv: int, new_lv: int) -> list:
    return sorted(i for i, r in JOURNEY.items() if old_lv < r["level"] <= new_lv)
