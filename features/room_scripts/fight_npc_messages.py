# The NPC messages of a fight: the game tells the server which NPCs it created, removed or changed.

from typing import Optional
import time

from features.room_scripts import data as script_settings
from features.room_scripts import index as room_index
from features.room_scripts import tables as room_tables
from features.archive import rules as archive_rules
import state_store
import account_registry
from core.router import Request


# The NPC message behaviour of the NPC scene calls.
class NpcMessages:
    # Answers the game's report of a created NPC: remembers it, scales the escort NPCs' level, and unlocks the enemy's intel.
    # NPCs left behind are listed so a later connection can remove them.
    def _on_creat_npc(self, request: Request) -> None:
        proto_name = request.name
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        if session_id is not None:
            self._fight.send_reply(proto_name, session_id, {"errcode": 0}, proto_id)
        try:
            self._remember_created_npc(body)
        except Exception as e:
            self._fight.log(f"[fs] c2gs_creat_npc escort-rescale check failed: {e}")
        npc_id = body.get("id")
        npc_uuid = body.get("uuid")
        camp = body.get("camp")
        if camp == 2 and npc_uuid is not None:
            self._fight.tome._curse_ring_enemy_uuids.add(int(npc_uuid))
        self._track_enemy_intel(camp, npc_id)
        return

    # Remembers the unit the game created: on the leak list, as a friendly unit or enemy, and by its uuid.
    # Escort units and enemies of a low level then rescale the escort level. `body` is the report.
    def _remember_created_npc(self, body) -> None:
        npc_id = body.get("id")
        npc_uuid = body.get("uuid")
        level = body.get("level")
        camp = body.get("camp")
        if (self._fight.account_id and npc_uuid is not None
                and int(npc_uuid) != self._fight.hero_uuid):
            account_registry.LEAKED_NPCS.setdefault(
                self._fight.account_id, set()).add(int(npc_uuid))
        if camp != 2 and npc_uuid is not None:
            self._fight._friendly_npcs[int(npc_uuid)] = (npc_id, camp, body.get("npc_name"))
            self._fight.log(f"[fs] DIAG friendly creat_npc: id={npc_id} uuid={npc_uuid} camp={camp} name={body.get('npc_name')!r} hero_uuid={self._fight.hero_uuid} active={self._fight._active_hero_uuid}")
        if not hasattr(self, "_creat_npc_diag_n"):
            self._creat_npc_diag_n = 0
        if self._creat_npc_diag_n < 12:
            self._creat_npc_diag_n += 1
            self._fight.log(f"[fs] DIAG creat_npc #{self._creat_npc_diag_n}: "
                     f"id={npc_id} uuid={npc_uuid} level={level} "
                     f"camp={camp} name={body.get('npc_name')!r}")
        if camp == 2 and npc_id is not None:
            self._fight._scene_enemy_ids.add(int(npc_id))
        if npc_uuid is not None and npc_id is not None:
            self._fight._npc_info[int(npc_uuid)] = (int(npc_id), script_settings.NPC_KINDS.get(int(npc_id)), camp)
        if npc_uuid is not None and npc_id is not None:
            self._rescale_escort_level(npc_id, npc_uuid, level, camp)

    # Keeps the escort units at the level of the fight: a new escort unit gets the level known so far.
    # A new enemy of a low level raises it for every escort unit. The level of an enemy at or above the escort level is not used.
    def _rescale_escort_level(self, npc_id: int, npc_uuid: int, level, camp: int) -> None:
        if int(npc_id) in room_index.ESCORT_UNITS:
            self._escort_npc_uuids.add(int(npc_uuid))
            if self._fight_scaled_level is not None:
                self._fight.scene_sync._push_set_npc_level(int(npc_uuid),
                                         self._fight_scaled_level)
            else:
                self._fight.log(f"[fs] escort NPC uuid={npc_uuid} spawned; no "
                         f"fight level known yet -- deferring rescale")
        elif (int(npc_id) not in room_index.ESCORT_UNITS
              and camp == 2
              and isinstance(level, (int, float))
              and 1 <= level < room_tables.ESCORT_LEVEL):
            new_level = max(self._fight_scaled_level or 0, int(level))
            if new_level != self._fight_scaled_level:
                self._fight_scaled_level = new_level
                self._fight.log(f"[fs] fight level = {self._fight_scaled_level} "
                         f"(enemy creat_npc res {npc_id} lv {level})")
                for escort_uuid in self._escort_npc_uuids:
                    self._fight.scene_sync._push_set_npc_level(escort_uuid, self._fight_scaled_level)

    # Unlocks the enemy's intel entry the first time an enemy that has one is met, and tells the gate; a failure is logged.
    def _track_enemy_intel(self, camp: Optional[int], npc_id: Optional[int]) -> None:
        try:
            if (self._fight.account_id and camp == 2 and npc_id is not None
                    and int(npc_id) in archive_rules.ENEMY_INTEL_IDS):
                if state_store.mark_enemy_encountered(self._fight.account_id, int(npc_id)):
                    gate_session = self._fight._gate_session()
                    if gate_session is not None:
                        gate_session.archive.push_enemy_encountered(int(npc_id))
                    self._fight.log(f"[fs] enemy {npc_id} encountered for the first time "
                             f"-- Enemy Intel unlocked")
        except Exception as e:
            self._fight.log(f"[fs] enemy-intel encounter tracking failed: {e}")

    # Answers the game's report that it removed an NPC: forgets it, tells the co-op lobby, and releases a held rejoin.
    def _on_remove_npc(self, request: Request) -> None:
        proto_name = request.name
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        if session_id is not None:
            self._fight.send_reply(proto_name, session_id, {"errcode": 0}, proto_id)
        try:
            _rn_uuid = body.get("uuid")
            if self._fight.account_id and _rn_uuid is not None:
                account_registry.LEAKED_NPCS.get(self._fight.account_id, set()).discard(int(_rn_uuid))
                try:
                    from features.coop import enemies as coop_enemies
                    coop_enemies.relay_npc_removed(self._fight, int(_rn_uuid))
                except Exception as _ce:
                    self._fight.log(f"[coop] relay_npc_removed failed: {_ce}")
                _fr = getattr(self._fight, "_friendly_npcs", {}).pop(int(_rn_uuid), None)
                if _fr is not None:
                    self._fight.log(f"[fs] DIAG friendly remove_npc: uuid={_rn_uuid} (id={_fr[0]} camp={_fr[1]} name={_fr[2]!r})")
                _w = getattr(self._fight, "_appoint_rejoin_wait", None)
                if _w and int(_rn_uuid) in _w["uuids"]:
                    _w["uuids"].discard(int(_rn_uuid))
                    if not _w["uuids"]:
                        self._fight.squad._flush_appoint_rejoin(f"client confirmed the companion NPC's removal after {time.time() - _w['since']:.3f}s")
        except Exception as _e:
            self._fight.log(f"[fs] c2gs_remove_npc tracking failed: {_e}")
        return

    # Answers the game's report of a scene NPC's status, and logs the first twelve.
    def _on_set_scene_npc_status(self, request: Request) -> None:
        proto_name = request.name
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        if session_id is not None:
            self._fight.send_reply(proto_name, session_id, {"errcode": 0}, proto_id)
        try:
            _sn_name = body.get("obj_name") if body else None
            _sn_status = body.get("status") if body else None
            if getattr(self, "_scene_npc_status_diag_n", 0) < 12:
                self._scene_npc_status_diag_n = getattr(self, "_scene_npc_status_diag_n", 0) + 1
                self._fight.log(f"[fs] c2gs_set_scene_npc_status obj={_sn_name!r} "
                         f"status={_sn_status!r}")
        except Exception as _e:
            self._fight.log(f"[fs] c2gs_set_scene_npc_status diag failed: {_e}")
        return
