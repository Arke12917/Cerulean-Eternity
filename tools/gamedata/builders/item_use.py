# Builds gate/data/item_use.json: what using a crate item gives (the bag's "use" message).
# The tables come from the client's own config, read through configtree.py; the file is written below the gate folder that build.py names.
from typing import Any, Dict
import json
import os

import configtree

# The file this builder writes.
OUT = os.path.join(configtree.ROOT, "gate", "data", "item_use.json")
# The item subtype where the player picks the awards ("treasure_chest_select" in XLS/item/item_subtype.lua).
SELECT = 3
# The item subtype that gives the whole group ("award_item" in the same table). Subtype 2 (random, from drop.drop_layer) is not covered.
ALL = 5
# The item type of a crate.
CRATE_TYPE = 2


# The crate table: item id -> {"mode", "group", "max_use"}, award id -> {"item", "num"}, group id -> [award ids].
def build() -> Dict[str, Any]:
    items = configtree.load_table("XLS/item/item.lua")
    awards = configtree.load_table("XLS/award/award.lua")
    groups = configtree.load_table("XLS/award/award_group.lua")
    crates = {}
    for row in items.values():
        if row.get("Type") == CRATE_TYPE and row.get("Subtype") in (SELECT, ALL) and row["Arg"].get(1):
            crates[str(row["Id"])] = {"mode": "select" if row["Subtype"] == SELECT else "all",
                                      "group": row["Arg"][1], "max_use": row["Arg"].get(2) or 0}
    wanted = {crate["group"] for crate in crates.values()}
    out_groups = {str(group): [award for award in groups[group].values() if award > 0] for group in wanted if group in groups}
    used = {award for members in out_groups.values() for award in members}
    out_awards = {str(row["Id"]): {"item": row["ItemId"], "num": row["Num"]} for row in awards.values() if row["Id"] in used}
    return {"crates": crates, "awards": out_awards, "groups": out_groups}


if __name__ == "__main__":
    data = build()
    with open(OUT, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=0, sort_keys=True)
    print(len(data["crates"]), "crates,", len(data["groups"]), "groups,", len(data["awards"]), "awards ->", OUT)
