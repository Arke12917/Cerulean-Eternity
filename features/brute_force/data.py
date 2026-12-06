# The Brute Force tiers, floors, handicaps and score tasks, and the floor score formula's numbers.

import gamedata

# (tier, name, kind, stage, fight) per tier.
TIERS = gamedata.table("infinite_tower_tiers")
TIER_BY_STAGE = {stage: tier for (tier, _name, _kind, stage, _fight) in TIERS}    # stage -> its tier
STAGE_BY_TIER = {tier: stage for (tier, _name, _kind, stage, _fight) in TIERS}    # tier -> its stage
SCORE_TASK_IDS = gamedata.table("endless_progress_task_ids")    # the score tasks in list order
SCORE_TASKS = gamedata.table("endless_task_info")    # score task -> (stage, score needed)
SCORE_REWARDS = gamedata.table("endless_task_rewards")    # score task -> the items it pays [(item, count), ...]
ENTRY_IDS = gamedata.table("infinite_entry_ids")    # every handicap the player can pick, all unlocked
ENTRIES = gamedata.table("infinite_entry_cfg")      # handicap -> (buff, added score coefficient, ...)
# The two handicaps that are battle buffs: they block switching characters for a while after a hit.
# The game applies them from a buff list, and the fight server casts the rest as skills. Both checked on a device.
BATTLE_BUFFS = {40339101, 40339102}
BASE_COEFFICIENT = 1.0    # the score coefficient with no handicaps; each one adds its own
# A floor's score before the coefficient is SCORE_SCALE * kills ** SCORE_POWER.
# Past PAR_SECONDS it shrinks by DECAY for every further WINDOW_SECONDS.
# DECAY is the game's own formula value; the others were fitted to gameplay footage of a recorded run.
SCORE_SCALE = 0.605     # points per kill raised to the power below (fitted)
SCORE_POWER = 2.24      # how much faster the score grows than the kills (fitted)
PAR_SECONDS = 30.0      # the longest a floor can take without losing score (fitted)
WINDOW_SECONDS = 21.0   # each further stretch this long shrinks the score again (fitted)
DECAY = 0.7             # what the score is multiplied by for each of those stretches

# Stage -> the floors of its tower, one room each.
_FLOORS = {200201: [200201, 200202, 200203, 200204], 200301: [200321, 200322, 200323, 200324],
           200401: [200401, 200402, 200403, 200404], 200501: [200501, 200502, 200503, 200504],
           200601: [200601, 200602, 200603, 200604]}
TOWER_DIRECTION = 3    # the entrance direction of each floor's room
# Stage -> its tower: the fight shares the stage's number and starts on the first floor.
STAGES = {stage: dict(tower_id=stage, floor_id=floors[0], room_num=1, room_id=floors[0], cur_tp_dir=TOWER_DIRECTION,
                      floors=floors) for stage, floors in _FLOORS.items()}
RESUME_CHALLENGE_TYPE = 2    # the game's challenge type for the endless mode, restored when a run is resumed
