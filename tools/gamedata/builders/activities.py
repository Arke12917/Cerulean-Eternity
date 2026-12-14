# Builds the data files of the activity minigames (fishing, barbecue stall, Enki's escape and the like) from the client's config tables.
# Each file is listed in FILES below with the function that reads its parts; the files are written below the gate folder that build.py names.
from typing import Any, Callable, Dict
import json
import os

import awards
import configtree
import recipes

# The folder the files are written to.
GATE = os.path.join(configtree.ROOT, "gate")


# {activity id: {activity_id, mail_id, task_group_id}} of the fishing game.
def fish_game() -> Dict[str, Any]:
    return {str(key): {"activity_id": row["ActivityId"], "mail_id": row["MailId"], "task_group_id": row["TaskGroupId"]}
            for key, row in configtree.load_table("XLS/activity/fish_game.lua").items()}


# The fishing stages in id order; a stage unlocks after the stage named in front_episode_id (null for the first).
def fish_stages() -> Any:
    language = recipes.language_table()
    table = configtree.load_table("XLS/activity/fish_game_stage.lua")
    return [{"id": row["Id"], "activity_id": row["ActivityId"], "duration": row["Duration"], "front_episode_id": row.get("FrontEpisodeId"),
             "name": language.get(str(row["Name"]), row["Name"]), "star_score": recipes.as_dumped(row["StarScore"])}
            for _, row in sorted(table.items())]


# The reward of each fishing task: "clear stage N" tasks (condition type 1187) and "N three-star stages" tasks (type 1186).
def fish_task_awards() -> Dict[str, Any]:
    group = configtree.load_table("XLS/activity/fish_game.lua")
    found: Dict[str, Any] = {}
    for task_id, task, condition in awards.group_tasks(next(iter(group.values()))["TaskGroupId"]):
        entry: Dict[str, Any] = {"award_id": task["Award"]}
        if condition["Type"] == 1187:
            entry.update({"stage_id": condition["Param"][2], "kind": "clear_stage"})
        else:
            entry.update({"star3_count": condition["Value"], "kind": "three_star_count"})
        entry["items"] = awards.award_items(task["Award"])
        found[str(task_id)] = entry
    return found


# The barbecue stall: its activity number, episodes (the tutorial stage is the one whose own activity is not the stall's), tasks and station upgrades.
BARBECUE = 36
# The activity number the client gives the one-time tutorial stage of the stall (its GUIDE_STAGE_ID episode).
TUTORIAL_ACTIVITY = 999


# The stall's episodes in the order the client shows them, with the one-time tutorial stage (listed under a different activity number, TUTORIAL_ACTIVITY).
def barbecue_episodes() -> Any:
    rows = [row for row in configtree.load_table("XLS/activity/barbecue_stall_episode.lua").values() if row["ActivityId"] in (BARBECUE, TUTORIAL_ACTIVITY)]
    out = []
    for row in sorted(rows, key=lambda row: row["Order"]):
        entry = {"id": row["Id"], "order": row["Order"], "front_episode_id": row.get("FrontEpisodeId", 0), "target_score": row.get("TargetScore")}
        if row["ActivityId"] == TUTORIAL_ACTIVITY:
            entry["is_tutorial"] = True
        out.append(entry)
    return out


# The condition types of the stall's tasks: clearing an episode once, and a total score.
BARBECUE_KINDS = {1188: ("clear_episode", {"episode_id": 2}), 1189: ("cumulative_score", {"threshold": "Value"})}
# The condition types of the Babel Tower hub's tasks: Field Station quests, building level, owning an item.
BUILDING_KINDS = {1150: ("adventure_complete", {"dispatch_type": 1, "threshold": "Value"}), 1132: ("building_level", {"building_type": 1, "threshold": "Value"}),
                  1152: ("own_item", {"item_id": 1, "threshold": "Value"})}
# The condition types of the Tome of Fate's weekly tasks: chests opened, battle cards completed, floors cleared.
WEEK_KINDS = {1136: ("chest_opened", {"threshold": "Value"}), 1137: ("battle_card_complete", {"threshold": "Value"}), 1138: ("floor_clear", {"threshold": "Value"})}


