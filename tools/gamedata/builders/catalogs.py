# Builds the small catalog and task files that are read from one or two client tables each: the item stack sizes, the new guild leader privileges and the
# "Wall Shadow's Sightings" newbie task files. Each file is listed in FILES below with the function that reads its parts (see filesbuild.py).
from typing import Any, Callable, Dict

import awards
import configtree
import filesbuild
import recipes
from filesbuild import listed

# The stack size most items have; the file lists the items whose stack is smaller.
DEFAULT_STACK = 999999


# {item id: stack size} of the items whose stack (HeapCount) is smaller than the default; a stack size of 0 is no stack limit the client uses.
def stack_sizes() -> Any:
    return {str(key): row["HeapCount"] for key, row in sorted(configtree.load_table("XLS/item/item.lua").items()) if 0 < row.get("HeapCount", 0) < DEFAULT_STACK}


# The privilege types the "new guild leader" activity (routine activity 3) uses: type -> (name in the file, the names of the privilege's Arg values in order).
PRIVILEGE_KINDS = {1001: ("clarity", ("item_id", "amount")), 1002: ("weapon_reforge", ("gold_rebate_pct", "exp_rebate_pct", "break_rebate_pct")),
                   1003: ("weapon_disassembly", ("gold_rebate_pct", "exp_rebate_pct", "break_rebate_pct")), 1005: ("starter_pack", ("gift_id",))}
# The privilege type whose Arg is a table keyed by the gift id, and whose Param is the system the button jumps to.
PRIVILEGE_GIFT = 1005


# The privileges that are on, by name: each has its id and the values of its Arg under the names above.
def privileges() -> Any:
    out = {}
    for _, row in sorted(configtree.load_table("XLS/activity/privilege.lua").items()):
        if not row["IsOn"] or row["Type"] not in PRIVILEGE_KINDS:
            continue
        name, fields = PRIVILEGE_KINDS[row["Type"]]
        arg = list(row["Arg"]) if row["Type"] == PRIVILEGE_GIFT else listed(row["Arg"])
        out[name] = {"privilege_id": row["Id"], **{field: int(value) for field, value in zip(fields, arg)}}
        if row["Type"] == PRIVILEGE_GIFT:
            out[name]["sys_jump_id"] = int(row["Param"])
    return out


# The phases of the newbie task activity: {task group id: the phase's row}.
def newbie_groups() -> Any:
    return {row["TaskGroupId"]: row for _, row in sorted(configtree.load_table("XLS/newbie/newbie_task_group.lua").items())}


# {phase: {award group, its items}}: the bonus for finishing every task of the phase.
def newbie_group_awards() -> Any:
    groups = configtree.load_table("XLS/condition/task_group.lua")
    return {str(group): {"award_group": groups[group]["Award"], "items": awards.award_items(groups[group]["Award"])} for group in newbie_groups()}


# {task id: {award id, items}}: each task's own reward.
def newbie_task_awards() -> Any:
    return {str(task_id): {"award_id": task["Award"], "items": awards.award_items(task["Award"])} for group in newbie_groups() for task_id, task, _ in awards.group_tasks(group)}


# Every task of every phase with its condition: the phase, the condition type, the target, and the condition's parameters (without the empty slots at the end).
def newbie_task_conditions() -> Any:
    out = []
    for group in newbie_groups():
        for task_id, _, condition in awards.group_tasks(group):
            params = listed(condition["Param"])
            while params and params[-1] == 0:
                params.pop()
            out.append({"id": task_id, "group": group, "type": condition["Type"], "value": condition["Value"], "params": params})
    return out


# The "Memory of Babel Tower" activity (4): its journeys in order, each with the story node that unlocks it and the first award of its group (a weapon with its character, or an item).
JOURNEY_ACTIVITY = 4
# The first id of the weapon items; every item from here to the end of the weapon range is a weapon.
WEAPON_ITEM_FIRST, WEAPON_ITEM_LAST = 2000000, 2099999


# The journeys of the activity.
def journeys() -> Any:
    conditions = configtree.load_table("XLS/condition/condition.lua")
    weapons = configtree.load_table("XLS/equip/equip.lua")
    out = []
    for _, row in sorted(configtree.load_table("XLS/activity/activity_journey.lua").items()):
        if row["ActivityId"] != JOURNEY_ACTIVITY:
            continue
        item, count = awards.award_items(row["AwardGroup"])[0]
        entry: Dict[str, Any] = {"id": row["Id"], "node_id": listed(conditions[row["Condition"]]["Param"])[0]}
        if WEAPON_ITEM_FIRST <= item <= WEAPON_ITEM_LAST:
            entry.update({"award_type": "weapon", "weapon_id": item, "buddy_id": weapons[item]["BuddyID"], "count": count})
        else:
            entry.update({"award_type": "item", "item_id": item, "count": count})
        out.append(entry)
    return out


