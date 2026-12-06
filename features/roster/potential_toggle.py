# Per-character potential on/off switches, as stored and as used in combat.

from typing import Optional
import netdisk_seri
import state_store

# The kind of the game's saved blob that holds the switches (1 settings, 2 first-charge popup, 3 guide recover, 4 these).
SAVE_TYPE = 4
# The most potentials a character has, so a switch never counts higher than that.
MAX_POTENTIALS = 6


# How many potentials, counted from the first, each character has switched on, as a table from character to count.
# A character with no entry has all of them on.
# It is empty when nobody is logged in or the saved switches cannot be read.
def limits(account_id: str) -> dict:
    if not account_id:
        return {}
    try:
        for entry in state_store.load_netdisk(account_id):
            if entry["type"] == SAVE_TYPE:
                table = netdisk_seri.unpack(entry["pack_string"])
                if isinstance(table, dict):
                    return {int(k): int(v) for k, v in table.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
    except Exception:
        pass
    return {}


# The step between the packed position values below, which hold the count of active potentials above the position.
POS_STRIDE = 100


# The switches that were fixed for the infinite run in progress, in the same form as `limits`.
def run_limits(account_id):
    return state_store.get_infinite_pot(account_id)


# How many potentials of the character `buddy_id` count in combat: the advance in effect, less the first level.
# `table` holds the switches when the caller already has them.
def active_count(account_id: str, buddy_id: int, table: Optional[dict] = None) -> int:
    prog = state_store.get_buddy_progress(account_id, buddy_id)
    return max(0, effective_advance(account_id, buddy_id, prog["advance"], table) - 1)


# The position `pos` of a hero with the count of its active potentials added above it; the position alone when `count` is None.
def pack_pos(pos: int, count: int) -> int:
    return int(pos) if count is None else int(pos) + POS_STRIDE * (int(count) + 1)


# The advance level of `buddy_id` that drives its potential effects, once the switched-off potentials are taken away.
# The stored advance does not change, so the menus keep showing the real one.
# It is `advance` itself when the character has no switch or the table cannot be read.
def effective_advance(account_id: str, buddy_id: int, advance: int, table: Optional[dict] = None) -> int:
    try:
        advance = int(advance)
        n = (limits(account_id) if table is None else table).get(int(buddy_id))
        if n is None:
            return advance
        return max(1, min(advance, 1 + max(0, min(MAX_POTENTIALS, n))))
    except Exception:
        return advance
