# Builds gate/data/combat_effectiveness/attr_tables.json: the character and weapon attribute tables the combat effectiveness score is worked out from.
# Only the attributes that combat_effectiveness/attr_coeff scores are kept. buddy[id][break stage] = {base, per-level} read from the character tables, advance[id][level],
# talent[id][level] = [attribute id, type, value], equip[weapon id][break stage] = {base, per-level}, and the highest level of each break stage.
from functools import lru_cache
from typing import Any, Dict, List

import configtree


# Attribute names the client's own attribute code uses for ids that attr_coeff scores but its attribute_define table leaves out (the first-element addition, and max_hp, another name of hp).
EXTRA_ATTRIBUTE_NAMES = {"elmeftadd1": 29, "max_hp": 4}


# The values of a table that is a list or a table keyed 1..n, in key order.
def listed(value: Any) -> List[Any]:
    return [value[k] for k in sorted(value)] if isinstance(value, dict) else list(value or [])


# {attribute name: attribute id} for the attributes attr_coeff scores.
def names() -> Dict[str, int]:
    scored = set(configtree.load_table("XLS/combat_effectiveness/attr_coeff.lua"))
    found = {row["Name"]: row["AttrId"] for row in configtree.load_table("XLS/buddy/attribute_define.lua").values() if row["AttrId"] in scored}
    found.update(EXTRA_ATTRIBUTE_NAMES)
    return dict(sorted(found.items()))


# {attribute id: value} of the scored attributes a table row has (the row names them by name).
def scored(row: Dict[str, Any], by_name: Dict[str, int]) -> Dict[str, Any]:
    return {str(attribute): row[name] for name, attribute in by_name.items() if name in row and name != "max_hp"}


# {id: {level: {"base": the base row's attributes, "per": the per-level row's attributes}}} of a base table and the table that gives the same levels' per-level growth.
def base_and_per(base_table: str, per_table: str, by_name: Dict[str, int]) -> Dict[str, Any]:
    per_rows = configtree.load_table(per_table)
    out: Dict[str, Any] = {}
    for key, rows in configtree.load_table(base_table).items():
        per_by_level = {row["Lv"]: row for row in listed(per_rows.get(key))}
        out[str(key)] = {str(row["Lv"]): {"base": scored(row, by_name), "per": scored(per_by_level.get(row["Lv"], {}), by_name)} for row in listed(rows)}
    return out


# {break stage: highest level} of a max-level table.
def max_levels(table: str) -> Dict[str, int]:
    return {str(row["BreakLv"]): row["MaxLv"] for row in configtree.load_table(table).values()}


# The whole file's content (read once: the file is written part by part).
@lru_cache(maxsize=1)
def attr_tables() -> Dict[str, Any]:
    by_name = names()
    advance = {str(key): {str(row["Lv"]): scored(row, by_name) for row in listed(rows)}
               for key, rows in configtree.load_table("XLS/buddy/buddy_upgrade_advance_attr.lua").items()}
    talent = {str(key): {str(level): [row["AttrId"], row["AttrType"], row["AttrValue"]] for level, row in sorted(rows.items())}
              for key, rows in configtree.load_table("XLS/buddy/buddy_talent_new_attr.lua").items()}
    return {"names": by_name, "buddy": base_and_per("XLS/buddy/buddy_base_attr.lua", "XLS/buddy/buddy_upgrade_attr.lua", by_name), "advance": advance, "talent": talent,
            "buddy_max_level": max_levels("XLS/buddy/buddy_max_level.lua"), "equip_max_level": max_levels("XLS/equip/equip_max_level.lua"),
            "equip": base_and_per("XLS/equip/equip_base_attr.lua", "XLS/equip/equip_upgrade_attr.lua", by_name)}
