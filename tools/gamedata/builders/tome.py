# Builds the Tome of Fate (curse ring) files that are read straight from the client's activity tables: the compendium categories and rewards, the shop, the save slots.
# Each file is listed in FILES below with the function that reads its parts (see filesbuild.py).
from typing import Any, Callable, Dict

import awards
import configtree
import filesbuild
import recipes
from filesbuild import listed


# The compendium categories (collect sect words, ornaments, events, equations): type, and the task group of its collection rewards.
def illustrated_categories() -> Any:
    return [{"type": row["Type"], "reward_task_group": row["RewardTaskGroup"]} for _, row in sorted(configtree.load_table("XLS/activity/activity_curse_illustrated.lua").items())]


# The collection reward tasks of every category: the task, its group and type, its text and the number of entries to unlock.
def illustrated_tasks() -> Any:
    language = recipes.language_table()
    out = []
    for category in illustrated_categories():
        for task_id, task, condition in awards.group_tasks(category["reward_task_group"]):
            out.append({"id": task_id, "group": category["reward_task_group"], "type": category["type"], "name": language.get(str(task["Desc"]), task["Desc"]), "threshold": condition["Value"]})
    return out


# The items every collection reward gives (all share one award).
def illustrated_award_items() -> Any:
    first = illustrated_categories()[0]["reward_task_group"]
    return awards.award_items(awards.group_tasks(first)[0][1]["Award"])


# The shops: {shop id: refresh data and the slots}, the slot's price and drop taken from the shop row's lists by position.
def shops() -> Any:
    out = {}
    for key, row in sorted(configtree.load_table("XLS/activity/curse_new_shop.lua").items()):
        costs, drops = listed(row["CostType"]), listed(row["GoodDrop"])
        out[str(key)] = {"RefreshCnt": row["RefreshCnt"], "RefreshCost": row["RefreshCost"], "RefreshItem": row["RefreshItem"],
                         "slots": {str(index + 1): {"CostType": [listed(pair) for pair in listed(costs[index])], "GoodDrop": [listed(triple) for triple in listed(drops[index])]} for index in range(len(costs))}}
    return out


# The slots of the shop: the blessing each is bound to (0 for none).
def shop_slots() -> Any:
    return {str(key): {"BlessId": row.get("BlessId", 0)} for key, row in sorted(configtree.load_table("XLS/activity/curse_slot_data.lua").items())}


# {save id: how many save files, their default names, and the expiry setting} of the save slot configurations that have default names.
def save_cfg() -> Any:
    language = recipes.language_table()
    return {str(key): {"limit": row["Limit"], "default_names": [language.get(str(name), name) for name in listed(row["DefaultName"])], "time_limit": row["TimeLimit"], "time_param": row["TimeParam"]}
            for key, row in sorted(configtree.load_table("XLS/activity/curse_save.lua").items()) if listed(row["DefaultName"])}


# {episode id: its save slot configuration} of the stages that have one.
def episode_save_ids() -> Any:
    return {str(row["EpisodeId"]): row["SaveId"] for row in configtree.load_table("XLS/activity/curse_ring_config.lua").values() if row.get("SaveId")}


# The configuration ids of the stages that are one-floor boss fights started from a save file.
def quick_fight_ids() -> Any:
    return sorted(key for key, row in configtree.load_table("XLS/activity/curse_ring_config.lua").items() if row.get("IsQuickFight"))


# How many times a stage can be multiplied.
def max_multiple() -> Any:
    return next(iter(configtree.load_table("XLS/activity/curse_ring_main.lua").values()))["MaxMultiChallenge"]


# The condition types the course uses: "reach seer level N" (gates when a node can be received), "task X has been claimed" (Param[1] the task).
SEER_LEVEL, TASK_CLAIMED = 1008, 1062


# (the unlock condition id, the task it waits for) of a Condition list; (None, None) when it has none.
def claimed_before(condition_ids: Any) -> Any:
    ids = listed(condition_ids)
    if not ids:
        return None, None
    return ids[0], listed(configtree.load_table("XLS/condition/condition.lua")[ids[0]]["Param"])[0]


# The course chapters and the task each waits for.
def course_chapters() -> Any:
    return [{"id": row["Id"], "unlock_condition_id": claimed_before(row["Condition"])[0], "unlock_after_task_id": claimed_before(row["Condition"])[1]}
            for _, row in sorted(configtree.load_table("XLS/activity/activity_curse_task_chapter.lua").items())]


