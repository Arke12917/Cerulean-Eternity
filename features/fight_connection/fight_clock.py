# The fight's own clock and the first attribute reports of its heroes.

import time

from features.combat_energy import data as energy
import state_store
from core import seri
from features.brute_force import data as brute_data


# The clock behaviour of the scene state.
class FightClock:
    # The clear time of the fight in seconds and how it was found: the HUD timer's stop report, the end report, or the wall clock.
    def _hud_clear_time(self, body, wall_start: float) -> tuple:
        wall = time.time() - wall_start
        fe = None
        try:
            fa = seri.unpack(body.get("pack_args", "")) or []
            fe = float(fa[2]) if len(fa) > 2 and fa[2] is not None else None
        except Exception:
            fe = None
        stop = self._fight._hud_stop_use_time
        if stop is not None:
            how, secs = "HUD timer (stop_fight_time report)", stop
        elif fe is not None and fe > 0:
            how, secs = "HUD timer (fight_end report)", fe
        else:
            how, secs = "wall clock (no timer report)", wall
        return secs, f"{how} (stop report {stop}, fight_end {fe}, wall clock since scene_ready {wall:.1f}s)"

    # The seconds the fight has run on its own clock, which stops while paused; 0 before it starts.
    def _indep_elapsed(self) -> int:
        if self._fight._indep_fight_start_time is None:
            return 0
        end = self._fight._indep_paused_at if self._fight._indep_paused_at is not None else time.time()
        return max(0, int(end - self._fight._indep_fight_start_time))

    # Takes a hero's first attribute report: its hit points, ultimate energy and the gain bonuses, once per hero.
    def _on_attr_report(self, uuid: int, attrs: dict) -> None:
        if (uuid not in self._fight._hero_uuid_to_buddy_id or uuid in self._fight._attr_seen
                or self._fight._attr_sync_locked):
            return
        self._fight._attr_seen.add(uuid)
        if attrs.get(1) is not None:
            self._fight._hero_hp[uuid] = attrs[1]
            self._fight._weekly_hp_max.setdefault(uuid, attrs[1])
        if attrs.get(energy.ULT) is not None:
            self._fight._energy_ult[uuid] = float(attrs[energy.ULT])
            self._fight._energy_ult_max[uuid] = float(attrs.get(energy.ULT_MAX) or 100.0)
        self._fight._energy_extra[uuid] = (float(attrs.get(147) or 0), float(attrs.get(148) or 0))

    # Whether the account has an endless run in progress on a Brute Force stage that it could resume.
    def _infinite_run_resumable(self) -> bool:
        return bool(self._fight.account_id) and self._fight.current_point_id in brute_data.STAGES \
            and state_store.get_infinite_active_run(self._fight.account_id) is not None
