# Tome of Fate's rings, shops, chests and save slots, from the game's tables. Both servers read these.

from typing import Optional
import gamedata


_destiny = gamedata.read_data_or_warn("curse_destiny_drops.json", "destiny chests disabled")    # chest drop tables
# The chest drop tables: per ring, the layers and cells rolled, and the choices of rings that let you pick.
DESTINY = _destiny or {}
# Ring id -> its destiny group, drop table, chest cost and highest destiny level.
DESTINY_RINGS = {int(key): ring for key, ring in _destiny["rings"].items()} if _destiny else {}
CHOOSABLE_DROP = 2    # a ring's "drop_type" when the player picks which drop its chests give
WEIGHTED_LAYER = 2    # a layer's kind when it gives one cell picked by weight; other layers roll every cell


# The destiny group a ring's chest levels count towards, or None.
def _destiny_type(config_id: int) -> Optional[int]:
    ring = DESTINY_RINGS.get(int(config_id))
    return (DESTINY.get("group_type") or {}).get(str(ring["owning_group"])) if ring else None


_rings = gamedata.read_data_or_warn("curse_ring_points.json", "Tome of Fate run routing will be empty")    # the ring stages
# Stage id -> the fight it opens: its floors (one room each), entry cost, chest settings and task cards per floor.
STAGES = {}
for _stage_id, _ring in (_rings["episodes"] if _rings else {}).items():
    _rooms = [floor["room_id"] for floor in _ring["floors"]]    # the room of each floor
    STAGES[int(_stage_id)] = dict(
        tower_id=_ring["tower_id"], floor_id=_rooms[0], room_num=0, room_id=_rooms[0], cur_tp_dir=0, floors=_rooms,
        config_id=_ring["config_id"], difficulty=_ring["difficulty"], curse_group=_ring["curse_group"],
        consume_item_id=_ring["consume_item_id"], consume_count=_ring["consume_count"],
        unlock_after_episode_id=_ring["unlock_after_episode_id"], destiny_type=_destiny_type(_ring["config_id"]),
        reward_count=_ring["reward_count"], remodeling_count=int(_ring.get("remodeling_count") or 0),
        refresh_ability_drop_ids=[int(drop) for drop in (_ring.get("refresh_ability_drop_ids") or [])],
        max_destiny_level=int(_ring.get("max_destiny_level") or 0),
        destiny_level_drop=_ring.get("destiny_level_drop"),
        floor_cards=[floor["cards"] for floor in _ring["floors"]])
STAGE_BY_RING = {stage["config_id"]: stage_id for stage_id, stage in STAGES.items()}    # ring id -> its stage

_meta = gamedata.read_data_or_warn("curse_ring_meta.json", "Tome of Fate Bless/contribute shop disabled")    # blessings and shop
# Blessing id -> its name, cost and the blessings it needs first.
BLESSINGS = {int(key): row for key, row in _meta["bless"].items()} if _meta else {}
# Shop group -> {goods id -> goods row} of the contribution shop.
CONTRIBUTION_GOODS = ({int(group): {int(row["Id"]): row for row in rows} for group, rows in _meta["good_group"].items()}
                      if _meta else {})
# Floors cleared in a run -> the destiny levels that floor adds.
DESTINY_LEVELS_PER_FLOOR = {int(row["Id"]): int(row["Grade"]) for row in _meta["destiny_level"]} if _meta else {}
CONTRIBUTION_SHOP = 101    # the contribution shop's goods group

_saves = gamedata.read_data_or_warn("curse_save_cfg.json", "Tome of Fate save slots are off") or {}    # the save slot table
# Save group id -> its slot count and whether its saves end with the week.
SAVE_GROUPS = {int(key): row for key, row in _saves.get("save_cfg", {}).items()}
# Stage id -> the save group its builds go into.
STAGE_SAVE_GROUP = {int(key): int(group) for key, group in _saves.get("episode_save_id", {}).items()}
QUICK_RING_IDS = set(_saves.get("quick_fight_config_ids") or [])    # rings cleared quickly from a saved build
MAX_QUICK_MULTIPLE = int(_saves.get("max_multiple") or 1)          # the most a quick clear can be multiplied
WEEKLY_SAVE = 1    # a save group's "time_limit" when its saves are removed at the next weekly reset

# The answers to refused requests. Only 0 is in the game's error table, so the game shows no message.
NOT_ENOUGH = 1       # not enough of what it costs
BAD_REQUEST = 2      # anything else that cannot be done

CONTRIBUTION_ITEM = 28      # the currency of the contribution shop
BLESSING_ITEM = 29          # the currency of blessings, which finishing a ring also pays
LIGHT_DUST_ITEM = 500001    # "Fate's Glowdust", the currency earned and spent inside a run
KARMA_KEY_ITEM = 11         # Key of Karma, which quick clears cost
KARMA_KEYS_PER_WEEK = 2     # keys given every Monday
KARMA_KEY_LIMIT = 99        # the most keys that can be held, the same as MaxCount of the key item in the client (patched from 10 on 2026-12-27)
MARK_BAG_LIMIT = 2000       # the most Ancient Marks an account holds, from the game's item type table
