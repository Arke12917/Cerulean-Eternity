# Builds gate/data/skill_levels.json: what each skill level costs to raise and which breakthrough it needs.
# The tables come from the client's own config, read through configtree.py; the file is written below the gate folder that build.py names.
from typing import Any, Dict
import json
import os

import configtree

# The file this builder writes.
OUT = os.path.join(configtree.ROOT, "gate", "data", "skill_levels.json")


# The skill table: {"max_raw": the highest trained level, "skills": {skill id: {level: [breakthrough needed, {item: count}]}}}.
# The game takes the cost of going from level L to L+1 from row L of the skill's table (its ConsumeList and NeedBreak).
# Rows with no cost (the levels above the trained maximum, which only potential gives) are left out.
def build() -> Dict[str, Any]:
    common = configtree.load_table("XLS/commcfg/commcfg.lua")
    levels = configtree.load_table("XLS/buddy/buddy_skill_level.lua")
    skills = {}
    for skill, rows in levels.items():
        costed = {}
        for row in rows.values():
            cost = {str(entry["id"]): entry["count"] for entry in (row.get("ConsumeList") or {}).values()}
            if cost:
                costed[str(row["Lv"])] = [row.get("NeedBreak") or 0, cost]
        if costed:
            skills[str(skill)] = costed
    return {"max_raw": common["SkillVirtualMaxLevel"]["value"], "skills": skills}


if __name__ == "__main__":
    data = build()
    with open(OUT, "w", encoding="utf-8") as handle:
        json.dump(data, handle, sort_keys=True, separators=(",", ":"))
    print(len(data["skills"]), "skills, max trained level", data["max_raw"], "->", OUT)
