# The task states in the game's task messages: the numbers of its TASK_STATE list that the server uses.

# "Received": accepted and still being worked on.
IN_PROGRESS = 2
# "Complete": the reward can be claimed.
CLAIMABLE = 3
# "Reward claimed".
CLAIMED = 4


# One task as the game's task list shows it. A claimed task stays claimed even if it no longer counts as complete.
# The progress is reported under the task's own id unless the game gives its condition another id.
def entry(task_id: int, claimed: bool, complete: bool, progress: int, condition_id: int = 0) -> dict:
    state = CLAIMED if claimed else CLAIMABLE if complete else IN_PROGRESS
    return {"id": task_id, "state": state, "progress": [{"id": condition_id or task_id, "progress": progress}]}