# The condition type "a character's favor level is reached" (Param[1] the character, Value the level).
FAVOR_REACHED = 1044


# {voice id: favor level} of the voice lines that unlock at a favor level.
def voice_favor_gates() -> Any:
    conditions = configtree.load_table("XLS/condition/condition.lua")
    out = {}
    for rows in configtree.load_table("XLS/buddy/buddy_voice_client.lua").values():
        for row in listed(rows):
            condition = conditions.get(row["Condition"])
            if condition and condition["Type"] == FAVOR_REACHED:
                out[str(row["Id"])] = condition["Value"]
    return dict(sorted(out.items()))


# {character id: its voice line ids} in id order.
def voice_ids() -> Any:
    return {str(key): sorted(row["Id"] for row in listed(rows)) for key, rows in sorted(configtree.load_table("XLS/buddy/buddy_voice_client.lua").items())}


# The favor levels every character shares (the client's entry 0): level, experience to the next one, the stage's English name and the award of reaching it.
def favor_levels() -> Any:
    language = recipes.language_table()
    out = []
    for row in sorted(listed(configtree.load_table("XLS/buddy/buddy_favorability_lv.lua")[0]), key=lambda row: row["Lv"]):
        entry = {"lv": row["Lv"], "exp_to_next": row["Exp"], "stage": language.get(str(row["Stage"]), row["Stage"])}
        if row.get("AwardGroupId"):
            entry["award_group"] = row["AwardGroupId"]
        out.append(entry)
    return out


# {award group: [{id, count}]} of the awards the favor levels give.
def favor_award_groups() -> Any:
    return {str(level["award_group"]): [{"id": item, "count": count} for item, count in awards.award_items(level["award_group"])] for level in favor_levels() if "award_group" in level}


# The item type and subtype of the gift items (Type 2, Subtype 4); the first value of the item's Arg is the favor it gives.
GIFT_TYPE, GIFT_SUBTYPE = 2, 4


# {item id: favor value} of the gift items.
def item_favor_value() -> Any:
    return {str(key): listed(row["Arg"])[0] for key, row in sorted(configtree.load_table("XLS/item/item.lua").items()) if row.get("Type") == GIFT_TYPE and row.get("Subtype") == GIFT_SUBTYPE}


# The progression costs (breakthrough, advance, talent, weapon break, skill levels). The client lists them per character, weapon or skill, but the curves are the same for all of them
# (the elemental material and the skill material groups aside), so the file keeps one curve each, read from the first entry of the table.
def first_rows(table: str, need: str = "Lv") -> Any:
    rows = configtree.load_table(table)
    first = min(rows, key=lambda key: (-sum(1 for row in listed(rows[key]) if row.get(need)), key))
    return sorted(listed(rows[first]), key=lambda row: row["Lv"])


# The material tier of an item (1020 is tier 1, 1021 tier 2 ...): its position among the three break materials.
BREAK_MATERIAL_FIRST = 1020


# The character breakthrough steps (the last level, with no cost, is the end of the line and is left out) and the highest break level.
def buddy_break_curve() -> Any:
    rows = first_rows("XLS/buddy/buddy_break.lua", "Coin")
    steps = [row for row in rows if row["Coin"]]
    return {"tiers": [{"break_lv": row["Lv"], "coin": row["Coin"], "tier_item_id": listed(row["Item"])[0], "tier_item_count": listed(row["ItemCount"])[0],
                       "elem_tier": listed(row["Item"])[0] - BREAK_MATERIAL_FIRST + 1, "elem_item_count": listed(row["ItemCount"])[1]} for row in steps], "max_break_lv": rows[-1]["Lv"]}


# {character id: the elemental material of its first breakthrough}.
def buddy_elemental_items() -> Any:
    return {str(key): listed(sorted(listed(rows), key=lambda row: row["Lv"])[0]["Item"])[1] for key, rows in sorted(configtree.load_table("XLS/buddy/buddy_break.lua").items())}


# The advance cost per step (the same item count every step) and the highest advance level.
def buddy_advance_curve() -> Any:
    rows = first_rows("XLS/buddy/buddy_advance.lua")
    return {"cost_count_per_level": rows[0]["CostCnt"], "max_lv": rows[-1]["Lv"]}


# The talent steps: the break level each needs, and the highest talent level.
def buddy_talent_curve() -> Any:
    rows = first_rows("XLS/buddy/buddy_talent.lua")
    return {"need_break_by_level": {str(row["Lv"]): row["NeedBreak"] for row in rows}, "max_lv": rows[-1]["Lv"]}


