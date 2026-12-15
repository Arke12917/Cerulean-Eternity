# Builds the data files that are part recipe, part small custom readers: each file's parts are listed in FILES, a part is read from recipes.json
# (the value None) or by the named function. The files are written below the gate folder that build.py names.
from typing import Any, Callable, Dict, List, Optional
import json
import os

import configtree
import recipes
import attr_tables as attribute_tables
import catalogs

# The folder the files are written to.
GATE = os.path.join(configtree.ROOT, "gate")


# Table rows as a list, whichever way the table keys them (the config tables list a single row either as the row or as a table of rows).
def rows_of(table: Dict[Any, Any]) -> list:
    return [table[key] for key in sorted(table)]


# {card id: ornament id} of the Tome of Fate cards that carry an ornament.
def card_ornaments() -> Dict[str, int]:
    cards = configtree.load_table("XLS/activity/curse_ring_card.lua")
    return {str(key): card["Ornament"] for key, card in sorted(cards.items()) if "Ornament" in card}


# The one row of the curse group table (its group ids and max values).
def curse_group() -> Dict[str, Any]:
    return recipes.as_dumped(rows_of(configtree.load_table("XLS/activity/curse_group.lua"))[0])


# {task card group number: [card ids]} from the list of groups in the task card group table.
def task_card_groups() -> Dict[str, Any]:
    groups = configtree.load_table("XLS/activity/curse_task_card_group.lua")
    return {str(number): recipes.as_dumped(group) for number, group in groups.items()}


# The Tome of Fate effects as a list in id order, each with its buff, group, weight and English description.
def effects() -> Any:
    language = recipes.language_table()
    table = configtree.load_table("XLS/activity/curse_effect.lua")
    return [{"Id": row["Id"], "BuffId": row["BuffId"], "Group": row["Group"], "Weight": row["Weight"], "Desc": language.get(str(row["Desc"]), row["Desc"])}
            for _, row in sorted(table.items())]


# {fight room group: [[room id, weight], ...]} from the fight room table (one table of rooms per group), rooms in id order.
def fight_rooms() -> Dict[str, Any]:
    return {str(group): [[row["RoomID"], row["Weight"]] for _, row in sorted(rooms.items())]
            for group, rooms in sorted(configtree.load_table("XLS/activity/curse_fight_room.lua").items())}


# {sect number: scene skill id} from the sect table.
def sect_skills() -> Dict[str, int]:
    return {str(key): row["Skill"] for key, row in sorted(configtree.load_table("XLS/activity/sect.lua").items())}


# {buff id: {"type": buff type, "arg": its arguments without the trailing zeros}} of the buffs that task cards hand out as a reward.
def reward_buffs() -> Dict[str, Any]:
    buffs = recipes.part_data("data/curse_task_reward_buffs.json", "buffs")
    for buff in buffs.values():
        while len(buff["arg"]) > 1 and buff["arg"][-1] == 0:
            buff["arg"].pop()
    return buffs


# {condition type: name} of the condition types that the kept conditions use.
def condition_types() -> Dict[str, str]:
    kinds = configtree.load_table("XLS/battle/battle_condition_type.lua")
    used = {row["type"] for row in recipes.part_data("data/curse_task_conditions.json", "conditions").values()}
    return {str(kind): kinds[kind]["Name"] for kind in sorted(used)}


# {guide id: {sort, guide_type, complete_step, jump_id}} of the guides the client binds to the fight screen; complete_step is how many steps the guide has.
def fight_guides() -> Dict[str, Any]:
    counts: Dict[int, int] = {}
    for rows in configtree.load_table("XLS/guide/guide_step.lua").values():
        for step in (rows.values() if all(isinstance(v, dict) for v in rows.values()) else [rows]):
            if step.get("ui_name") == "fight":
                counts[step["guide_id"]] = counts.get(step["guide_id"], 0) + 1
    listed = configtree.load_table("XLS/guide/ui_guide.lua")["fight"]
    return {str(row["id"]): {"sort": row["sort"], "guide_type": row["guide_type"], "complete_step": counts.get(row["id"], 0), "jump_id": row["jump_id"]}
            for row in rows_of(listed)}


# The attributes that hold a character's ultimate energy (TEAM_SKILL_ENERGY) and the team's combo energy (COMBINE_ENERGY).
ENERGY_ATTRS = (108, 159)
# The magic logic types: 14 changes an attribute, 34 recovers one over the levels of a skill.
MAGIC_CHANGE, MAGIC_RECOVER = 14, 34