# The course nodes: chapter, kind (1 main, 2 side), name, task, the seer level that lets it be received and what must be claimed before it shows.
def course_nodes() -> Any:
    language = recipes.language_table()
    tasks = configtree.load_table("XLS/condition/task.lua")
    conditions = configtree.load_table("XLS/condition/condition.lua")
    out = []
    for _, row in sorted(configtree.load_table("XLS/activity/activity_curse_task_node.lua").items()):
        level = next(conditions[c]["Value"] for c in listed(tasks[row["TaskId"]]["Condition"]) if c and conditions[c]["Type"] == SEER_LEVEL)
        before = claimed_before(row["Condition"])
        out.append({"id": row["Id"], "chapter_id": row["ChapterId"], "node_type": row["NodeType"], "name": language.get(str(row["Name"]), row["Name"]), "task_id": row["TaskId"],
                    "level_required": level, "unlock_condition_id": before[0], "unlock_after_task_id": before[1]})
    return out


# The award of the course nodes, as [item id, count, limit]: the first node task that has an award names the group (all nodes share one).
def course_award_items() -> Any:
    tasks = configtree.load_table("XLS/condition/task.lua")
    award_group = next(tasks[node["task_id"]]["Award"] for node in course_nodes() if tasks[node["task_id"]].get("Award"))
    return [[int(row["ItemId"]), int(row["Num"]), int(row.get("Limit", row["Num"]))] for row in awards.award_rows(award_group)]


# How a ring's destiny chest is chosen: the drop of the ring is one drop layer (type 1) or a group of selectable layers (type 2).
DROP_LAYER, DROP_SELECT = 1, 2


# {config id: the destiny chest data of a Tome of Fate stage}: the item and count a level costs, the drop (layer or group) and its kind, the highest level, the owning group and the stage.
def destiny_rings() -> Any:
    return {str(key): {"cost_count": row.get("CostDestinyItemCount", 0), "cost_item": row.get("CostDestinyItemId", 0), "drop": row.get("DestinyLevelDrop", 0),
                       "drop_type": row.get("DestinyLevelDropType", 0), "episode": row["EpisodeId"], "max_level": row.get("MaxDestinyLevel", 0), "owning_group": row["OwningGroup"]}
            for key, row in sorted(configtree.load_table("XLS/activity/curse_ring_config.lua").items())}


# {group id: the kind of destiny level the group uses}.
def destiny_group_types() -> Any:
    return {str(key): row["Type"] for key, row in sorted(configtree.load_table("XLS/activity/curse_ring_config_group.lua").items())}


# {group id: {index: the selectable drop, when it opens, its preview award and what unlocks it}}.
def destiny_select() -> Any:
    return {str(group): {str(row["Index"]): {"begin": row.get("BeginTime", 0), "drop": row["DropId"], "show": row["ShowAwardId"], "unlock": row.get("UnlockTime", 0)} for row in listed(rows)}
            for group, rows in sorted(configtree.load_table("XLS/activity/curse_destiny_level_select_drop.lua").items())}


# The drop layers the destiny chests use: the layers rings point at directly plus the selectable ones.
def destiny_layer_ids() -> Any:
    found = {ring["drop"] for ring in destiny_rings().values() if ring["drop_type"] == DROP_LAYER and ring["drop"]}
    found.update(row["drop"] for group in destiny_select().values() for row in group.values())
    return sorted(found)


# {layer id: [kind, [[cell, chance out of 10000, count]]]}: type 1 rolls every cell on its own, type 2 picks exactly one cell by weight.
def destiny_layers() -> Any:
    table = configtree.load_table("XLS/drop/drop_layer.lua")
    return {str(layer): [table[layer]["Type"], [[cell["CellId"], cell["Probability"], cell["DropCount"]] for cell in listed(table[layer]["DropCells"])]] for layer in destiny_layer_ids()}


# {cell id: [item, least, most]} of the cells the layers use.
def destiny_cells() -> Any:
    table = configtree.load_table("XLS/drop/drop_layer_base.lua")
    used = sorted({cell[0] for _, cells in destiny_layers().values() for cell in cells})
    return {str(cell): [table[cell]["ItemId"], table[cell]["MinCount"], table[cell]["MaxCount"]] for cell in used}


# The files and their parts: {file below gate/: {top-level key: reader}}; the quoted file names at the start of the lines are what build.py lists as this module's outputs.
FILES: Dict[str, Dict[str, Callable[[], Any]]] = {
    "data/curse_illustrated_ids.json": {"categories": illustrated_categories},
    "data/curse_illustrated_tasks.json": {"award_items": illustrated_award_items, "tasks": illustrated_tasks},
    "data/curse_course.json": {"award_items": course_award_items, "chapters": course_chapters, "nodes": course_nodes},
    "data/curse_destiny_drops.json": {"cells": destiny_cells, "group_type": destiny_group_types, "layers": destiny_layers, "rings": destiny_rings, "select": destiny_select},
    "data/curse_new_shop.json": {"shop": shops, "slot": shop_slots},
    "data/curse_save_cfg.json": {"save_cfg": save_cfg, "episode_save_id": episode_save_ids, "quick_fight_config_ids": quick_fight_ids, "max_multiple": max_multiple},
}


# Builds every file of FILES; returns how many were written.
def build() -> int:
    return filesbuild.write_files(FILES)


if __name__ == "__main__":
    print(build(), "tome files")