# The weapon breakthrough steps (the last level has no cost).
def equip_break_curve() -> Any:
    return {"tiers": [{"break_lv": row["Lv"], "coin": row["Coin"], "item_id": listed(row["Item"])[0], "item_count": listed(row["ItemCount"])[0]}
                      for row in first_rows("XLS/equip/equip_break.lua", "Coin") if row["Coin"]]}


# {weapon quality: the common item its advance costs (none for blue)}: the item the weapons of that quality name in their advance steps.
def equip_sync_items() -> Any:
    qualities = configtree.load_table("XLS/equip/equip.lua")
    found: Dict[str, set] = {}
    for key, rows in configtree.load_table("XLS/equip/equip_advance.lua").items():
        found.setdefault(str(qualities[key]["Quality"]), set()).update(row.get("CostCommonId") for row in listed(rows) if row.get("CostCommonId"))
    return {quality: min(items) if items else None for quality, items in sorted(found.items())}


# The skill upgrade materials: the groups of three items (keyed by the first) and which group each skill uses.
def skill_item_groups() -> Any:
    table = configtree.load_table("XLS/buddy/buddy_skill_level.lua")
    groups: Dict[int, Any] = {}
    by_skill = {}
    for key, rows in sorted(table.items()):
        items = sorted({item for row in listed(rows) for item in listed(row["ItemId"])})
        groups[items[0]] = items
        by_skill[str(key)] = items[0]
    return {"groups": {str(first): items for first, items in sorted(groups.items())}, "skill_id_to_group": by_skill}


# The skill upgrade steps: the material tier of the step, how many items and how much gold it costs, read from the first skill.
def skill_cost_curve() -> Any:
    rows = first_rows("XLS/buddy/buddy_skill_level.lua")
    items = sorted({item for row in rows for item in listed(row["ItemId"])})
    return {"levels": [{"lv": row["Lv"], "tier": items.index(listed(row["ItemId"])[0]) + 1, "item_count": listed(row["ItemCount"])[0], "gold": row["GoldConsume"]}
                       for row in rows if listed(row["ItemId"])]}


# The condition types that wait for a story node: "a chapter node is finished" and "these nodes are finished" (the first parameter is the node).
NODE_CONDITIONS = (1083, 1164)


# The story node a list of condition ids waits for: the first condition that is set and waits for a node names it in its first parameter (None otherwise).
def condition_node(condition_ids: Any) -> Any:
    conditions = configtree.load_table("XLS/condition/condition.lua")
    for condition_id in listed(condition_ids):
        if condition_id and conditions[condition_id]["Type"] in NODE_CONDITIONS:
            return listed(conditions[condition_id]["Param"])[0]
    return None


# The photo album entries: id, the photo group and the story node the group waits for.
def album_entries() -> Any:
    groups = configtree.load_table("XLS/archives/album_arch_small_group.lua")
    return [{"id": row["Id"], "photo_group": row["PhotoGroup"], "node_id": condition_node(groups[row["PhotoGroup"]]["ConditionID"])}
            for _, row in sorted(configtree.load_table("XLS/archives/album_arch_list.lua").items())]


# The world dictionary entries: id and the story node the entry waits for.
def dictionary_entries() -> Any:
    return [{"id": row["Id"], "node_id": condition_node(row["ConditionID"])} for _, row in sorted(configtree.load_table("XLS/archives/dictionary_content.lua").items())]


# The enemy intel entry ids in the order the client lists them: by tag (the entry's Level: normal, elite, boss), then the higher show priority first.
def enemy_intel() -> Any:
    rows = configtree.load_table("XLS/archives/monster_arch_list.lua")
    return sorted(rows, key=lambda key: (rows[key]["Level"], -rows[key]["ShowPriority"], key))


# The story recap videos: id and the story node of the video's chapter group.
def recap_entries() -> Any:
    groups = {row["Id"]: row for rows in configtree.load_table("XLS/archives/move_video_group.lua").values() for row in listed(rows)}
    out = []
    for _, rows in sorted(configtree.load_table("XLS/archives/video_list_group.lua").items()):
        for row in listed(rows):
            out.append({"id": row["Id"], "node_id": condition_node(groups[row["groupId"]]["ConditionID"])})
    return out


# The decoration pictures: id, the chapter of the story picture (its image name starts with StoryBg<chapter>_), or the kind of the side, sub and event pictures (by id range),
# and the story node of that chapter's end (taken from the album group of the chapter); listed by chapter, then by the pictures' own priority (by id for side, sub and event pictures).
CHARTLET_KINDS = {991: "side", 992: "sub", 993: "event"}


