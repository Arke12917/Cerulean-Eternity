# The calls other sessions make into a running fight: the gate's guide report and the co-op lobby's result.

from typing import TYPE_CHECKING
from features.boss_challenge import data as boss_data

if TYPE_CHECKING:
    from fighted import Session as FightSession


# The calls from other sessions into one fight connection.
class GateCalls:
    # `fight` is the fight session these calls reach.
    def __init__(self, fight: "FightSession") -> None:
        self._fight = fight    # the fight session this belongs to

    # The gate tells the fight that the player finished tutorial guide `guide_id`, which the battle task may be waiting for.
    # The last waited-for guide releases the battle task push. A failure is logged and never reaches the gate.
    def on_guide_completed(self, guide_id: int) -> None:
        try:
            if not self._fight.battle_task_pending or guide_id not in self._fight._battle_task_pending_guide_ids:
                return
            self._fight._battle_task_pending_guide_ids.discard(guide_id)
            self._fight.log(f"[fs] on_guide_completed: guide {guide_id} was gating the "
                     f"battle_task push -- still waiting on "
                     f"{sorted(self._fight._battle_task_pending_guide_ids)}")
            if not self._fight._battle_task_pending_guide_ids:
                self._fight.battle_task_pending = False
                self._fight.battle_task_pending_since = None
                self._fight.log("[fs] on_guide_completed: last gating guide finished -- "
                         "pushing battle_task now")
                self._fight.task_banner._push_battle_task()
        except Exception as e:
            self._fight.log(f"[fs] on_guide_completed failed (guide_id={guide_id}): {e}")

    # The co-op lobby gives the clear time of a won joint operation; the gate session sends the result screen's data.
    # `seconds` is the clear time. Only a joint boss stage has a result screen to fill.
    def coop_push_result(self, seconds) -> None:
        gate_session = self._fight._gate_session()
        if gate_session is None or not (boss_data.STAGES.get(self._fight.current_point_id) or {}).get("joint"):
            return
        gate_session.bosses.finish(self._fight.current_point_id, seconds, damage_record=self._fight.combat._build_damage_record(), won=True)
        self._fight._boss_fight_start_time = None
