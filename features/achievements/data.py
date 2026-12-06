# The achievement tables from the game's data.

import os

import gamedata

# Every achievement group, achievement and group milestone.
DATA = gamedata.read_json(os.path.join(gamedata.DATA_DIR, "achievements.json"))
# Group id -> its tab: the character that unlocks it and its milestone ids.
GROUPS = {int(group_id): group for group_id, group in DATA["groups"].items()}
# Achievement id -> its goal: group, task id, condition type, parameters, target and rewards.
ACHS = {int(achievement_id): achievement for achievement_id, achievement in DATA["achievements"].items()}
# Task id -> achievement, because claims and task lists use the task id.
ACH_BY_TASK = {achievement["task"]: achievement for achievement in ACHS.values()}
# Milestone id -> its group, the number of achievements it needs and its rewards.
PROGRESS = {int(milestone_id): milestone for milestone_id, milestone in DATA["progress"].items()}
# Milestone id -> (group, its place in the group's row of four). Nothing uses it (on the list of unused things).
PROGRESS_COL = {milestone_id: (group_id, column)
                for group_id, group in GROUPS.items()
                for column, milestone_id in enumerate(group["progress"], 1) if milestone_id}

# Chapter chest id -> the chest group it belongs to.
_BOX_GROUP = {int(box): int(group) for box, group in
              gamedata.read_json(os.path.join(gamedata.DATA_DIR, "episode_box_groups.json")).items() if box != "_comment"}
# Chapter episode -> the chest groups found in it.
_EPISODE_GROUPS = {int(episode): set(groups) for episode, groups in gamedata.read_json(
    os.path.join(gamedata.DATA_DIR, "episode_box_node_groups.json"))["episode_groups"].items()}

# The condition types the fight server counts kill by kill (see checks.py), and what they are about.
KILLS_BY_ENVIRONMENT = 1078    # cond_obj_kill_obj: kill enemies with a stage object of one kind
KILLS_WITHOUT_HIT = 1162       # cond_kill_monster_no_magic_id: kill an enemy never hit by one of its attacks
# The stage object kinds some achievement wants kills with.
KILL_BY_KINDS = sorted({achievement["params"][1] for achievement in ACHS.values() if achievement["type"] == KILLS_BY_ENVIRONMENT})
# The (enemy, attack) pairs some achievement wants an unhit kill of.
UNHIT_PAIRS = sorted({(achievement["params"][1], achievement["params"][0])
                      for achievement in ACHS.values() if achievement["type"] == KILLS_WITHOUT_HIT})


# The chests inside one chapter episode.
def chapter_box_ids(episode_id: int) -> set:
    groups = _EPISODE_GROUPS.get(episode_id, ())
    return {box for box, group in _BOX_GROUP.items() if group in groups}
