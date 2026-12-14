# Builds the ancient mark (puzzle) files and the outfit trial file from the client's config tables.
# Each file is listed in FILES below with the function that reads its parts (see filesbuild.py).
from typing import Any, Callable, Dict

import awards
import configtree
import filesbuild
import recipes
from filesbuild import listed

# The condition type "the buddy's break level and level are at least these" (parameters: buddy, break level, level).
BUDDY_LEVEL_CONDITION = 1071
# The condition id the client uses for a board that is never open.
NEVER_OPEN = 999


# {mark item id: its quality, attribute count and group, shape, decompose award, refine item and count, and its English name}.
def marks() -> Any:
    language = recipes.language_table()
    return {str(key): {"Quality": row["Quality"], "AttrCount": row["AttrCount"], "AttrGroupId": row["AttrGroupId"], "GraphID": row["GraphID"], "DecomposeAwardId": row["DecomposeAwardId"],
                       "CanRefine": row["CanRefine"], "Name": language.get(str(row["Name"]), row["Name"]), "RefineItemId": row["RefineItemId"], "RefineItemCount": row["RefineItemCount"]}
            for key, row in sorted(configtree.load_table("XLS/buddy/buddy_puzzle.lua").items())}


# {attribute row id: attribute, kind, value, group and weight}.
def attrs() -> Any:
    return {str(key): {name: row[name] for name in ("AttrId", "AttrType", "AttrValue", "GroupId", "Weight")} for key, row in sorted(configtree.load_table("XLS/buddy/buddy_puzzle_attr.lua").items())}


# {quality: {shape id: [item, count]}}: what raising a mark of that shape to the quality costs.
def up_quality() -> Any:
    return {str(quality): {str(graph): [row["ConsumeItemId"], row["ConsumeItemCount"]] for graph, row in sorted(rows.items())}
            for quality, rows in sorted(configtree.load_table("XLS/buddy/buddy_puzzle_up_quality.lua").items())}


# {decompose award id: [item, count]} of the awards the marks name.
def decompose() -> Any:
    return {str(key): awards.award_items(key)[0] for key in sorted({row["DecomposeAwardId"] for row in configtree.load_table("XLS/buddy/buddy_puzzle.lua").values()})}


# {shape id: {rotation: [[x, y]]}}: the cells of each board and piece shape; the client's third axial value is left out (it follows from the first two).
def graphs() -> Any:
    return {str(key): {str(rotation): [listed(cell)[:2] for cell in listed(cells)] for rotation, cells in sorted(row.items(), key=lambda item: int(item[0]))}
            for key, row in sorted(configtree.load_table("XLS/buddy/buddy_puzzle_graph.lua").items())}


# {buddy id: {condition id, board shape}} of the characters that have a board.
def area_open() -> Any:
    return {str(key): {"condition": listed(row["Condition"])[0], "graph": listed(row["GraphID"])[0]} for key, row in sorted(configtree.load_table("XLS/buddy/buddy_puzzle_area_open.lua").items())}


# {condition id: the buddy, break level and level it needs} of the board conditions that are not "never".
def unlock_conditions() -> Any:
    conditions = configtree.load_table("XLS/condition/condition.lua")
    out = {}
    for row in area_open().values():
        condition = conditions.get(row["condition"])
        if row["condition"] != NEVER_OPEN and condition and condition["Type"] == BUDDY_LEVEL_CONDITION:
            buddy, break_level, level = listed(condition["Param"])[:3]
            out[str(row["condition"])] = {"buddy": buddy, "break_lv": break_level, "lv": level, "type": condition["Type"]}
    return out


# {trial id: the stage, the buddy, the award items and the second award's item (None when there is no second award)} of the outfit trials.
def skin_trials() -> Any:
    out = {}
    for key, row in sorted(configtree.load_table("XLS/activity/buddy_fashion_probation.lua").items()):
        second = awards.award_items(row["SecondAwardGroupId"]) if row.get("SecondAwardGroupId") else []
        out[str(key)] = {"episode_id": row["EpisodeId"], "buddy_id": row["BuddyId"], "award_items": awards.award_items(row["AwardGroupId"]), "second_award_item": second[0][0] if second else None}
    return out


# The files and their parts: {file below gate/: {top-level key: reader}}; the quoted file names at the start of the lines are what build.py lists as this module's outputs.
FILES: Dict[str, Dict[str, Callable[[], Any]]] = {
    "data/puzzle_cfg.json": {"marks": marks, "attrs": attrs, "up_quality": up_quality, "decompose": decompose},
    "data/puzzle_grid.json": {"graphs": graphs, "area_open": area_open, "unlock_conditions": unlock_conditions},
    "data/skin_tryout.json": {"activities": skin_trials},
}


# Builds every file of FILES; returns how many were written.
def build() -> int:
    return filesbuild.write_files(FILES)


if __name__ == "__main__":
    print(build(), "puzzle files")
