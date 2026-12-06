# The Head Librarian stages, their star goals and rewards, and what opens each group.

import gamedata

# Episode id -> (stage, group, number in its group, fight, difficulty).
EPISODES = gamedata.table("linear_episodes")
# Group -> the story stage whose clear opens it.
GROUP_OPENING_STAGES = {1: 26, 2: 200018, 3: 300020, 4: 300020, 5: 400020, 6: 500018, 7: 600020}
UNLOCK_ALL_GROUPS = False    # a developer switch that opens every group
# Groups whose fight starts in a room other than room 1.
GROUP_ROOM_NUMBERS = {5: 13, 6: 13}
_STAR_CONDITIONS = gamedata.table("linear_star_conditions")    # stage -> (goal, goal type, threshold) per star
STAR_AWARDS = gamedata.table("linear_star_awards")    # stars needed -> the reward as (item, count)
STAR_TARGETS = (3, 6, 9)    # each group pays a reward at 3, 6 and 9 stars
GROUP_COUNT = 7             # the number of groups
# Star reward id -> (group, stars needed). The ids run through each group's three rewards in turn.
STAR_REWARDS = {(group - 1) * len(STAR_TARGETS) + step + 1: (group, stars)
                for group in range(1, GROUP_COUNT + 1) for step, stars in enumerate(STAR_TARGETS)}
STARS_PER_STAGE = 3    # the most stars one fight can give


# Stage -> the one-room fight it opens, with its episode, group and star goals.
def _stages() -> dict:
    stages = {}
    for episode, (stage, group, number, fight, difficulty) in EPISODES.items():
        goals = [{"condition_id": condition, "task_type": kind, "arg": [threshold, 0]}
                 for condition, kind, threshold in _STAR_CONDITIONS.get(stage, [])]
        stages[stage] = dict(
            tower_id=fight, floor_id=fight, room_num=GROUP_ROOM_NUMBERS.get(group, 1), room_id=fight, cur_tp_dir=0,
            linear_id=episode, group_id=group, serial=number,
            pre_id=(episode - 1 if number > 1 else None), difficulty=difficulty, star_conditions=goals)
    return stages


STAGES = _stages()    # every Head Librarian fight, by stage
