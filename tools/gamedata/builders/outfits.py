# Builds gate/data/outfits.json: which item ids are outfits and the reward of every character's affection levels.
# The tables come from the client's own config, read through configtree.py; the file is written below the gate folder that build.py names.
# ranges: the item.award_type rows for buddy_fashion / equip_fashion / main_scene_fashion (how the client itself tells what an id is).
# affection: buddy.buddy_favorability_lv[buddy][lv] -> award.award_group -> award rows.
# The backport characters' rows were copied over from others, so two generic rules apply on top (each use is listed in "adjusted"):
# a level that hands out another character's outfit gives the generic level's reward instead, and a character's own affection outfit that no level names is added to the most common outfit level.
from typing import Any, Dict, List
import collections
import json
import os
import re

import configtree

# The file this builder writes.
OUT = os.path.join(configtree.ROOT, "gate", "data", "outfits.json")
# The raw config table that holds the English text of the outfits' descriptions.
TEXT_TABLE = "assets/lua/xls/multilingual/multilingual_en.txt"
# One entry of a language table: its key and its text.
ENTRY = re.compile(r'\["([^"]+)"\]="((?:[^"\\]|\\.)*)"')
# The English description the game gives an outfit that a character's affection level rewards.
AFFECTION_TEXT = "Obtained from character affection rewards."
# The TabName of each outfit kind in item.award_type, by the name this file gives the kind.
KIND_TABS = (("buddy", "buddy_fashion"), ("weapon", "equip_fashion"), ("scene", "main_scene_fashion"))
# What the file says about itself.
COMMENT = ("Config-derived by tools/gamedata/builders/outfits.py (see its header for the two rules behind \"adjusted\"). ranges = which item ids are outfits "
           "(item.award_type); affection = reward of each favor level per character (\"0\" = a character without its own table).")


# The [item, count] list that the award group `group_id` gives.
def group_items(group_id: int, groups: Dict[Any, Any], awards: Dict[Any, Any]) -> List[List[int]]:
    items = []
    for _, member in sorted((groups.get(group_id) or {}).items()):
        row = awards.get(member)
        if member and row:
            items.append([int(row["ItemId"]), int(row.get("Num") or row.get("Limit") or 1)])
    return items


# {level: [[item, count], ...]} of one favorability table `table` (a dict of rows, each with its level and award group).
def level_rows(table: Dict[Any, Any], groups: Dict[Any, Any], awards: Dict[Any, Any]) -> Dict[int, List[List[int]]]:
    out = {}
    for row in table.values():
        if isinstance(row, dict) and "Lv" in row and row.get("AwardGroupId"):
            out[int(row["Lv"])] = group_items(row["AwardGroupId"], groups, awards)
    return out


# Builds the file.
def build() -> Dict[str, Any]:
    texts = {key: value for key, value in ENTRY.findall(configtree.text(TEXT_TABLE).decode("utf-8", "replace"))}
    award_types = configtree.load_table("XLS/item/award_type.lua")
    fashions = configtree.load_table("XLS/buddy/buddy_fashion.lua")
    buddies = configtree.load_table("XLS/buddy/buddy.lua")
    favor = configtree.load_table("XLS/buddy/buddy_favorability_lv.lua")
    groups = configtree.load_table("XLS/award/award_group.lua")
    awards = configtree.load_table("XLS/award/award.lua")
    ranges = {}
    for row in award_types.values():
        for tag, name in KIND_TABS:
            if row.get("TabName") == name:
                ranges[tag] = [int(row["IdBegin"]), int(row["IdEnd"])]
    assert len(ranges) == len(KIND_TABS), ranges
    owner = {key: int(row["BuddyId"]) for key, row in fashions.items()}
    initial = {int(row.get("FashionInitId") or 0) for row in buddies.values()}
    affection_outfits: Dict[int, List[int]] = collections.defaultdict(list)
    for key, row in sorted(fashions.items()):
        if key not in initial and texts.get(str(row.get("GetDesc") or ""), "").strip() == AFFECTION_TEXT:
            affection_outfits[owner[key]].append(key)
    generic = level_rows(favor[0], groups, awards)
    is_buddy_outfit = lambda item: ranges["buddy"][0] <= item <= ranges["buddy"][1]
    outfit_levels = collections.Counter(lv for b in favor if b for lv, items in level_rows(favor[b], groups, awards).items() if any(is_buddy_outfit(i) for i, _ in items))
    outfit_level = outfit_levels.most_common(1)[0][0]
    affection: Dict[str, Any] = {}
    adjusted: List[str] = []
    for b in sorted(x for x in favor if x):
        table = level_rows(favor[b], groups, awards)
        for lv in sorted(table):
            foreign = [i for i, _ in table[lv] if is_buddy_outfit(i) and owner.get(i) != b]
            if foreign:
                table[lv] = [e for e in table[lv] if e[0] not in foreign] or generic.get(lv, [])
                adjusted.append("buddy %d lv%d: dropped another character's outfit %s" % (b, lv, foreign))
        for item in affection_outfits.get(b, []):
            if not any(item == e[0] for items in table.values() for e in items):
                table[outfit_level] = table.setdefault(outfit_level, []) + [[item, 1]]
                adjusted.append("buddy %d lv%d: added own affection outfit %d (its row does not name it)" % (b, outfit_level, item))
        affection[str(b)] = {str(lv): items for lv, items in sorted(table.items())}
    affection["0"] = {str(lv): items for lv, items in sorted(generic.items())}
    return {"_comment": COMMENT, "ranges": ranges, "affection": affection, "adjusted": adjusted}


if __name__ == "__main__":
    data = build()
    with open(OUT, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, indent=1)
    print(len(data["affection"]) - 1, "characters ->", OUT)
