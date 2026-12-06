# The reward window the game shows when items are given.

from core.connection import Connection

# Where a reward came from, as the game is told (its SYSTEM_TYPE list):
NO_SOURCE = 0       # no source: the usual reward window at once
FROM_SIGN_IN = 1    # the monthly sign-in: the game waits for the sign-in animation first
FROM_FRIENDS = 2    # friendship gifts
FROM_COMMISSION = 14           # a Field Station commission
FROM_CHEST_COMMISSION = 18     # a chest commission: the game shows its treasure chest window
FROM_BATTLE_PASS = 17    # battle pass rewards: its own reward panel
# "No bag entry": the game only needs the item and count to show it.
NO_BAG_ID = 0


# One line of the reward window; `uuid` names the new weapon or bag entry when there is one.
def entry(item_id: int, count: int, uuid: int = NO_BAG_ID) -> dict:
    return {"id": item_id, "count": count, "uuid": uuid}


# Shows `entries` in the reward window. A failure is only logged: the items are already given.
def show(player: Connection, entries: list, source: int = NO_SOURCE) -> None:
    try:
        player.push("gs2c_award_record", {"award_list": entries, "source_system_id": source})
    except Exception as error:
        player.log(f"[gate] gs2c_award_record push failed: {error}")


# Several (item, count) rewards with each item's counts added together, in item order.
def merged(rewards: list) -> list:
    totals: dict = {}
    for item, count in rewards:
        totals[item] = totals.get(item, 0) + count
    return sorted(totals.items())
