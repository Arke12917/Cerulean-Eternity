# Gifts every account is given once, at its next login.

from typing import Callable

import state_store
from core.connection import Connection
from features.inventory import data as inventory_data

REROLL_ITEM = 37    # the item that re-rolls an Ancient Mark
SEAL_GIFT = 20000   # Seals of Fate in each of the two Seal of Fate gifts
# (name the account remembers the gift by, item, amount), given in this order.
GIFTS = (("seal_of_fate_20k_v1", inventory_data.SEAL_OF_FATE, SEAL_GIFT),
         ("seal_of_fate_20k_v2", inventory_data.SEAL_OF_FATE, SEAL_GIFT),
         ("ancient_mark_reroll_20_v2", REROLL_ITEM, 20),
         ("ancient_mark_reroll_30_v1", REROLL_ITEM, 30))


# Gives the player each gift not given yet, sending the currencies after each one.
def give_pending(player: Connection, push_currencies: Callable[[], None]) -> None:
    for name, item, amount in GIFTS:
        if state_store.grant_res_once(player.account_id, name, item, amount):
            player.log(f"[gate] one-time grant {name}: {amount} of item {item} for {player.account_id}")
            push_currencies()
