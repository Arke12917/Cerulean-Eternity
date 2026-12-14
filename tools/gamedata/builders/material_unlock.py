# Builds gate/data/material_unlock.json: when each resource (material) stage opens and when it may be swept.
# The tables come from the client's own config, read through configtree.py; the file is written below the gate folder that build.py names.
from typing import Any, Dict
import json
import os

import configtree

# The file this builder writes.
OUT = os.path.join(configtree.ROOT, "gate", "data", "material_unlock.json")
# The condition type of "this stage has N stars" (cond_new_material_star_finish on the client).
STAR_CONDITION_TYPE = 1095


# {stage list number: {"open_episode": the stage that must be cleared first (0 for none), "open_star": its stars needed,
# "sweep_stars": the stars this stage needs before it can be swept}}.
def build() -> Dict[str, Any]:
    stages = configtree.load_table("XLS/chapter/new_material_epi.lua")
    conditions = configtree.load_table("XLS/condition/condition.lua")
    result = {}
    for row in stages.values():
        sweep = conditions.get(row.get("SweepOpenCondition")) or {}
        stars = sweep["Param"][2] if sweep.get("Type") == STAR_CONDITION_TYPE else 0
        result[str(row["Id"])] = {"open_episode": row.get("OpenEpiID") or 0, "open_star": row.get("OpenEpiStar") or 0,
                                  "sweep_stars": stars}
    return result


if __name__ == "__main__":
    data = build()
    with open(OUT, "w", encoding="utf-8") as handle:
        json.dump({"stages": data}, handle, sort_keys=True)
    print(len(data), "stages ->", OUT)