# The task group the barbecue stall file names and its tasks.
def barbecue_tasks() -> Any:
    return awards.task_entries(333, BARBECUE_KINDS, recipes.language_table())


# The stall's upgrade steps in id order.
def barbecue_upgrades() -> Any:
    return [{"id": row["Id"], "sys_id": row["EffectSys"], "limitation_lv": row["LimitationLv"], "cost_item": row["CostItem"], "cost_count": row["CostCount"], "after_grade": row["UpdateAfterGrade"]}
            for _, row in sorted(configtree.load_table("XLS/activity/barbecue_stall_sys_update.lua").items())]


# The Babel Tower hub's task group and tasks.
def building_tasks() -> Any:
    return awards.task_entries(30200, BUILDING_KINDS, recipes.language_table())


# The Tome of Fate's weekly task group and tasks.
def week_tasks() -> Any:
    return awards.task_entries(80030, WEEK_KINDS, recipes.language_table())


# Enki's escape: the activity row, and the stages with the task and award each unlocks.
def enki_activity() -> Dict[str, Any]:
    return next(iter(configtree.load_table("XLS/activity/kitten_escape_task.lua").values()))


# The Enki stages in order: the stage before it, the task of the same position in the task group, and that task's award group.
def enki_stages() -> Any:
    activity = enki_activity()
    stages = next(iter(configtree.load_table("XLS/activity/kitten_escape.lua").values()))
    tasks = awards.group_tasks(activity["TaskGroup"])
    return [{"id": row["Id"], "front_id": row.get("FrontGameId"), "task_id": tasks[index][0], "award_group": tasks[index][1]["Award"]}
            for index, (_, row) in enumerate(sorted(stages.items(), key=lambda item: item[1]["Order"]))]


# {award group: items} of every stage's award.
def enki_award_items() -> Dict[str, Any]:
    return {str(stage["award_group"]): awards.award_items(stage["award_group"]) for stage in enki_stages()}


# The level rewards (activity 7): each reward's id, the seer level that unlocks it and its items.
def level_welfare_levels() -> Any:
    rows = sorted((row for row in configtree.load_table("XLS/activity/level_welfare.lua").values()), key=lambda row: row["Id"])
    return [{"id": row["Id"], "level": row["Level"], "items": awards.award_items(row["AwardGroupId"])} for row in rows]


# The activity number the level rewards are listed under.
def level_welfare_activity() -> Any:
    return next(iter(configtree.load_table("XLS/activity/level_welfare.lua").values()))["ActivityId"]


# The activity number of the new-player seven-day sign-in.
SEVEN_SIGNIN = 1006


# The seven days: the day, the number the client sends to claim it (the row's id), and the first item of the day's award.
def seven_signin_days() -> Any:
    rows = sorted(listed(configtree.load_table("XLS/activity/activity_sign_in.lua")[SEVEN_SIGNIN]), key=lambda row: row["SignDay"])
    return [{"day": row["SignDay"], "claim_id": row["Id"], "item_id": awards.award_item(row["AwardId"])[0], "item_count": awards.award_item(row["AwardId"])[1]} for row in rows]


# How many days the sign-in lasts (the client's common value).
def seven_signin_period() -> Any:
    return configtree.load_table("XLS/commcfg/commcfg.lua")["NewbieSignInPeriod"]["value"]


# The values of a table that is a list or a table keyed 1..n, in key order.
def listed(value: Any) -> Any:
    return [value[k] for k in sorted(value)] if isinstance(value, dict) else list(value or [])


# The summer event dungeon: its task group, and the condition types of its tasks (clear the stage of the task's first listed point once; earn coins in total).
VERSION_EPISODE_GROUP = 332
VERSION_EPISODE_KINDS = {1178: ("clear_point", {"point_id": 1}), 1121: ("earn_coins", {"threshold": "Value"})}


# The summer event dungeon's tasks.
def version_episode_tasks() -> Any:
    return awards.task_entries(VERSION_EPISODE_GROUP, VERSION_EPISODE_KINDS, recipes.language_table())