def chartlet_entries() -> Any:
    import re
    albums = {entry["photo_group"]: entry["node_id"] for entry in album_entries()}
    out = []
    for _, row in configtree.load_table("XLS/main_scene_video/chartlet.lua").items():
        kind = CHARTLET_KINDS.get(row["Id"] // 1000)
        chapter = kind or int(re.match(r"StoryBg(\d+)_", row["Path"]).group(1))
        rank = list(CHARTLET_KINDS.values()).index(kind) + 100 if kind else chapter
        out.append((rank, row["Id"] if kind else row["Priority"], {"id": row["Id"], "chapter": chapter, "node_id": None if kind else albums.get(chapter + 1)}))
    return [entry for _, _, entry in sorted(out, key=lambda item: item[:2])]


# {box id: its box group}: which chapter nodes own the chest (the nodes' own box groups are matched against this).
def episode_box_groups() -> Any:
    return {str(key): row["BoxGroup"] for key, row in sorted(configtree.load_table("XLS/episode_box/episode_box.lua").items())}


# The kind and display kind of the "interact, then pick an option" NPCs, and the first digits of the ids of the chapter 2 ones (chapter number 2 behind the leading 1).
CHOOSE_NPC_TYPE, CHOOSE_NPC_SHOW_TYPE, CHAPTER2_NPC_PREFIX = 13, 4, "102"


# The text of an option: the client's option text is "<kind>|<label>|<hint>"; the file keeps the first two parts (empty slots stay empty).
def option_label(text: str) -> str:
    return "|".join(text.split("|")[:2]) if text else ""


# The chapter 2 choose NPCs: name, whether the NPC goes away after use, and the option and result texts in English (empty slots stay empty).
def chapter2_choose_npcs() -> Any:
    language = recipes.language_table()
    out = {}
    for key, row in sorted(configtree.load_table("XLS/npc/functional_npc.lua").items(), key=lambda item: str(item[0])):
        if row.get("Type") == CHOOSE_NPC_TYPE and row.get("ShowType") == CHOOSE_NPC_SHOW_TYPE and str(key).startswith(CHAPTER2_NPC_PREFIX):
            out[str(key)] = {"name": row["Name"], "is_remove": row["IsRemove"],
                             "event_options": [option_label(language.get(str(text), text) if text else "") for text in listed(row["EventOptions"])],
                             "event_result": [language.get(str(text), text) if text else "" for text in listed(row["EventResult"])]}
    return out


# The files and their parts: {file below gate/: {top-level key: reader}}; the quoted file names at the start of the lines are what build.py lists as this module's outputs.
FILES: Dict[str, Dict[str, Callable[[], Any]]] = {
    "data/activity_journey.json": {"journeys": journeys},
    "data/buddy_voice_favor_gates.json": {"voice_id_favor_lv": voice_favor_gates},
    "data/buddy_voice_ids.json": {"by_buddy": voice_ids},
    "data/buddy_equip_progression_costs.json": {"buddy_break_curve": buddy_break_curve, "buddy_elemental_item_tier1": buddy_elemental_items, "buddy_advance_curve": buddy_advance_curve,
                                                "buddy_talent_curve": buddy_talent_curve, "equip_break_curve": equip_break_curve, "equip_sync_item_by_quality": equip_sync_items,
                                                "skill_upgrade_item_group_by_skill_id": skill_item_groups, "skill_upgrade_cost_curve": skill_cost_curve},
    "data/album_ids.json": {"entries": album_entries},
    "data/world_dictionary_ids.json": {"entries": dictionary_entries},
    "data/enemy_intel_ids.json": {"ids": enemy_intel},
    "data/story_recap_ids.json": {"entries": recap_entries},
    "data/chartlet_ids.json": {"entries": chartlet_entries},
    "data/episode_box_groups.json": {"": episode_box_groups},
    "data/ch2_choose_npc.json": {"": chapter2_choose_npcs},
    "data/item_stack_sizes.json": {"default": lambda: DEFAULT_STACK, "sizes": stack_sizes},
    "data/guild_leader_privileges.json": {"": privileges},
    "data/newbie_task_group_awards.json": {"groups": newbie_group_awards},
    "data/newbie_task_awards.json": {"tasks": newbie_task_awards},
    "data/newbie_task_conditions.json": {"tasks": newbie_task_conditions},
}


# Builds every file of FILES; returns how many were written.
def build() -> int:
    return filesbuild.write_files(FILES)


if __name__ == "__main__":
    print(build(), "catalog files")
