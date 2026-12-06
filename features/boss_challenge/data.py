# The Echoes boss fights, the training room and the Joint Operations fights.

import gamedata

# Episode id -> (stage, fight, floor, difficulty, whether it has a leaderboard).
FIGHTS = gamedata.table("boss_fight_ep")
DIFFICULTIES = 5      # every boss has five episodes, one per difficulty
ROOM_SUFFIX = "01"    # a boss fight's room is its floor number followed by this
TRAINING_STAGE = 499001    # the training room, our own stage
# Joint Operations stage -> (its fight, its room).
JOINT_STAGES = {20030101: (986, 9861), 20030102: (987, 9871), 20030103: (988, 9881)}
JOINT_DIRECTION = 3         # the entrance direction of the Joint Operations rooms
JOINT_REWARD_ITEM = 37      # the Ancient Mark re-roll item a Joint Operations clear gives
JOINT_REWARDS = {1: 1, 2: 3}    # co-op difficulty -> how many, once per day per difficulty


# The challenge (boss) a stage number belongs to: its ten-thousands digit.
def _challenge_of(stage: int) -> int:
    return stage // 10000 % 10


# Challenge -> its episode ids, from the easiest.
def _challenges() -> dict:
    challenges: dict = {}
    ordered = sorted(FIGHTS.items(), key=lambda fight: (_challenge_of(fight[1][0]), fight[1][0] % 10))
    for episode, row in ordered:
        challenges.setdefault(_challenge_of(row[0]), []).append(episode)
    assert all(len(episodes) == DIFFICULTIES for episodes in challenges.values()), challenges
    return challenges


# Stage -> its one-room fight: every boss, then the training room, then the Joint Operations fights.
def _stages() -> dict:
    stages = {}
    for episode, (stage, fight, floor, difficulty, ranked) in FIGHTS.items():
        stages[stage] = dict(tower_id=fight, floor_id=floor, room_num=1, room_id=int(f"{floor}{ROOM_SUFFIX}"),
                             cur_tp_dir=0, base_id=episode, challenge_id=_challenge_of(stage), is_open_rank=ranked,
                             difficulty=difficulty)
    stages[TRAINING_STAGE] = dict(tower_id=229901, floor_id=229901, room_num=1, room_id=22990101, cur_tp_dir=0,
                                  base_id=0, challenge_id=0, is_open_rank=False, difficulty="Training", training=True)
    for stage, (tower, room) in JOINT_STAGES.items():
        stages[stage] = dict(tower_id=tower, floor_id=tower, room_num=1, room_id=room, cur_tp_dir=JOINT_DIRECTION,
                             base_id=0, challenge_id=0, is_open_rank=False, difficulty="Joint Operations", joint=True)
    return stages


CHALLENGES = _challenges()    # every boss's episodes, which the boss list shows
STAGES = _stages()            # every boss, training and Joint Operations fight, by stage