# The map and the first room of the stage a fight id plays: the tower's first floor names a floor table, whose first map group entry is the map, whose first room (RoomNum 1) names the room.
def stage_map_and_room(fight_id: int) -> Any:
    floor = listed(configtree.load_table("raw/tower.txt")[fight_id]["FloorGroup"])[0]
    map_id = listed(listed(configtree.load_table("raw/tower_floor.txt")[listed(floor)[0]]["MapGroup"])[0])[0]
    room = configtree.load_table("raw/tower_map_connect/%d.txt" % map_id)["RoomDic"][1]
    return map_id, room["LogicNum"]


# The summer event dungeon's three stage slots: the first stage of each difficulty group, with the stage's own fight data and the first item of its award.
def version_episode_stages() -> Any:
    language = recipes.language_table()
    points = configtree.load_table("XLS/chapter/chapter_point.lua")
    first: Dict[int, Any] = {}
    for key, row in sorted(configtree.load_table("XLS/activity/version_episode_group.lua").items()):
        first.setdefault(row["Group"], (key, row))
    out = []
    for group in sorted(first):
        key, row = first[group]
        point = points[key]
        award_group = listed(point["AwardId"])[0]
        item_id, count = awards.award_items(award_group)[0]
        out.append({"point_id": key, "name": language.get(str(point["PointName"]), point["PointName"]), "difficulty": language.get(str(row["DifficultyDesc"]), row["DifficultyDesc"]),
                    "fight_id": point["FightId"], "map_id": stage_map_and_room(point["FightId"])[0], "room_id": stage_map_and_room(point["FightId"])[1], "recom_fight_val": point["RecomFightVal"],
                    "fight_cost": listed(point["FightCost"]), "award_group": award_group, "reward": {"item_id": item_id, "count": count}})
    return out


# The weapon activity (Vulcan's Grace), its number: the client's gold_equip row names the task group, the weapon group to pick from, and how many tasks unlock the pick.
VULCANS_GRACE = 40


# The weapon activity's row.
def gold_equip() -> Any:
    return configtree.load_table("XLS/activity/gold_equip.lua")[VULCANS_GRACE]


# The weapons the player may pick from: every weapon of the activity's group (in id order), and the ones flagged Special (the two shown in the preview carousel, by priority).
def gold_equip_weapons(special: bool) -> Any:
    rows = [row for _, row in sorted(configtree.load_table("XLS/activity/gold_equip_group.lua")[listed(gold_equip()["EquipGroupId"])[0]].items())]
    if special:
        return [row["EquipId"] for row in sorted(rows, key=lambda row: row["Priority"]) if row.get("Special")]
    return [row["EquipId"] for row in rows]


# The activity's tasks: each one's id, condition type, parameters (without the empty slots at the end) and target.
def gold_equip_tasks() -> Any:
    out = []
    for task_id, _, condition in awards.group_tasks(gold_equip()["TaskGroupId"]):
        params = listed(condition["Param"])
        while params and params[-1] == 0:
            params.pop()
        out.append({"id": task_id, "type": condition["Type"], "param": params, "target": condition["Value"]})
    return out


# The shooting game (Anchirp! Strike!), its activity number; the generation group the server always uses (the client names 1-7, a weekly rotation the server does not follow);
# and what each counting task counts, by condition type: Clarity spent (1027), field missions finished (1150).
SHOOTING_GAME = 33
SHOOTING_GROUP_USED = 1
SHOOTING_COUNTERS = {1027: "clarity", 1150: "commissions"}


# The shooting game's row of the client.
def shooting_game() -> Any:
    return configtree.load_table("XLS/routine_activity/shooting_game.lua")[SHOOTING_GAME]


# The targets of the generation group, as the client lays them out (each row is repeated Count times, in Sort order): type, quality, the award (0 for the two moving kinds, which have none) and its items.
def shooting_targets() -> Any:
    rows = sorted(listed(configtree.load_table("XLS/routine_activity/shooting_game_generate.lua")[SHOOTING_GROUP_USED]), key=lambda row: row["Sort"])
    return [{"type": row["Type"], "quality": row["Quality"], "award_id": row.get("AwardId", 0), "items": [awards.award_item(row["AwardId"])] if row.get("AwardId") else []}
            for row in rows for _ in range(row["Count"])]


