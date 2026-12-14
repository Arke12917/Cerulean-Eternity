# Builds gate/data/gift_shop_awards.json: every recharge.gift_shop row the Gift Shop can list, with what it gives and what it costs.
# The tables come from the client's own config, read through configtree.py; the file is written below the gate folder that build.py names.
from typing import Any, Dict, List, Optional
import json
import os
import re

import configtree

# The file this builder writes.
OUT = os.path.join(configtree.ROOT, "gate", "data", "gift_shop_awards.json")
# The raw config table that holds the English text of the gifts' names.
TEXT_TABLE = "assets/lua/xls/multilingual/multilingual_en.txt"
# One entry of a language table: its key and its text.
ENTRY = re.compile(r'\["([^"]+)"\]="((?:[^"\\]|\\.)*)"')
# The condition type "the Seer Level is at least Value"; the only condition type a gift uses.
SEER_LEVEL_CONDITION = 1008
# How a gift's ResetType is named in the file: 1 daily, 2 weekly, 3 monthly; any other value means the gift is bought once, ever.
RESET_NAMES = {1: "daily", 2: "weekly", 3: "monthly"}
# What the file says about itself.
COMMENT = ("Every recharge.gift_shop row (config-derived by tools/gamedata/builders/gift_shop.py from the served luaconfig). "
           "items = award.award_group -> award rows; reset_type daily / weekly / monthly (ResetType 1-3, roll over at the daily reset hour / 05:00 UTC), else lifetime; "
           "cost = [item, count] spent from the res list (item 5 Rune Stone, seeded in state_store.DEFAULT_RES_AMOUNTS); seer_level = unlock condition (Type 1008); "
           "sdk = priced in real money by the client, granted here without payment (lua #96 routes the buy button to c2gs_gift_shop_buy).")


# The English texts of the language table, key -> text.
def english() -> Dict[str, str]:
    return {key: value for key, value in ENTRY.findall(configtree.text(TEXT_TABLE).decode("utf-8", "replace"))}


# The items a gift gives: [item id, count] for each award of its award group.
def gift_items(award_id: int, groups: Dict[Any, Any], awards: Dict[Any, Any]) -> List[List[int]]:
    items = []
    for award in (groups.get(award_id) or {}).values():
        row = awards.get(award)
        if award and row:
            items.append([int(row["ItemId"]), int(row["Num"])])
    return items


# One gift of the file, from its config row `row`.
def build_gift(row: Dict[str, Any], texts: Dict[str, str], groups: Dict[Any, Any], awards: Dict[Any, Any], conditions: Dict[Any, Any]) -> Dict[str, Any]:
    name = str(row.get("Name") or "")
    gift: Dict[str, Any] = {"name": texts.get(name, name), "buy_limit": int(row.get("BuyLimit") or 1), "items": gift_items(row["AwardID"], groups, awards)}
    if int(row.get("ResetType") or 0) in RESET_NAMES:
        gift["reset_type"] = RESET_NAMES[int(row["ResetType"])]
    if row.get("CostItem"):
        gift["cost"] = [int(row["CostItem"]), int(row["CostItemNum"])]
    if row.get("Condition"):
        condition = conditions[row["Condition"]]
        assert condition["Type"] == SEER_LEVEL_CONDITION, ("unexpected condition type", row["Id"], condition)
        gift["seer_level"] = int(condition["Value"])
    if "sdkkey" in row:
        gift["sdk"] = True
        if int(float(row.get("ShowPrice") or 0)):
            gift["price"] = int(float(row["ShowPrice"]))
    gift["page"] = int(row.get("Paging") or 0)
    return gift


# Writes the file.
def main() -> None:
    shop = configtree.load_table("XLS/recharge/gift_shop.lua")
    groups = configtree.load_table("XLS/award/award_group.lua")
    awards = configtree.load_table("XLS/award/award.lua")
    conditions = configtree.load_table("XLS/condition/condition.lua")
    texts = english()
    gifts = {str(gid): build_gift(shop[gid], texts, groups, awards, conditions) for gid in sorted(shop)}
    with open(OUT, "w", encoding="utf-8", newline="\n") as handle:
        json.dump({"_comment": COMMENT, "gifts": gifts}, handle, ensure_ascii=False, indent=1)
    print(len(gifts), "gifts ->", OUT)


if __name__ == "__main__":
    main()
