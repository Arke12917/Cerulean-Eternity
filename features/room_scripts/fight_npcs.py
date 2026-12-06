# The NPCs and chests a fight puts into the scene or takes out of it.

from typing import Optional
from features.story_mazes import data as maze_tables
from features.fight_rooms import data as fight_rooms
from features.room_scripts import index as room_index
import state_store
import account_registry
from core import seri


# The NPC and chest behaviour of the scene sync.
class SceneNpcs:
    # Sets the level of an escort NPC in the scene, which scales it to the player.
    def _push_set_npc_level(self, npc_uuid, level: int) -> None:
        try:
            self._fight.push("gs2c_call_scene", {
                "method": "set_npc_level",
                "pack_args": seri.pack(int(npc_uuid), int(level), True),
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene set_npc_level "
                     f"(uuid={npc_uuid}, level={level}) -- escort NPC rescale")
        except Exception as e:
            self._fight.log(f"[fs] push set_npc_level (uuid={npc_uuid}) failed: {e}")

    # Removes the NPC `npc_uuid` from the scene.
    def _push_remove_npc(self, npc_uuid: int) -> None:
        try:
            self._fight.push("gs2c_call_scene", {
                "method": "remove_npc",
                "pack_args": seri.pack(int(npc_uuid)),
                })
        except Exception as e:
            self._fight.log(f"[fs] push remove_npc (uuid={npc_uuid}) failed: {e}")

    # Removes the NPCs a previous connection of this account left behind, which the registry remembers.
    def _flush_leaked_npcs(self, reason: str) -> None:
        if not self._fight.account_id:
            return
        uuids = account_registry.LEAKED_NPCS.pop(self._fight.account_id, None)
        if not uuids:
            return
        self._fight.log(f"[fs] flushing {len(uuids)} leaked NPC uuid(s) for "
                 f"{self._fight.account_id} ({reason}): {sorted(uuids)}")
        for npc_uuid in uuids:
            self._push_remove_npc(npc_uuid)

    # The function module that ends the chain of functional NPC `npc_id` in this scene, or None.
    def _func_npc_end_module(self, npc_id: int):
        try:
            slid = self._fight.scene_state._current_scene_logic_id()
            return room_index.NPC_CHAIN_ENDS.get(slid, {}).get(int(npc_id)) if slid else None
        except Exception:
            return None

    # Whether functional NPC `npc_id` may be talked to again: one retained, a hint or puzzle NPC of the room, or a listed one.
    def _is_repeatable_func_npc(self, npc_id: int) -> bool:
        try:
            if int(npc_id) in getattr(self._fight, "_choose_retained", ()):
                return True
            if maze_tables.HINT_NPCS.get(
                    (self._fight.current_floor_id, self._fight.current_room_num)) == int(npc_id):
                return True
            if int(npc_id) in maze_tables.REPEATABLE_PUZZLE_NPCS.get(
                    (self._fight.current_floor_id, self._fight.current_room_num), ()):
                return True
            slid = self._fight.scene_state._current_scene_logic_id()
            return bool(slid and int(npc_id) in room_index.REPEATABLE_NPCS.get(slid, ()))
        except Exception:
            return False

    # The chest that functional NPC `npc_id` leaves at the end of its chain in this scene, or None.
    def _func_npc_terminal_chest(self, npc_id):
        try:
            slid = self._fight.scene_state._current_scene_logic_id()
            return room_index.NPC_CHESTS.get(slid, {}).get(int(npc_id)) if slid else None
        except Exception:
            return None

    # The events that run after functional NPC `npc_id` has been talked to in this scene, or None.
    def _func_npc_post_module(self, npc_id):
        try:
            slid = self._fight.scene_state._current_scene_logic_id()
            return room_index.NPC_AFTER_EVENTS.get(slid, {}).get(int(npc_id)) if slid else None
        except Exception:
            return None

    # The riddle chest this scene's NPC guards, as its NPC, chest, position and prop NPC, or None.
    def _room_guide_chest(self) -> Optional[dict]:
        try:
            slid = self._fight.scene_state._current_scene_logic_id()
            m = room_index.NPC_CHESTS.get(slid) if slid else None
            if not m:
                return None
            for _nid, _d in m.items():
                return {"npc_id": _nid, "chest_id": _d["chest_id"],
                        "pos_key": _d.get("pos_key"),
                        "prop_npc_id": _d.get("prop_npc_id")}
        except Exception:
            pass
        return None

    # Spawns the riddle chest `chest_id` at `pos_key`, unless the account has opened it already.
    def _push_guide_chest(self, chest_id, pos_key, rotation: int = 0) -> None:
        if chest_id is None or not pos_key:
            self._fight.log(f"[fs] _push_guide_chest: missing chest_id/pos_key "
                     f"(id={chest_id}, pos_key={pos_key})")
            return
        try:
            _opened = (set(state_store.get_opened_box_ids(self._fight.account_id))
                       if self._fight.account_id else set())
            if int(chest_id) in _opened:
                self._fight.log(f"[fs] _push_guide_chest: chest {chest_id} already opened -- not spawning")
                return
            body = {
                "id": int(chest_id),
                "pos_key": pos_key,
                "rotation": rotation,
                "is_play_effect_and_audio": True,
                "status": self._fight.BATTLE_EPISODE_BOX_STATE_OPEN_INTERACTIVE,
                "custom_event_name": "",
            }
            self._fight.push("gs2c_call_scene", {
                "method": "add_episode_box", "pack_args": seri.pack(body)})
            self._fight.log(f"[fs] pushed gs2c_call_scene add_episode_box (BoxGuide riddle "
                     f"chest id={chest_id}, pos_key={pos_key})")
        except Exception as e:
            self._fight.log(f"[fs] _push_guide_chest (id={chest_id}) failed: {e}")

    # Runs the function module `event_name` in the scene.
    def _push_run_func_module(self, event_name) -> None:
        try:
            pack_args = seri.pack(event_name)
            self._fight.push("gs2c_call_scene", {
                "method": "run_func_module",
                "pack_args": pack_args,
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene run_func_module (event_name={event_name!r})")
        except Exception as e:
            self._fight.log(f"[fs] push run_func_module (event_name={event_name!r}) failed: {e}")

    # Removes functional NPC `npc_id` from the scene and remembers that it was removed.
    def _push_remove_functional_npc(self, npc_id) -> None:
        try:
            self._fight._exhibition_npc_removed.add(int(npc_id))
            pack_args = seri.pack(int(npc_id))
            self._fight.push("gs2c_call_scene", {
                "method": "remove_functional_npc",
                "pack_args": pack_args,
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene remove_functional_npc (npc_id={npc_id})")
        except Exception as e:
            self._fight.log(f"[fs] push remove_functional_npc (npc_id={npc_id}) failed: {e}")

    # Adds functional NPC `npc_id` at `pos_key` to the scene, with its arguments `mArgs`.
    # A side story node or a fixed-drop NPC gets its drop list added, and the drop ids are remembered for the room.
    def _push_add_functional_npc(self, npc_id: int, pos_key: str, rotation: int, is_get: bool, mArgs: dict) -> None:
        _ssm_n = self._fight.stage_machine._ss_machine()
        if _ssm_n is not None and "drop_list" not in mArgs and _ssm_n.drop_item_for(npc_id):
            mArgs = dict(mArgs)
            mArgs["drop_list"] = {1: {"id": _ssm_n.drop_item_for(npc_id), "count": 1}}
        if npc_id in fight_rooms.FIXED_DROP_NPCS and "drop_list" not in mArgs:
            mArgs = dict(mArgs)
            mArgs["drop_list"] = {1: {"id": fight_rooms.FIXED_DROP_NPCS[npc_id], "count": 1}}
        if mArgs.get("drop_list"):
            _dl_keys = set()
            try:
                for _u in mArgs["drop_list"].keys():
                    _dl_keys.add(int(_u))
            except Exception:
                pass
            if _dl_keys:
                self._fight._func_npc_drop_uuids[(self._fight.current_floor_id,
                                           self._fight.current_room_num,
                                           int(npc_id))] = _dl_keys
        try:
            pack_args = seri.pack(npc_id, pos_key, rotation, is_get, mArgs)
            self._fight.push("gs2c_call_scene", {
                "method": "add_functional_npc",
                "pack_args": pack_args,
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene add_functional_npc "
                     f"(npc_id={npc_id}, pos_key={pos_key}, is_get={is_get})")
        except Exception as e:
            self._fight.log(f"[fs] push add_functional_npc (npc_id={npc_id}) failed: {e}")

    # Tells the scene whether functional NPC `npc_id` has already been talked to (`is_get`).
    def _push_update_functional_npc_interaction_status(self, npc_id: int, is_get: bool) -> None:
        try:
            pack_args = seri.pack(npc_id, is_get)
            self._fight.push("gs2c_call_scene", {
                "method": "update_functional_npc_interaction_status",
                "pack_args": pack_args,
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene update_functional_npc_"
                     f"interaction_status (npc_id={npc_id}, is_get={is_get})")
        except Exception as e:
            self._fight.log(f"[fs] push update_functional_npc_interaction_status "
                     f"(npc_id={npc_id}) failed: {e}")

    # Tells the scene to sync the common info of NPC `npc_uuid`.
    def _push_sync_scene_comm_info(self, npc_uuid: int, npc_id: Optional[int] = None) -> None:
        try:
            pack_args = seri.pack(npc_uuid, None, npc_id)
            self._fight.push("gs2c_call_scene", {
                "method": "sync_scene_comm_info",
                "pack_args": pack_args,
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene sync_scene_comm_info (npc_uuid={npc_uuid})")
        except Exception as e:
            self._fight.log(f"[fs] push sync_scene_comm_info failed: {e}")

    # Sends the NPCs the server saved for the room (type, hit state, resource), so they come back as they were.
    def _push_sync_server_save_npc(self) -> None:
        if self._fight.current_floor_id is None or self._fight.current_room_num is None:
            return
        _rk = (self._fight.current_floor_id, self._fight.current_room_num)
        if _rk in maze_tables.FRESH_ENTRY_ROOMS:
            return
        _npcs = dict(self._fight._replay_server_save_npc.get(_rk) or {})
        _npcs.update(self._fight._server_save_npc.get(_rk) or {})
        _data = {n: m for n, m in _npcs.items()
                 if isinstance(m, dict) and m.get("res_id") is not None}
        if not _data:
            return
        try:
            self._fight.push("gs2c_call_scene", {
                "method": "sync_server_save_npc_data",
                "pack_args": seri.pack(_data),
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene sync_server_save_npc_data for "
                     f"room_num={self._fight.current_room_num} "
                     f"({[(n, m.get('type'), m.get('can_hit')) for n, m in _data.items()]})")
        except Exception as e:
            self._fight.log(f"[fs] push sync_server_save_npc_data failed: {e}")