# The shooting game's tasks: the three groups the client lists (the daily login one, the Clarity ones, the field mission ones), each with its tasks.
def shooting_tasks() -> Any:
    tasks = configtree.load_table("XLS/condition/task.lua")
    conditions = configtree.load_table("XLS/condition/condition.lua")
    out = []
    for _, group in sorted(configtree.load_table("XLS/routine_activity/shooting_game_task_group.lua").items()):
        if group["Id"] != shooting_game()["TaskGroupId"]:
            continue
        for task_id in listed(group["TaskList"]):
            task = tasks[task_id]
            condition = conditions[listed(task["Condition"])[0]]
            out.append((group["TaskPriority"], {"id": task_id, "condition_id": condition["Id"], "type": condition["Type"], "value": condition["Value"],
                                                "award_group": task["Award"], "items": awards.award_items(task["Award"])}))
    return out


# The one daily login task (the group whose condition type is 1014).
def shooting_daily() -> Any:
    entry = next(task for _, task in shooting_tasks() if task["type"] == 1014)
    return {"id": entry["id"], "condition_id": entry["condition_id"], "condition_value": entry["value"], "award_group": entry["award_group"], "items": entry["items"]}


# The counting tasks, in task id order: what they count and the amount.
def shooting_counters() -> Any:
    return [{"id": task["id"], "condition_id": task["condition_id"], "counter": SHOOTING_COUNTERS[task["type"]], "value": task["value"], "items": task["items"]}
            for _, task in sorted(shooting_tasks(), key=lambda item: item[1]["id"]) if task["type"] in SHOOTING_COUNTERS]


# The Monkey Typewriter (activity 16): its row of the client's misc table.
MONKEY_TYPER = 16


# The activity's misc row (the coin item, the award group for finishing everything, and its two task groups).
def monkey_misc() -> Any:
    return configtree.load_table("XLS/activity/monkey_typewriter_misc.lua")[MONKEY_TYPER]


# The two task groups of the activity as (the group of the question tasks, the group of the word-count milestones). The misc row names two groups but its field
# names do not say which holds the questions' tasks; the group with as many tasks as the activity has questions is that one.
def monkey_groups() -> Any:
    misc = monkey_misc()
    questions = len(listed(configtree.load_table("XLS/activity/monkey_typewriter_question.lua")[MONKEY_TYPER]))
    groups = (misc["TaskGroupId"], misc["ProgressTaskGroupId"])
    question_group = next(group for group in groups if len(awards.group_tasks(group)) == questions)
    return question_group, next(group for group in groups if group != question_group)


# The questions: each one's id, the question before it, its word target, the task that rewards it and that task's items.
def monkey_questions(question_group: int) -> Any:
    rows = sorted(listed(configtree.load_table("XLS/activity/monkey_typewriter_question.lua")[MONKEY_TYPER]), key=lambda row: row["QuestionId"])
    tasks = awards.group_tasks(question_group)
    return [{"id": row["QuestionId"], "pre_id": row.get("PreQuestionId"), "font_count": row["FontCount"], "task_id": tasks[index][0], "award_items": awards.award_items(tasks[index][1]["Award"])}
            for index, row in enumerate(rows)]


# The word-count milestones: the task, the words typed in all that complete it and the coins it gives.
def monkey_milestones(progress_group: int) -> Any:
    return [{"task_id": task_id, "words": condition["Value"], "coin_count": next(count for item, count in awards.award_items(task["Award"]) if item == monkey_misc()["Coin"])}
            for task_id, task, condition in awards.group_tasks(progress_group)]


# The upgrade steps by kind (1 monkeys, 2 speed, 3 typewriter heat, ...): each step's level, value and coin cost.
def monkey_upgrades() -> Any:
    kinds: Dict[str, Any] = {}
    for group in listed(configtree.load_table("XLS/activity/monkey_typewriter_upgrade.lua")[MONKEY_TYPER]):
        for row in listed(group) if not isinstance(group, dict) or "Level" not in group else [group]:
            kinds.setdefault(str(row["Type"]), []).append({"level": row["Level"], "value": row["Value"], "cost": row["ConsumeItemCount"]})
    return {kind: sorted(rows, key=lambda row: row["level"]) for kind, rows in kinds.items()}


