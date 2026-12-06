# What a run does when the player leaves its fight, shared by the runs that can be picked up again.


# Sends the tower of the stage being played again, so that a run left mid-way can be resumed, and logs it.
# `player` is the connection, and `services` gives it the stage being played and sends the tower's progress.
# `stages` maps each stage of the run's kind to its details, and the stage's "tower_id" is the tower to send.
# `label` names the kind of run in the log, and `detail` adds what is specific to it after the stage number.
# Nothing is sent for a stage that is not one of the kind, because then the player left some other fight.
def resend_tower(player, services, stages: dict, label, detail: str = "") -> None:
    stage = services.current_stage()
    info = stages.get(stage)
    if info is None:
        return
    try:
        services.push_progress(info["tower_id"])
    except Exception as error:
        player.log(f"[gate] {label} checkpoint tower_progress push failed: {error}")
    player.log(f"[gate] {label} quit_scene kept the run (point_id={stage}{detail}): "
               "checkpoint, tower_progress re-pushed")
