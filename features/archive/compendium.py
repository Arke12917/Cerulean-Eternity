# Which collectible documents an account owns, per chapter.

import os

import state_store
import gamedata

# The compendium tables, which pair each collectible item with its menu entry.
DATA = gamedata.read_json(os.path.join(gamedata.DATA_DIR, "compendium.json"))

# Battle item id -> the id of its entry in the chapter collection menu, as the game config pairs them.
BATTLE_TO_COLLECTION = {int(k): v for k, v in DATA["battle_to_collection"].items()}
# Collectible NPC id -> the battle item that NPC hands the player.
FIXED_DROP_ITEMS = {int(k): v for k, v in DATA["fixed_drop_items"].items()}


# The battle item that the collectible NPC `npc_id` hands the player, or None when it hands none.
def fixed_drop_item(npc_id):
    return FIXED_DROP_ITEMS.get(npc_id)


# The collection menu entry of the battle item `battle_item_id`, or None when it has none.
def collection_for_item(battle_item_id):
    return BATTLE_TO_COLLECTION.get(battle_item_id)


# The collection entries the account owns, in the form the game receives, ordered by id.
# The menu shows an entry as unlocked only when it is in this list, and `red_status` is its red dot.
def list_payload(account_id: str) -> list:
    return [{"id": cid, "red_status": bool(v.get("red"))} for cid, v in sorted(state_store.get_compendium(account_id).items())]