# The files and their parts: {file below gate/: {top-level key: reader}}; the quoted file names at the start of the lines are what build.py lists as this module's outputs.
FILES: Dict[str, Dict[str, Callable[[], Any]]] = {
    "data/barbecue_stall_episodes.json": {"activity_id": lambda: BARBECUE, "episodes": barbecue_episodes},
    "data/barbecue_stall_tasks.json": {"group_id": lambda: 333, "tasks": barbecue_tasks},
    "data/barbecue_stall_upgrades.json": {"upgrades": barbecue_upgrades},
    "data/building_tasks.json": {"group_id": lambda: 30200, "tasks": building_tasks},
    "data/curse_week_tasks.json": {"group_id": lambda: 80030, "tasks": week_tasks},
    "data/enki_escape.json": {"activity_id": lambda: enki_activity()["ActivityId"], "task_group": lambda: enki_activity()["TaskGroup"], "stages": enki_stages,
                              "award_group_items": enki_award_items, "overall_award_group": lambda: enki_activity()["AwardGroupId"],
                              "overall_award_items": lambda: awards.award_items(enki_activity()["AwardGroupId"])},
    "data/version_episode_tasks.json": {"group_id": lambda: VERSION_EPISODE_GROUP, "tasks": version_episode_tasks},
    "data/version_episode_stages.json": {"stages": version_episode_stages},
    "data/vulcans_grace.json": {"activity_id": lambda: VULCANS_GRACE, "task_group_id": lambda: gold_equip()["TaskGroupId"], "weapon_group_id": lambda: listed(gold_equip()["EquipGroupId"])[0],
                                "group_index": lambda: 1, "task_count_threshold": lambda: listed(gold_equip()["TaskCount"])[0], "tasks": gold_equip_tasks,
                                "weapon_pool": lambda: gold_equip_weapons(False), "special_weapon_ids": lambda: gold_equip_weapons(True)},
    "data/shooting_game.json": {"activity_id": lambda: SHOOTING_GAME, "consume_id": lambda: shooting_game()["ConsumeId"], "consume_count": lambda: shooting_game()["ConsumeCount"],
                                "accurate_consume_id": lambda: shooting_game()["AccurateConsumeId"], "accurate_consume_count": lambda: shooting_game()["AccurateConsumeCount"],
                                "byproduct_item_id": lambda: shooting_game()["AwardItemId"], "byproduct_item_count": lambda: shooting_game()["AwardItemCount"],
                                "core_award_item_id": lambda: shooting_game()["CoreAwardId"], "core_max_count": lambda: shooting_game()["CoreMaxCount"],
                                "generate_group_used": lambda: SHOOTING_GROUP_USED, "targets": shooting_targets, "daily_login_task": shooting_daily, "counter_tasks": shooting_counters},
    "data/monkey_typer.json": {"activity_id": lambda: MONKEY_TYPER, "coin_item_id": lambda: monkey_misc()["Coin"], "task_group": lambda: monkey_groups()[0],
                               "progress_task_group": lambda: monkey_groups()[1], "overall_award_group": lambda: monkey_misc()["AwardGroupId"],
                               "overall_award_items": lambda: awards.award_items(monkey_misc()["AwardGroupId"]), "questions": lambda: monkey_questions(monkey_groups()[0]),
                               "progress_milestones": lambda: monkey_milestones(monkey_groups()[1]), "upgrades": monkey_upgrades},
    "data/level_welfare.json": {"activity_id": level_welfare_activity, "levels": level_welfare_levels},
    "data/seven_signin.json": {"activity_id": lambda: SEVEN_SIGNIN, "period_days": seven_signin_period, "days": seven_signin_days},
    "data/fish_game.json": {"": fish_game},
    "data/fish_game_stage.json": {"stages": fish_stages},
    "data/fish_game_task_awards.json": {"tasks": fish_task_awards},
}


# Builds every file of FILES; returns how many were written.
def build() -> int:
    for name, parts in FILES.items():
        data = parts[""]() if "" in parts else {wrap: reader() for wrap, reader in parts.items()}
        path = os.path.join(GATE, name.replace("/", os.sep))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=1)
    return len(FILES)


if __name__ == "__main__":
    print(build(), "activity files")
