# The Minesweeper event's table and the game's tile, item and state numbers.

import os

import gamedata

PATH = os.path.join(gamedata.DATA_DIR, "minesweeper.json")    # the event's whole table
TABLE = gamedata.read_json(PATH)    # a missing table stops the server at startup

ACTIVITY_ID = TABLE["activity_id"]    # the event's number in its messages
ROWS, COLS = TABLE["misc"]["row"], TABLE["misc"]["col"]    # a floor's size
HP_MAX = TABLE["misc"]["stamina_limit"]    # the stamina a run starts with and can be healed up to
REPEAT_COST = TABLE["misc"]["repeat_buddy_stamina"]    # stamina a battle costs per character already used on the floor
BASE_FLOOR = TABLE["activity"]["base_floor"]    # the last floor of the base mode (on the list of unused things)
CHAPTERS = {chapter["id"]: chapter for chapter in TABLE["chapters"]}    # difficulty tiers by id
TILES = {int(key): row for key, row in TABLE["grids"].items()}    # tile id -> its type and settings
BLESSINGS = {int(key): row for key, row in TABLE["blesses"].items()}    # blessing id -> quality, skills, repeats
QUALITY_LIMITS = {int(key): count for key, count in TABLE["bless_qualities"].items()}    # quality -> most held
BATTLES = {battle["epi_id"]: battle for battle in TABLE["battles"]}    # battle stage -> its fight

# A tile's state, as the game's grid state list.
HIDDEN, SHOWN, USED = 0, 1, 2
# Tile types, from the game's GRID_TYPE list.
EMPTY, ENTRANCE, EXIT, ITEM, MONSTER, BOSS, BLESSING, SHOP = range(8)
BATTLE_TILES = (MONSTER, BOSS)    # the tiles won by fighting
# What an item tile gives, from the game's ITEM_TYPE list.
ITEM_GOLD, ITEM_HEALTH, ITEM_SCORE = 1, 2, 3
# What a shop item gives.
SHOP_GOLD, SHOP_HEALTH, SHOP_SCORE, SHOP_BLESSING = 1, 2, 3, 4
ENTRANCE_TILE = 1          # the tile id of an entrance, placed when a floor's layout has none
ENTRANCE_COLUMNS = 3       # an entrance goes in the first three columns, an exit in the last three
TOP_SKILL_LEVEL = 6        # the highest level a blessing's skill reaches when the same one is held several times
# The answers to refused requests. Only 0 is in the game's error table, so the game shows no message.
REFUSED = 1            # the tile cannot be used that way
CANNOT_TAKE = 2        # a full blessing slot, or a shop item already bought or too dear
NO_BLESSING_SLOT = 3   # the shop's blessing has no free slot
MONSTERS_LEFT = 4      # the exit stays shut while revealed monsters remain