# {magic id: how it changes an energy attribute}: the attribute, its value per level, whether the value is fixed or a ratio, whether it adds or replaces,
# and the attribute (and fixed part) a ratio scales by and the limit it is capped at. Recovery magics are the ones of logic type 34 on the ultimate energy.
def energy_magics() -> Dict[str, Any]:
    found = {}
    for key, row in sorted(configtree.load_table("XLS/magic/magic.lua").items()):
        logic = row.get("logic") or {}
        kind = {MAGIC_CHANGE: "change", MAGIC_RECOVER: "recovery"}.get(logic.get("type"))
        if kind is None or logic.get(1) not in ENERGY_ATTRS or (kind == "recovery" and logic[1] != ENERGY_ATTRS[0]):
            continue
        ratio = logic.get(5) or {}
        limit = logic.get(6) or {}
        found[str(key)] = {"kind": kind, "attr": logic[1], "vals": recipes.as_dumped(logic[2]), "value_type": logic[3], "set_type": logic[4],
                           "ratio_attr": ratio.get(1, 0) if isinstance(ratio, dict) else ratio, "ratio_fixed_part": ratio.get(2, 0) if isinstance(ratio, dict) else 0,
                           "limit_value": limit.get(1, 0), "limit_divide": limit.get(2, 0)}
    return found


# The fight type of a Tome of Fate stage in chapter.chapter_point (CURSE_RING).
CURSE_RING_FIGHT = 8
# The condition type "clear episode X" (Param[1] is the episode).
CONDITION_CLEAR_EPISODE = 1024
# The difficulty a curse_ring_config row names (DifficultyNum) as the file writes it.
RING_DIFFICULTY = {1: "Normal", 2: "Hard"}


# The values of a table that is a list or a table keyed 1..n, in key order.
def listed(value: Any) -> List[Any]:
    return [value[k] for k in sorted(value)] if isinstance(value, dict) else list(value or [])


