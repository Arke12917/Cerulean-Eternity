# How a claimable reward stands, in the numbers of the game's JOURNEY_STATE list.
# The outfit trial screen's own FASHION_PROBATION_STATE list uses the same three.

# Not yet earned.
UNCOMPLETE = 0
# Earned and ready to claim.
COMPLETE = 1
# Claimed.
GAINED = 2


# The state of a reward that is `earned` or not and `claimed` or not.
def of(earned: bool, claimed: bool) -> int:
    if claimed:
        return GAINED
    return COMPLETE if earned else UNCOMPLETE
