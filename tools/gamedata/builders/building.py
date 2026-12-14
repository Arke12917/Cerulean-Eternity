# Builds the Babel Tower hub's building files (levels and unlock conditions, the factory, the field station adventures) from the client's building tables.
# Each file is listed in FILES below with the function that reads its parts (see filesbuild.py).
from typing import Any, Callable, Dict

import awards
import configtree
import filesbuild
import recipes
from filesbuild import listed


# {condition id: {type, param (when it has one), value}} of the conditions that `ids` name.
def conditions(ids: Any) -> Any:
    table = configtree.load_table("XLS/condition/condition.lua")
    out: Dict[str, Any] = {}
    for key in sorted(ids):
        row = table[key]
        entry: Dict[str, Any] = {"type": row["Type"]}
        if listed(row["Param"])[0]:
            entry["param"] = listed(row["Param"])[0]
        entry["value"] = row["Value"]
        out[str(key)] = entry
    return out


# The condition ids that the buildings' levels and the factory's slots name.
def building_condition_ids() -> Any:
    found = set()
    for rows in configtree.load_table("XLS/building/building_level.lua").values():
        for row in listed(rows):
            found.update(listed(row.get("Condition")))
    found.update(row["Condition"] for row in configtree.load_table("XLS/building/building_factory.lua").values() if row.get("Condition"))
    return found


# {building id: {id, levels}}: each level's unlock conditions, its cost, and the building it needs (and that building's level).
def building_levels() -> Any:
    out: Dict[str, Any] = {}
    for key, rows in sorted(configtree.load_table("XLS/building/building_level.lua").items()):
        levels = {}
        for row in sorted(listed(rows), key=lambda row: row["Level"]):
            entry = {"level": row["Level"], "condition": listed(row.get("Condition")), "cost_item": row.get("ConsumeItemId"), "cost_count": row.get("ConsumeItemCount")}
            if row.get("BuildingUnlockMap"):
                entry["requires_building_type"] = row["BuildingUnlockMap"]["BuildingType"]
                entry["requires_building_level"] = row["BuildingUnlockMap"]["Level"]
            levels[str(row["Level"])] = entry
        out[str(key)] = {"id": key, "levels": levels}
    out["_conditions"] = conditions(building_condition_ids())
    return out


# The factory's production slots and what each one needs.
def factory_slots() -> Any:
    return [{"id": row["Id"], "condition": row["Condition"]} for _, row in sorted(configtree.load_table("XLS/building/building_factory.lua").items())]


# {material id: how fast and how much the factory makes of it at the building level that unlocks it}.
def factory_materials() -> Any:
    return {str(key): {"id": key, "building_level": row["BuildingLevel"], "capacity": listed(row["Capacity"])[0], "speed": listed(row["Speed"])[0],
                       "speed_unit": listed(row["LevelInfo"])[0]["SpeedUnit"], "speed_up_duration": listed(row["SpeedUpDuration"])[0], "time_unit": listed(row["TimeUnit"])[0]}
            for key, row in sorted(configtree.load_table("XLS/building/building_factory_material.lua").items())}


# The field station adventure kinds: how many clues, when they refresh, and how many tasks of which quality each building level offers.
def adventure_types() -> Any:
    return [{"type": row["Type"], "clue_count": row["ClueCount"], "flush_day": row["FlushDay"], "flush_type": row["FlushType"], "levels": listed(row["Level"]),
             "task_count_by_level": [listed(counts) for counts in listed(row["TaskCount"])]}
            for _, row in sorted(configtree.load_table("XLS/building/building_adventure_type.lua").items())]


# The adventure tasks: the award, the quality, the story, the teams it limits, its unlock condition and chain event, the limits it puts on the squad, and the award's first item.
def adventure_tasks() -> Any:
    out = []
    for key, row in sorted(configtree.load_table("XLS/building/building_adventure_task.lua").items()):
        items = awards.award_items(row["AwardGroup"])[0] if row.get("AwardGroup") else None
        out.append({"id": key, "award_group": row.get("AwardGroup"), "quality": row["Quality"], "story_id": row["StoryId"], "team_limit_id": listed(row["TeamLimitId"]),
                    "condition": listed(row["Condition"]) if row.get("Condition") else None, "chain_centre_event_id": row.get("ChainCentreEventId"),
                    "limit_info": recipes.as_dumped(row["LimitInfo"]) if row.get("LimitInfo") else None, "award_items": items})
    return out


# The quality tiers: how many characters a task of that quality needs, how long it takes and its ratios.
def adventure_quality_tiers() -> Any:
    return [{"quality": row["Quality"], "buddy_count": row["BuddyCount"], "time_hours": row["Time"], "ratio": listed(row["Ratio"])}
            for _, row in sorted(configtree.load_table("XLS/building/building_adventure_task_quality.lua").items())]


# The clues: their award and its first item, quality, weight, how long they last and the characters that make them likelier.
def adventure_clues() -> Any:
    return {str(key): {"id": key, "award_id": row["AwardId"], "quality": row["Quality"], "weight": row["Weight"], "valid_time": row["VaildTime"],
                       "add_weight_buddy": listed(row["AddWeightBuddy"]), "award_items": awards.award_items(row["AwardId"])[0]}
            for key, row in sorted(configtree.load_table("XLS/building/building_clue.lua").items())}


# The squad limits tasks can put (kind and arguments).
def adventure_buddy_limits() -> Any:
    return {str(key): {"type": row["Type"], "arg": listed(row["Arg"])} for key, row in sorted(configtree.load_table("XLS/building/building_buddy_limit.lua").items())}


# The files and their parts: {file below gate/: {top-level key: reader}}; the quoted file names at the start of the lines are what build.py lists as this module's outputs.
FILES: Dict[str, Dict[str, Callable[[], Any]]] = {
    "data/building_levels.json": {"": building_levels},
    "data/building_factory.json": {"slots": factory_slots, "materials": factory_materials},
    "data/building_adventure.json": {"types": adventure_types, "tasks": adventure_tasks, "quality_tiers": adventure_quality_tiers, "clues": adventure_clues,
                                     "buddy_limits": adventure_buddy_limits},
}


# Builds every file of FILES; returns how many were written.
def build() -> int:
    return filesbuild.write_files(FILES)


if __name__ == "__main__":
    print(build(), "building files")
