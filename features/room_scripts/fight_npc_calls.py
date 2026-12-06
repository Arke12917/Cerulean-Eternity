# The NPC scene calls of a fight: scene NPCs, remembered NPCs, talk NPCs and the exhibition.

from features.room_scripts import data as script_settings
from features.room_scripts import index as room_index, kinds as room_kinds
from core import seri

from features.room_scripts.fight_npc_messages import NpcMessages
from core.router import Router
from core.scene_router import SceneCall


# The NPC scene calls of one fight connection.
class NpcCalls(NpcMessages):
    # `fight` is the fight session whose NPC scene calls these are.
    def __init__(self, fight) -> None:
        self._fight = fight    # the fight session this belongs to
        self._fight_scaled_level = None    # the level the escort NPCs are scaled to, the highest low-level enemy seen; none until an enemy shows it
        self._escort_npc_uuids: set = set()    # the escort NPCs created, which are rescaled when the fight level changes; none at the start
        self._hit_switch_audited: set = set()    # the calming hit NPCs already audited, so each is audited once; none at the start
        self._exhibition_npc_by_name: dict = {}    # the exhibition NPC numbers added under each name in a room, which a removal by name uses; none at the start

    # Tells `router` which messages this feature answers.
    def register(self, router: Router) -> None:
        router.add("c2gs_creat_npc", self._on_creat_npc)
        router.add("c2gs_remove_npc", self._on_remove_npc)
        router.add("c2gs_set_scene_npc_status", self._on_set_scene_npc_status)

    # Scene call set_npc_status: records the death of a unit that the scene reports.
    def _scene_set_npc_status(self, call) -> None:
        method = call.method
        body = call.request.body
        if method == "set_npc_status":
            try:
                args = seri.unpack(body.get("pack_args", "")) or []
                uuid = args[0] if len(args) > 0 else None
                status = args[1] if len(args) > 1 else None
                if status == self._fight._CHAR_STATE_DIE:
                    self._fight.combat._record_hero_death(uuid, "call_scene", args[2] if len(args) > 2 else None)
            except Exception as e:
                self._fight.log(f"[fs] set_npc_status pack_args decode failed: {e}")

    # Scene call creat_scene_npc: asks the game to add the scene NPC the scene's script describes, with a number of ours.
    # The script's relation to the player is turned into the camp the game uses.
    def _scene_creat_scene_npc(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "creat_scene_npc":
            try:
                decoded_args = seri.unpack(body.get("pack_args", ""))
                _sn_cfg = decoded_args[0] if len(decoded_args) > 0 else None
                if (isinstance(_sn_cfg, dict) and _sn_cfg.get("ObjName")
                        and _sn_cfg.get("NpcId") is not None):
                    _rel = _sn_cfg.get("Camp")
                    _abs_camp = {2: 1, 4: 2}.get(_rel, _rel)
                    if _abs_camp not in (1, 2):
                        self._fight.log(f"[fs] creat_scene_npc Camp={_rel!r} is not a "
                                 "RELATIONSHIP we know (Jconfig.lua) -- passing "
                                 "through unconverted")
                    self._scene_npc_uuid_n = getattr(self, "_scene_npc_uuid_n", 0) + 1
                    _sn_uuid = script_settings.SCENE_NPC_NUMBERS_FROM + self._scene_npc_uuid_n
                    self._fight.push("gs2c_call_scene", {
                        "method": "add_scene_npc",
                        "pack_args": seri.pack(
                        _sn_cfg["ObjName"],
                        _sn_cfg.get("LevelObjName"),
                        _sn_cfg["NpcId"],
                        _sn_cfg.get("Status", 0),
                        _abs_camp,
                        _sn_cfg.get("Level", 1),
                        not _sn_cfg.get("Impenetrable", False),
                        _sn_uuid,
                        )})
                    if self._scene_npc_uuid_n <= 16:
                        self._fight.log(f"[fs] creat_scene_npc {_sn_cfg['ObjName']!r} "
                                 f"(level_obj={_sn_cfg.get('LevelObjName')!r} "
                                 f"npcid={_sn_cfg['NpcId']} rel={_rel!r} -> "
                                 f"abs_camp={_abs_camp} lvl={_sn_cfg.get('Level', 1)} "
                                 f"penetrable={not _sn_cfg.get('Impenetrable', False)}) "
                                 f"-- pushed add_scene_npc uuid={_sn_uuid}")
                else:
                    self._fight.log(f"[fs] creat_scene_npc unusable pack_args: {decoded_args}")
            except Exception as e:
                self._fight.log(f"[fs] creat_scene_npc failed: {e}")

    # Scene call add_server_save_npc: keeps and audits an NPC the scene asks the server to remember for the room.
    # An NPC that the replay history says was already triggered is made harmless again.
    def _scene_add_server_save_npc(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "add_server_save_npc":
            try:
                decoded_args = seri.unpack(body.get("pack_args", ""))
                _sname = decoded_args[0] if len(decoded_args) > 0 else None
                _mdata = decoded_args[1] if len(decoded_args) > 1 else None
                if (isinstance(_sname, str) and _sname and isinstance(_mdata, dict)
                        and self._fight.current_floor_id is not None
                        and self._fight.current_room_num is not None):
                    _rk = (self._fight.current_floor_id, self._fight.current_room_num)
                    _bucket = self._fight._server_save_npc.setdefault(_rk, {})
                    _prev = _bucket.get(_sname)
                    if (isinstance(_prev, dict) and "can_hit" in _prev
                            and "can_hit" not in _mdata):
                        _mdata["can_hit"] = _prev["can_hit"]
                    _bucket[_sname] = _mdata
                    self._fight.run_audit._audit("server_save_npc", {"name": _sname, "data": _mdata})
                    self._fight.log(f"[fs] add_server_save_npc name={_sname!r} "
                             f"type={_mdata.get('type')} res_id={_mdata.get('res_id')} "
                             f"pos={_mdata.get('pok_key')!r} for room_num="
                             f"{self._fight.current_room_num} -- tracked + audited")
                    _rep_prev = (self._fight._replay_server_save_npc.get(_rk) or {}).get(_sname)
                    if (isinstance(_rep_prev, dict) and _rep_prev.get("can_hit")
                            and not _mdata.get("can_hit")):
                        try:
                            self._fight.push("gs2c_call_scene", {
                                "method": "set_cd_npc_can_hit",
                                "pack_args": seri.pack(_sname, True),
                                })
                            _bucket[_sname]["can_hit"] = True
                            self._fight.log(f"[fs] add_server_save_npc {_sname!r}: replay "
                                     f"history says already-triggered -- re-pushed "
                                     f"set_cd_npc_can_hit(inoffensive)")
                        except Exception as e:
                            self._fight.log(f"[fs] re-assert inoffensive {_sname!r} failed: {e}")
                else:
                    self._fight.log(f"[fs] add_server_save_npc unusable pack_args: {decoded_args}")
            except Exception as e:
                self._fight.log(f"[fs] add_server_save_npc pack_args decode failed: {e}")

    # Scene call set_cd_npc_can_hit: folds whether a remembered NPC can be hit into its saved data, and audits a calming hit once.
    def _scene_set_cd_npc_can_hit(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "set_cd_npc_can_hit":
            try:
                decoded_args = seri.unpack(body.get("pack_args", ""))
                _npc_name = decoded_args[0] if len(decoded_args) > 0 else None
                _can_hit = decoded_args[1] if len(decoded_args) > 1 else None
                if (isinstance(_npc_name, str) and _npc_name
                        and self._fight.current_floor_id is not None
                        and self._fight.current_room_num is not None):
                    _rk = (self._fight.current_floor_id, self._fight.current_room_num)
                    _entry = self._fight._server_save_npc.setdefault(_rk, {}).setdefault(_npc_name, {})
                    _entry["can_hit"] = _can_hit
                    if _can_hit is not None:
                        self._fight.run_audit._audit("server_save_npc",
                                    {"name": _npc_name, "data": _entry})
                    if _can_hit:
                        _hsl = self._fight.scene_state._current_scene_logic_id()
                        _hnie = room_index.CALMING_HITS.get(_hsl or "") or {}
                        _hkey = (_hsl, _npc_name)
                        _restored = ((self._fight._replay_server_save_npc.get(
                            (self._fight.current_floor_id, self._fight.current_room_num)) or {}
                        ).get(_npc_name) or {}).get("can_hit")
                        if (_npc_name in _hnie
                                and _hkey not in self._hit_switch_audited
                                and not _restored):
                            self._hit_switch_audited.add(_hkey)
                            self._fight.run_audit._audit_event_fired(room_kinds.Event.ON_HIT_NPC,
                                                    npc_name=_npc_name)
                    self._fight.log(f"[fs] set_cd_npc_can_hit name={_npc_name!r} "
                             f"can_hit={_can_hit!r} for room_num="
                             f"{self._fight.current_room_num} -- folded into tracked mData"
                             + ("" if _entry.get("res_id") is not None
                                else " (no matching add_server_save_npc yet)"))
                else:
                    self._fight.log(f"[fs] set_cd_npc_can_hit unusable pack_args: {decoded_args}")
            except Exception as e:
                self._fight.log(f"[fs] set_cd_npc_can_hit pack_args decode failed: {e}")

    # Adds a talk NPC to the scene and, unless it is a chain end, remembers it for the room and in the audit.
    # `rotation` is how it faces and `name` is its name when the script gave one.
    # `kind` is "new" for an NPC the script names, and "behavior" for one that has a behavior; only that kind may be moved.
    # An NPC already talked to is added as done, unless it is a chain end or repeatable.
    def _spawn_functional_npc(self, npc_id: int, pos_key: str, rotation, name, kind: str) -> None:
        _is_chain = bool(self._fight.scene_sync._func_npc_end_module(int(npc_id)))
        is_get = ((self._fight.current_floor_id, self._fight.current_room_num,
                   int(npc_id)) in self._fight._interacted_npc_ids
                  and not _is_chain
                  and not self._fight.scene_sync._is_repeatable_func_npc(int(npc_id)))
        if kind == "behavior":
            _pk_override = script_settings.NPC_POSITION_OVERRIDES.get(
                (self._fight.current_floor_id, self._fight.current_room_num, int(npc_id)))
            if _pk_override and _pk_override != pos_key:
                self._fight.log(f"[fs] functional npc {npc_id} spawn key {pos_key!r} -> {_pk_override!r} "
                         f"(room {self._fight.current_floor_id}:{self._fight.current_room_num}, see _FUNC_NPC_POS_KEY_OVERRIDE)")
                pos_key = _pk_override
        self._fight.scene_sync._push_add_functional_npc(npc_id, pos_key, rotation, is_get, {"name": name} if kind == "new" else {})
        if not _is_chain:
            self._fight._room_func_npcs.setdefault(
                (self._fight.current_floor_id, self._fight.current_room_num), {}
            )[int(npc_id)] = {"pos_key": pos_key, "rotation": rotation, "name": name, "kind": kind}
            self._fight.run_audit._audit("npc_spawn", {
                "npc_id": int(npc_id), "pos_key": pos_key, "rotation": rotation, "name": name, "kind": kind})

    # Scene call add_functional_npc_new: adds a talk NPC that the script names, and remembers it for the room.
    # An NPC already talked to is added as done, unless it is a chain end or repeatable.
    def _scene_add_functional_npc_new(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "add_functional_npc_new":
            try:
                decoded_args = seri.unpack(body.get("pack_args", ""))
                self._fight.log(f"[fs] add_functional_npc_new REAL pack_args decoded: {decoded_args}")
                npc_id = decoded_args[0] if len(decoded_args) > 0 else None
                pos_key = decoded_args[1] if len(decoded_args) > 1 else None
                rotation = decoded_args[2] if len(decoded_args) > 2 else None
                name = decoded_args[3] if len(decoded_args) > 3 else None
                if npc_id is not None and pos_key is not None:
                    self._spawn_functional_npc(npc_id, pos_key, rotation, name, "new")
                else:
                    self._fight.log(f"[fs] add_functional_npc_new decoded pack_args missing "
                             f"npc_id/pos_key: {decoded_args}")
            except Exception as e:
                self._fight.log(f"[fs] add_functional_npc_new pack_args decode failed: {e}")

    # Scene call add_functional_npc: adds a behavior NPC, at its overridden position if the room has one, and remembers it.
    # An NPC already talked to is added as done, unless it is a chain end or repeatable.
    def _scene_add_functional_npc(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "add_functional_npc":
            try:
                decoded_args = seri.unpack(body.get("pack_args", ""))
                self._fight.log(f"[fs] add_functional_npc REAL pack_args decoded: {decoded_args}")
                pos_key = decoded_args[1] if len(decoded_args) > 1 else None
                face2_pos_key = decoded_args[2] if len(decoded_args) > 2 else None
                args_map = decoded_args[3] if len(decoded_args) > 3 else None
                npc_id = args_map.get("npc_id") if isinstance(args_map, dict) else None
                if npc_id is not None and pos_key is not None:
                    self._spawn_functional_npc(npc_id, pos_key, face2_pos_key, None, "behavior")
                else:
                    self._fight.log(f"[fs] add_functional_npc decoded pack_args missing "
                             f"npc_id (in args_map)/pos_key: {decoded_args}")
            except Exception as e:
                self._fight.log(f"[fs] add_functional_npc pack_args decode failed: {e}")

    # Scene call remove_exhibition_npc: removes the exhibition NPCs that were added under a name, once each.
    def _scene_remove_exhibition_npc(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "remove_exhibition_npc":
            try:
                _rn = (seri.unpack(body.get("pack_args", "")) or [None])[0]
                _ids = self._exhibition_npc_by_name.pop((self._fight.current_floor_id, self._fight.current_room_num, _rn), [])
                _todo = [i for i in _ids if i not in self._fight._exhibition_npc_removed]
                self._fight.log(f"[fs] remove_exhibition_npc({_rn!r}): {len(_todo)} NPC(s) to remove {_todo}")
                for _i in _todo:
                    self._fight._exhibition_npc_removed.add(_i)
                    self._fight.scene_sync._push_remove_functional_npc(_i)
            except Exception as e:
                self._fight.log(f"[fs] remove_exhibition_npc handling failed: {e}")

    # Scene call add_exhibition_functional_npc: adds an exhibition NPC from its script settings.
    # Its event name is remembered, and one that is removed after use is marked as a one-shot.
    def _scene_add_exhibition_functional_npc(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "add_exhibition_functional_npc":
            try:
                decoded_args = seri.unpack(body.get("pack_args", ""))
                self._fight.log(f"[fs] add_exhibition_functional_npc REAL pack_args decoded: {decoded_args}")
                npc_id = decoded_args[0] if len(decoded_args) > 0 else None
                pos_key = decoded_args[1] if len(decoded_args) > 1 else None
                rotation = decoded_args[2] if len(decoded_args) > 2 else None
                name = decoded_args[3] if len(decoded_args) > 3 else None
                cfg = decoded_args[4] if len(decoded_args) > 4 else None
                is_remove = decoded_args[5] if len(decoded_args) > 5 else None
                event_name = decoded_args[6] if len(decoded_args) > 6 else None
                if npc_id is not None:
                    self._fight._exhibition_npc_removed.discard(npc_id)
                    if isinstance(name, str) and name:
                        _ids = self._exhibition_npc_by_name.setdefault((self._fight.current_floor_id, self._fight.current_room_num, name), [])
                        if npc_id not in _ids:
                            _ids.append(npc_id)
                if npc_id is not None and isinstance(event_name, str) and event_name:
                    self._fight._exhibition_npc_event_names[npc_id] = event_name
                    if is_remove:
                        self._fight._exhibition_npc_oneshot.add(npc_id)
                        self._fight._exhibition_npc_fired.discard(npc_id)
                    self._fight.log(f"[fs] remembered exhibition NPC event_name for npc_id={npc_id}: "
                             f"{event_name!r} (is_remove={is_remove!r}, "
                             f"one-shot={bool(is_remove)})")
                if npc_id is not None and pos_key is not None and isinstance(cfg, dict):
                    mArgs = {
                        "npc_type": 14,
                        "npc_name": name,
                        "interaction_area": cfg.get("InteractionArea"),
                        "use_effect": cfg.get("UseEffect"),
                        "is_has_action": cfg.get("IsHasAction"),
                        "long_press": cfg.get("LongPress"),
                        "long_press_time": cfg.get("LongPressTime"),
                        "long_press_stop": cfg.get("LongPressStop"),
                        "long_press_pause": cfg.get("LongPressPause"),
                    }
                    self._fight.scene_sync._push_add_functional_npc(npc_id, pos_key, rotation, False, mArgs)
                else:
                    self._fight.log(f"[fs] add_exhibition_functional_npc decoded pack_args missing "
                             f"npc_id/pos_key/cfg: {decoded_args}")
            except Exception as e:
                self._fight.log(f"[fs] add_exhibition_functional_npc pack_args decode failed: {e}")