# One floor's cards in board order. A card names the board positions it can take (PosList: one, or two mirrored ones); cards that name the same positions
# take them in id order (the lowest id the lowest position), and the board runs by position, left to right.
def ring_board(cards: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    groups: Dict[Any, List[Dict[str, Any]]] = {}
    for card in cards:
        groups.setdefault(tuple(sorted(listed(card["PosList"]))), []).append(card)
    placed = [(slot, card["Id"], card) for positions, members in groups.items() for slot, card in zip(positions, sorted(members, key=lambda c: c["Id"]))]
    return [card for _, _, card in sorted(placed, key=lambda item: item[:2])]


# {episode id: the Tome of Fate stage}: its configuration row, the stage it unlocks after, and its floors with their cards; and the stages left out
# (fight type 8 with no configuration row, or whose tower has no floor data).
def ring_stages() -> Any:
    configs = configtree.load_table("XLS/activity/curse_ring_config.lua")
    points = configtree.load_table("XLS/chapter/chapter_point.lua")
    towers = configtree.load_table("XLS/activity/rings_of_curse_ring_by_tower.lua")
    conditions = configtree.load_table("XLS/condition/condition.lua")
    language = recipes.language_table()
    cards: Dict[int, List[Dict[str, Any]]] = {}
    for card in configtree.load_table("XLS/activity/curse_ring_card.lua").values():
        cards.setdefault(card["RingId"], []).append(card)
    episodes: Dict[str, Any] = {}
    for config in sorted(configs.values(), key=lambda row: row["Id"]):
        point = points.get(config["EpisodeId"])
        if point is None or point["FightType"] != CURSE_RING_FIGHT or point["FightId"] not in towers:
            continue
        unlock = None
        for condition_id in listed(config.get("Condition")):
            condition = conditions.get(condition_id)
            if condition and condition["Type"] == CONDITION_CLEAR_EPISODE:
                unlock = listed(condition["Param"])[0]
        floors = [{"floor_num": ring["Sort"], "room_id": ring["StartRoomId"], "ring_id": ring["Id"],
                   "cards": [{"id": card["Id"], "type": card["Type"], "pos_list": listed(card["PosList"]), "curse_value": card["CurseValue"], "arg": listed(card["Arg"]),
                             "ability": card.get("Ability", 0), "equation_drop_id": card.get("EquationDropId", 0)} for card in ring_board(cards.get(ring["Id"], []))]}
                  for ring in sorted(listed(towers[point["FightId"]]), key=lambda row: row["Sort"])]
        episodes[str(config["EpisodeId"])] = {
            "episode_id": config["EpisodeId"], "config_id": config["Id"], "tower_id": point["FightId"], "difficulty": RING_DIFFICULTY[config["DifficultyNum"]],
            "curse_group": config["CurseGroup"], "consume_item_id": config.get("ConsumeId") or None, "consume_count": config.get("ConsumeCount", 0),
            "unlock_after_episode_id": unlock, "destiny_level_drop": config.get("DestinyLevelDrop"), "max_destiny_level": config.get("MaxDestinyLevel", 0),
            "reward_count": config.get("RewardCount", 0), "remodeling_count": config.get("RemodelingCount", 0),
            "refresh_ability_drop_ids": listed(config.get("RefreshAbilityDropId")), "floors": floors}
    left_out = sorted(key for key, point in points.items() if point["FightType"] == CURSE_RING_FIGHT and str(key) not in episodes)
    return left_out, episodes


# The stages the Tome of Fate leaves out.
def ring_excluded() -> Any:
    return ring_stages()[0]


# The Tome of Fate stages with their floors and cards.
def ring_episodes() -> Any:
    return ring_stages()[1]


# The talent multipliers in the order the client lists them (a plain list of numbers).
def talent_coeff() -> Any:
    return listed(configtree.load_table("XLS/combat_effectiveness/talent_coeff.lua"))


# The CN client's config folder (clientconfig.py writes it below the working folder when `extract` is given the CN assets), or "" when there is none.
CN_FOLDER = "cn"
# The value of every advance coefficient the Global config gives a character it has not finished: the table lists the backported characters with 1 at each advance.
ADVANCE_PLACEHOLDER = 1


# `rows` ({character id: {"Coeff": [...], "Id": id}}) with the coefficients of every character whose row is only placeholders replaced by the row of `cn_rows` (the same shape),
# unless the CN row is only placeholders too.
def fill_placeholder_rows(rows: Dict[str, Any], cn_rows: Dict[str, Any]) -> Dict[str, Any]:
    for key, row in cn_rows.items():
        if key in rows and set(rows[key]["Coeff"]) == {ADVANCE_PLACEHOLDER} and set(row["Coeff"]) != {ADVANCE_PLACEHOLDER}:
            rows[key] = dict(rows[key], Coeff=row["Coeff"])
    return rows


# The rows of the advance coefficient table at `path` below the working folder, {character id: {"Coeff": [...], "Id": id}}.
def advance_rows(path: str) -> Dict[str, Any]:
    return {str(key): {"Coeff": recipes.as_dumped(row["Coeff"]), "Id": row["Id"]} for key, row in sorted(configtree.load_table(path).items())}


# The power coefficient of each advance (1 to 7) of every character.
# The Global table has only the placeholder 1 at every advance for a character that was added to Global later (Balalaika, 1001025), where the CN client's table has her real
# coefficients (88.8 to 142.1). The client uses the real ones in its own power number, so a placeholder row is replaced by the CN row when the CN config was extracted
# and its row is not a placeholder too (Sistine, 1001028, is one in both and stays 1).
def advance_coeff() -> Any:
    table = "XLS/combat_effectiveness/advance_coeff.lua"
    rows = advance_rows(table)
    if os.path.exists(os.path.join(configtree.WORK, CN_FOLDER, table)):
        rows = fill_placeholder_rows(rows, advance_rows(CN_FOLDER + "/" + table))
    return rows


# The files and their parts: {file below gate/: {top-level key: reader (None = the recipe of that key)}}; a file whose only key is "" is the reader's value itself.
FILES: Dict[str, Dict[str, Optional[Callable[[], Any]]]] = {
    "data/curse_card_ornament.json": {"card_ornament": card_ornaments},
    "data/curse_group.json": {"group": curse_group},
    "data/curse_effect.json": {"effects": effects},
    "data/curse_fight_room.json": {"groups": fight_rooms},
    "data/curse_sect_skill.json": {"sects": sect_skills},
    "data/curse_task_conditions.json": {"conditions": None, "types": condition_types},
    "data/curse_task_reward_buffs.json": {"buffs": reward_buffs},
    "data/guide_fight_ui.json": {"guides": fight_guides},
    "data/curse_ring_points.json": {"excluded_points": ring_excluded, "episodes": ring_episodes},
    "data/combat_effectiveness/attr_tables.json": {"names": lambda: attribute_tables.attr_tables()["names"], "buddy": lambda: attribute_tables.attr_tables()["buddy"],
                                                    "advance": lambda: attribute_tables.attr_tables()["advance"], "talent": lambda: attribute_tables.attr_tables()["talent"],
                                                    "buddy_max_level": lambda: attribute_tables.attr_tables()["buddy_max_level"],
                                                    "equip_max_level": lambda: attribute_tables.attr_tables()["equip_max_level"], "equip": lambda: attribute_tables.attr_tables()["equip"]},
    "data/combat_effectiveness/talent_coeff.json": {"": talent_coeff},
    "data/combat_effectiveness/advance_coeff.json": {"": advance_coeff},
    "data/favor_system.json": {"levels": catalogs.favor_levels, "award_groups": catalogs.favor_award_groups, "item_favor_value": catalogs.item_favor_value, "favorite_gift": None},
    "data/energy_magics.json": {"magics": energy_magics},
    "data/curse_task_card.json": {"task_card": None, "task_card_group": task_card_groups},
}


# Builds every file of FILES; returns how many were written.
def build() -> int:
    for name, parts in FILES.items():
        if "" in parts:
            data = parts[""]()
        else:
            data = {wrap: (reader() if reader else recipes.part_data(name, wrap)) for wrap, reader in parts.items()}
        path = os.path.join(GATE, name.replace("/", os.sep))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=1)
    return len(FILES)


if __name__ == "__main__":
    print(build(), "mixed files")
