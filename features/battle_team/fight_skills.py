# The skills a fight sends for its squad and for the God unit.

from features.battle_team import data as squad_data
from features.combat_energy import data as energy
from core import seri
from features.tome_of_fate import run_data as tome_run_data


# The skill behaviour of the squad.
class TeamSkills:
    # Sends the battle skills of the squad's heroes, which the skill buttons show.
    def _push_battle_skill(self) -> None:
        try:
            skill_ids = set()
            for buddy_id in getattr(self, "team_buddy_ids", []):
                skill_ids.update(squad_data.BATTLE_SKILLS.get(buddy_id, []))
            skill_list = sorted(skill_ids)
            self._fight.push("gs2c_battle_skill", {"skill_list": skill_list, "select_list": []})
            self._fight.log(f"[fs] pushed gs2c_battle_skill ({len(skill_list)} skill ids, "
                     f"buddies={getattr(self, 'team_buddy_ids', [])})")
        except Exception as e:
            self._fight.log(f"[fs] push battle_skill failed: {e}")

    # Tells the scene whether the god skill may be used (`is_enable`).
    def _push_enable_god_skill(self, is_enable: bool) -> None:
        try:
            pack_args = seri.pack(is_enable)
            self._fight.push("gs2c_call_scene", {
                "method": "enable_god_skill",
                "pack_args": pack_args,
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene enable_god_skill (is_enable={is_enable})")
        except Exception as e:
            self._fight.log(f"[fs] push enable_god_skill (is_enable={is_enable}) failed: {e}")

    # Grants the stage skill of Tome school `sect`: updates the sect data, syncs the God NPC once and enables the skill.
    def _grant_stage_skill(self, sect: int) -> None:
        skill_id = tome_run_data.SECT_SKILLS.get(sect)
        if skill_id is None:
            self._fight.log(f"[fs] CURSE_RING school {sect} has no stage skill")
            return
        self._fight.tome._curse_ring_stage_skill = skill_id
        self._fight.tome._curse_ring_stage_school = sect
        self._fight.tome._curse_ring_stage_level = max(1, self._fight.tome._curse_ring_stage_level)
        self._fight.push("gs2c_update_sect_data", {
            "sect_module": self._fight.tome._build_sect_module()})
        if not self._fight._god_npc_synced:
            self._fight.scene_sync._push_sync_scene_comm_info(npc_uuid=energy.GOD_UUID, npc_id=skill_id)
            self._fight._god_npc_synced = True
        self._push_scene_skill(skill_id, self._fight.tome._curse_ring_stage_level)
        self._push_enable_god_skill(True)
        self._fight.log(f"[fs] CURSE_RING school {sect} grants stage skill {skill_id} lv {self._fight.tome._curse_ring_stage_level}")

    # Sends the scene skill `skill_id` at level `lv`.
    def _push_scene_skill(self, skill_id: int, lv: int) -> None:
        try:
            self._fight.push("gs2c_scene_skill", {
                "id": skill_id,
                "lv": lv,
                })
            self._fight.log(f"[fs] pushed gs2c_scene_skill (id={skill_id}, lv={lv})")
        except Exception as e:
            self._fight.log(f"[fs] push gs2c_scene_skill (id={skill_id}, lv={lv}) failed: {e}")

    # Aborts the magics `magic_ids` that run on the God unit.
    def _push_abort_god_magics(self, magic_ids) -> None:
        for mid in magic_ids:
            try:
                self._fight.push("gs2c_call_scene", {"method": "abort_magic_by_id", "pack_args": seri.pack(energy.GOD_UUID, int(mid))})
            except Exception as e:
                self._fight.log(f"[fs] abort_magic_by_id(God, {mid}) push failed: {e}")
