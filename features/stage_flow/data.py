# Story stage rewards and stamina costs.

import os

import gamedata

REWARDS_PATH = os.path.join(gamedata.DATA_DIR, "chapter_node_awards.json")    # each story stage's rewards
# A stage's rewards are given once per this many seconds, since more than one message can report the same clear.
REPEAT_GUARD_SECONDS = 20
DEFAULT_EXP_PER_STAMINA = 10    # Seer experience per stamina spent, if the table cannot be read


# Two values from the table: experience per stamina spent, and story stage -> its rewards.
# Rewards hold "first" and "repeat_" items and "cost" and "repeat_cost" stamina. Without the table: nothing.
def load_rewards() -> tuple[int, dict]:
    try:
        table = gamedata.read_json(REWARDS_PATH)
        return int(table["vit_to_exp"]), {int(stage): row for stage, row in table["nodes"].items()}
    except Exception as error:
        print(f"[gate] WARNING: could not load {REWARDS_PATH}: {error}; story node rewards will be empty")
        return DEFAULT_EXP_PER_STAMINA, {}


# EXP_PER_STAMINA: Seer experience per stamina point. STAGE_REWARDS: story stage -> its rewards.
EXP_PER_STAMINA, STAGE_REWARDS = load_rewards()
