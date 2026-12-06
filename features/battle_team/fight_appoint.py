# Giving the control back to the main hero after a story handed it to a teammate.

import time

from features.battle_team import data as squad_data, heroes as squad


# The appointed hero behaviour of the squad.
class AppointChar:
    # Gives the control back to the main hero `hero_id` after a story handed it to a teammate, once per scene load.
    # The teammate is taken out, its companion NPCs are removed, and the rejoin is held until the client confirms the removal.
    def _push_appoint_char(self, hero_id) -> None:
        if self._fight._appoint_char_done:
            self._fight.log(f"[fs] change_appoint_char(hero={hero_id}) -- already "
                     f"done in this scene load, not re-pushing")
            return
        try:
            hero_id = int(hero_id)
        except (TypeError, ValueError):
            self._fight.log(f"[fs] change_appoint_char: bad hero_id {hero_id!r} -- ignored")
            return
        main_pos = (self._fight.fight_team or {}).get("main_pos", 1)
        buddys = (self._fight.fight_team or {}).get("buddys") or []
        main_buddy = next((b.get("buddy_id") for b in buddys
                           if b.get("pos") == main_pos), None)
        if main_buddy != hero_id:
            self._fight._appoint_char_done = True
            self._fight.log(f"[fs] change_appoint_char(hero={hero_id}): appointed hero "
                     f"is not the MainPos hero ({main_buddy}) -- GOBACK swap "
                     f"not applicable, ignoring")
            return
        control_pos, control_uuid = self._controlled_hero(main_pos)
        if control_pos == main_pos:
            self._fight._appoint_char_done = True
            self._fight.log(f"[fs] change_appoint_char(hero={hero_id}): player already "
                     f"controls the MainPos hero -- no swap needed")
            return
        body = {
            "replace_id": control_uuid,
            "hero": {"pos": control_pos, "uuid": control_uuid, "type": 1},
            "replace_type": 2,
            "main_pos": main_pos,
        }
        try:
            self._fight.push("gs2c_replace_battle_team", body)
        except Exception as e:
            self._fight.log(f"[fs] change_appoint_char: gs2c_replace_battle_team "
                     f"(GOBACK) push failed: {e}")
            return
        self._fight._appoint_char_done = True
        self._fight._active_hero_uuid = self._fight.hero_uuid
        self._fight.log(f"[fs] DIAG change_appoint_char friendly NPCs alive at the swap: {dict(getattr(self._fight, '_friendly_npcs', {}))}")
        self._fight.log(f"[fs] change_appoint_char: GOBACK forced control -> MainPos "
                 f"hero (buddy {hero_id}), destroyed controlled teammate at "
                 f"pos {control_pos} (uuid {control_uuid}) -- pushed "
                 f"gs2c_replace_battle_team")
        try:
            self._rejoin_appointed_hero(buddys, control_pos, control_uuid, main_pos)
        except Exception as e:
            self._fight.log(f"[fs] change_appoint_char: GOOUT rejoin failed (destroy "
                     f"from the GOBACK above stands): {e}")

    # The slot and unit of the hero the player controls now: the main hero's slot when it is the hero itself or unknown.
    # A unit between 2000 and 2100 is the teammate of slot (unit - 2000); any other unit is taken to be on the main slot.
    # `main_pos` is the main hero's slot.
    def _controlled_hero(self, main_pos: int) -> tuple:
        active = self._fight._active_hero_uuid or self._fight.hero_uuid
        if active == self._fight.hero_uuid or not isinstance(active, int):
            return main_pos, (self._fight.hero_uuid or 1)
        if 2000 < active < 2100:
            return active - 2000, active
        return main_pos, active

    # Brings the taken-out teammate back in the background state: at once, or after the client confirms its companion NPCs left.
    # A slot with no buddy on record is skipped. `buddys` are the team's buddies, `control_pos` and `control_uuid` the teammate.
    def _rejoin_appointed_hero(self, buddys, control_pos, control_uuid, main_pos) -> None:
        buddy_id = next((b.get("buddy_id") for b in buddys
                         if b.get("pos") == control_pos), None)
        if not buddy_id:
            self._fight.log(f"[fs] change_appoint_char: GOOUT rejoin skipped -- "
                     f"no buddy_id on record for pos {control_pos}")
            return
        stale_uuids = self._remove_companion_npcs(buddy_id)
        rejoin_body = self._appoint_rejoin_body(buddy_id, control_pos, control_uuid, main_pos)
        if stale_uuids:
            self._fight._appoint_rejoin_wait = {"uuids": stale_uuids, "body": rejoin_body, "buddy": buddy_id, "pos": control_pos, "uuid": control_uuid, "since": time.time()}
            self._fight.log(f"[fs] change_appoint_char: GOOUT rejoin held until the client confirms the removal of {sorted(stale_uuids)}")
        else:
            self._send_appoint_rejoin(rejoin_body, buddy_id, control_pos, control_uuid, "no companion NPC to wait for")

    # Removes the friendly NPCs that belong to the taken-out buddy, so the rejoined hero spawns a fresh one.
    # Answers the units removed; the hero's own unit stays. `buddy_id` is the buddy that was taken out.
    def _remove_companion_npcs(self, buddy_id: int):
        stale_uuids = set()
        for unit, (res_id, camp, _name) in list(getattr(self._fight, "_friendly_npcs", {}).items()):
            if camp == 1 and isinstance(res_id, int) and res_id // 10 == buddy_id and unit != self._fight.hero_uuid:
                self._fight.scene_sync._push_remove_npc(unit)
                self._fight._friendly_npcs.pop(unit, None)
                stale_uuids.add(int(unit))
                self._fight.log(f"[fs] change_appoint_char: removed the destroyed hero's companion NPC (res {res_id}, uuid {unit}) so the rejoined hero spawns a fresh one")
        return stale_uuids

    # Builds the message that puts the buddy back on slot `pos` as unit `uuid`: its stats, outfits and button skills.
    # `main_pos` is the main hero's slot.
    def _appoint_rejoin_body(self, buddy_id: int, pos, uuid: int, main_pos) -> dict:
        stat_fields = squad.own_stats(self._fight.account_id, buddy_id, self._fight.combat._run_potentials())
        data = {"id": buddy_id, **stat_fields}
        data["fashion"] = squad.worn_outfit(self._fight.account_id, buddy_id)
        weapon_outfit = squad.worn_weapon_outfit(self._fight.account_id, buddy_id)
        if weapon_outfit:
            data["equip_fashion"] = weapon_outfit
        data["skill_data"] = [
            {"id": sid, "lv": 1}
            for sid in squad_data.BUTTON_SKILLS.get(buddy_id, [])
        ]
        return {
            "replace_id": uuid,
            "hero": {"pos": pos, "uuid": uuid, "type": 0,
                     "data": data},
            "replace_type": 1,
            "main_pos": main_pos,
        }

    # Sends the rejoin of the buddy `buddy_id` to slot `pos` (unit `uuid`), in the background state; `why` is for the log.
    def _send_appoint_rejoin(self, body: dict, buddy_id: int, pos, uuid: int, why) -> None:
        self._fight.push("gs2c_replace_battle_team", body)
        self._fight.log(f"[fs] change_appoint_char: GOOUT rejoin -- restored buddy {buddy_id} at pos {pos} (uuid {uuid}) in background state ({why})")

    # Sends the held rejoin now, if there is one; `why` says what released it.
    def _flush_appoint_rejoin(self, why) -> None:
        w = getattr(self._fight, "_appoint_rejoin_wait", None)
        if not w:
            return
        self._fight._appoint_rejoin_wait = None
        try:
            self._send_appoint_rejoin(w["body"], w["buddy"], w["pos"], w["uuid"], why)
        except Exception as e:
            self._fight.log(f"[fs] change_appoint_char: GOOUT rejoin failed (destroy from the GOBACK stands): {e}")
