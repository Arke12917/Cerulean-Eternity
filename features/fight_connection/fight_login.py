# The login of a fight connection: the token says who plays and where the fight starts, and the saved progress is restored.

from typing import Optional
import json

import base64
import skynet_crypt as crypt
from features.story_data import chapter2 as story_ch2
from features.fight_rooms import data as fight_rooms
from features.chapter_nodes import data as chapter_nodes
from features.fight_connection import data as fight_connection
from features.room_scripts import index as room_index
import state_store
import account_store
import account_registry
from features.tome_of_fate import data as tome_data


# The login behaviour of one fight connection.
class FightLogin:
    # `fight` is the fight session whose login this is.
    def __init__(self, fight) -> None:
        self._fight = fight    # the fight session this belongs to
        self.fs_token = None    # the token the fight login came with; it names the hero, the account, the team and the start state, and is logged

    # Answers the game's first message on the fight connection: reads who it is from the token and prepares the fight.
    # `session_id` is the request's session number and `body` its fields (the key half and the token).
    # The token carries the hero, the account, the team and the start state; the answer is plain, then the key is set.
    def handle_fast_login_fs(self, session_id, body: dict) -> None:
        client_dh_b64 = body.get("client_dh_key")
        self.fs_token = body.get("token")
        self._fight.fight_team = None
        parts = (self.fs_token or "").split(":", 4)
        self._login_read_hero(parts)
        self._login_read_account(parts)
        self._login_read_team(parts)
        self._login_read_start_state(parts)
        self._fight._log_authoritative = self._fight.run_audit._has_authoritative_log()
        self._login_cleared_rooms()
        self._login_restore_scene_vars()
        self._login_restore_scene_objs()
        self._login_replay_run()
        self._login_start_room()
        self._fight.log(f"[fs] fast_login_fs from {self._fight.addr} token={self.fs_token!r} "
                 f"dh={client_dh_b64} scene_uuid={body.get('online_scene_uuid')} "
                 f"hero_uuid={self._fight.hero_uuid} account_id={self._fight.account_id} "
                 f"fight_team={self._fight.fight_team} start=(floor={self._fight.current_floor_id}, "
                 f"room_num={self._fight.current_room_num})")
        self._login_reply(session_id)
        self._login_start_encryption(client_dh_b64)
        self._fight.logged_in = True

        self._fight.squad._push_create_battle_team()

        self._fight.scene_sync._push_story_record()

        try:
            self._fight.scene_sync._flush_leaked_npcs("fast_login_fs")
        except Exception as e:
            self._fight.log(f"[fs] leaked-NPC flush at login failed: {e}")

    # Reads the hero from the first part of the token, and falls back to hero 1 when it is not a number.
    def _login_read_hero(self, parts: list) -> None:
        try:
            self._fight.hero_uuid = int(parts[0])
        except (ValueError, IndexError):
            self._fight.hero_uuid = 1
            self._fight.log(f"[fs] WARNING: couldn't parse hero_uuid from token {self.fs_token!r}; defaulting to 1")

    # Reads the account from the token, makes this connection its fight session and holds the account in the store.
    def _login_read_account(self, parts: list) -> None:
        if len(parts) > 1 and parts[1]:
            try:
                self._fight.account_id = base64.urlsafe_b64decode(parts[1]).decode()
            except Exception as e:
                self._fight.log(f"[fs] WARNING: couldn't decode account_id from token: {e}")
        if self._fight.account_id:
            _prev_state = account_registry.REGISTRY.get(self._fight.account_id)
            _prev = _prev_state.fight_session if _prev_state is not None else None
            if _prev is not None and _prev is not self._fight and _prev._rec_detached:
                _prev._rec_kick("replaced by a new fight login")
            account_registry.REGISTRY.register_fight(self._fight.account_id, self._fight)
            try:
                account_store.get_store().acquire(self._fight.account_id)
                self._fight._account_acquired = True
            except account_store.AccountMissing:
                self._fight.log(f"[fs] WARNING: account {self._fight.account_id!r} not in the store")

    # Reads the team that the gate chose for the fight from the token.
    def _login_read_team(self, parts: list) -> None:
        if len(parts) > 2 and parts[2]:
            try:
                self._fight.fight_team = json.loads(base64.urlsafe_b64decode(parts[2]).decode())
            except Exception as e:
                self._fight.log(f"[fs] WARNING: couldn't decode fight_team from token: {e}")

    # Reads where the fight starts and what kind of stage it is from the token: the floor, the room and the node.
    def _login_read_start_state(self, parts: list) -> None:
        if len(parts) > 3 and parts[3]:
            try:
                start_state = json.loads(base64.urlsafe_b64decode(parts[3]).decode())
                self._fight.current_floor_id = start_state.get("map_id")
                self._fight.current_room_num = start_state.get("room_num")
                self._fight.current_point_id = start_state.get("point_id")
                self._fight.log(f"[fs] DIAGNOSTIC start_state decoded: {start_state} -> "
                         f"current_floor_id={self._fight.current_floor_id!r} "
                         f"current_room_num={self._fight.current_room_num!r} "
                         f"current_point_id={self._fight.current_point_id!r} "
                         f"(a Tome of Fate stage: {self._fight.current_point_id in tome_data.STAGES})")
                _ifi = start_state.get("infinite_floor_idx")
                if _ifi:
                    self._fight._infinite_floor_idx = int(_ifi)
                    self._fight._infinite_time_base = int(start_state.get("infinite_cum_time") or 0)
                _bti = start_state.get("buddy_teach_floor_idx")
                if _bti:
                    self._fight._buddy_teach_floor_idx = int(_bti)
                _cri = start_state.get("curse_ring_floor_idx")
                if _cri:
                    self._fight.tome._curse_ring_floor_idx = int(_cri)
                self._fight._story_point_id = start_state.get("story_point_id")
                _sfn = start_state.get("story_floor_num")
                self._fight._story_floor_num = int(_sfn) if _sfn else None
                self._fight._team_pushed_by_gate = bool(start_state.get("team_pushed"))
                self._fight._ch2_node_id = start_state.get("ch2_node_id")
                self._fight._ch3_node_id = start_state.get("ch3_node_id")
                self._fight._sc_node_id = start_state.get("sc_node_id")
                if self._fight._ch3_node_id:
                    self._fight.log(f"[fs] CH3 node fight [ENTRY-PATH ONLY]: "
                             f"node_id={self._fight._ch3_node_id} "
                             f"floor_map={self._fight.current_floor_id} "
                             f"room_num={self._fight.current_room_num}")
                self._fight._run_is_genuine_continue = bool(start_state.get("is_continue"))
                self._fight._pending_hazard_redirect_room_id = start_state.get("redirect_hazard_room_id")
                if self._fight._ch2_node_id:
                    self._fight.log(f"[fs] CH2 node fight: node_id={self._fight._ch2_node_id} "
                             f"floor_map={self._fight.current_floor_id} "
                             f"room_num={self._fight.current_room_num}"
                             + (" [genuine Continue]" if self._fight._run_is_genuine_continue else ""))
            except Exception as e:
                self._fight.log(f"[fs] WARNING: couldn't decode start_state from token: {e}")

    # Starts from the rooms the account cleared and the God skill level its finished nodes gave, unless a log decides.
    def _login_cleared_rooms(self) -> None:
        if self._fight.account_id:
            self._fight._cleared_rooms = (
                set() if (self._fight._log_authoritative or self._fight._ch3_node_id)
                else state_store.get_cleared_room_keys(self._fight.account_id))
            finished_node_ids = state_store.get_finished_node_ids(self._fight.account_id)
            self._fight._known_god_skill_level = max(
                [lvl for node_id, lvl in chapter_nodes.NODE_MIN_GOD_SKILL_LEVEL_ON_FINISH.items()
                 if node_id in finished_node_ids],
                default=0)

            self._login_ch2_preseed(finished_node_ids)

    # Marks the rooms of earlier finished chapter 2 nodes as cleared, entered once and with their one-shot areas removed.
    # `finished_node_ids` are the nodes the account has finished; only nodes before the current one on this floor count.
    # It runs on a cold start with no authoritative run log, so the rooms of earlier nodes are not played again.
    def _login_ch2_preseed(self, finished_node_ids: list) -> None:
        if (self._fight._ch2_node_id and self._fight.current_floor_id is not None
                and not self._fight._log_authoritative):
            try:
                _cur = story_ch2.STORY.node_floors.get(self._fight._ch2_node_id, {})
                _smap = self._fight.current_floor_id
                _logic_to_num = {
                    r["logic_num"]: rn
                    for rn, r in fight_rooms.MAP_CONNECT.get(_smap, {}).items()
                }
                _num_to_logic = {rn: lg for lg, rn in _logic_to_num.items()}
                _preseed_nums = set()
                for _mid, _minfo in story_ch2.STORY.node_floors.items():
                    if _minfo.get("scene_map") != _smap:
                        continue
                    if _mid >= self._fight._ch2_node_id:
                        continue
                    if _mid not in finished_node_ids:
                        continue
                    for _fid, _rn in chapter_nodes.node_logic_range_rooms(
                            _smap, _minfo.get("first_room_id"),
                            _minfo.get("last_room_id")):
                        _preseed_nums.add(_rn)
                _cur_last_num = _logic_to_num.get(_cur.get("last_room_id"))
                _preseed_nums.discard(_cur_last_num)
                _preseed_ids = {_num_to_logic[_rn] for _rn in _preseed_nums
                                if _rn in _num_to_logic}
                for _rn in sorted(_preseed_nums):
                    _rid = _num_to_logic.get(_rn)
                    if _rid is None:
                        continue
                    _rk = (_smap, _rn)
                    self._fight._cleared_rooms.add(_rk)
                    self._fight.room_sync_vars.setdefault(_rk, {})["first_enter"] = True
                    state_store.mark_story_record(self._fight.account_id, _rid, -1)
                    _areas = room_index.ONCE_AREAS.get(_rid, [])
                    for _ak in _areas:
                        state_store.mark_area_removed(
                            self._fight.account_id, _smap, _rn, _ak, None)
                    self._fight.log(f"[fs] CH2 cold-start: pre-seeded room {_rk} "
                             f"(room_id={_rid}) as cleared + first_enter=true "
                             f"+ {len(_areas)} one-shot area(s) removed "
                             f"({_areas}) -- belongs to a prior finished ch2 "
                             f"node on floor {_smap}")
                if not _preseed_ids:
                    self._fight.log(f"[fs] CH2 cold-start: node {self._fight._ch2_node_id} "
                             f"on floor {_smap} -- no prior finished ch2 "
                             f"node rooms to pre-seed")
            except Exception as _e:
                self._fight.log(f"[fs] CH2 cold-start pre-seed failed "
                         f"(fight still proceeds): {_e}")

    # Restores the scene variables that were saved with the account, unless the run log decides them.
    def _login_restore_scene_vars(self) -> None:
        if (self._fight.account_id and not self._fight._log_authoritative
                and self._fight.run_audit._audit_scope() != "ch3"):
            try:
                _psv = state_store.get_persisted_scene_vars(self._fight.account_id)
                _tw = _psv.get("tower") or {}
                for _k, _v in _tw.items():
                    self._fight.tower_sync_vars.setdefault(_k, _v)
                _n_rooms = 0
                for _rkey, _rdata in _psv.items():
                    if _rkey == "tower" or not isinstance(_rdata, dict):
                        continue
                    try:
                        _f, _r = _rkey.split(":")
                        _rk = (int(_f), int(_r))
                    except (ValueError, AttributeError):
                        continue
                    _cust = _rdata.get("custom") or {}
                    if _cust:
                        self._fight.room_sync_vars.setdefault(_rk, {}).update(_cust)
                    _fev = _rdata.get("forever") or []
                    if _fev:
                        self._fight._forever_vars.setdefault(_rk, set()).update(_fev)
                    if _cust or _fev:
                        _n_rooms += 1
                if _tw or _n_rooms:
                    self._fight.log(f"[fs] restored persisted scene vars: "
                             f"{len(_tw)} tower-wide, {_n_rooms} room(s)")
            except Exception as _e:
                self._fight.log(f"[fs] persisted scene-var restore failed "
                         f"(fight still proceeds): {_e}")

    # Restores the scene objects that were saved shown or hidden, unless the run log decides them.
    def _login_restore_scene_objs(self) -> None:
        if (self._fight.account_id and not self._fight._log_authoritative
                and self._fight.run_audit._audit_scope() != "ch3"):
            try:
                _pso = state_store.get_persisted_scene_objs(self._fight.account_id)
                _n_obj_rooms = 0
                for _okey, _paths in _pso.items():
                    try:
                        _of, _or = _okey.split(":")
                        _ork = (int(_of), int(_or))
                    except (ValueError, AttributeError):
                        continue
                    if isinstance(_paths, dict) and _paths:
                        _sl = self._fight.scene_state._current_scene_logic_id(_ork[0], _ork[1])
                        _mgd = room_index.ENTRY_OBJECTS.get(_sl, ()) if _sl else ()
                        _keep = {_p: {"visible": bool(_v)}
                                 for _p, _v in _paths.items() if _p not in _mgd}
                        if _keep:
                            self._fight._scene_obj_visible.setdefault(_ork, {}).update(_keep)
                            _n_obj_rooms += 1
                if _n_obj_rooms:
                    self._fight.log(f"[fs] restored persisted scene objs: "
                             f"{_n_obj_rooms} room(s)")
            except Exception as _e:
                self._fight.log(f"[fs] persisted scene-obj restore failed "
                         f"(fight still proceeds): {_e}")

    # Rebuilds the run from its log and fills in what the log lacks from the saved progress.
    def _login_replay_run(self) -> None:
        if self._fight.account_id:
            self._login_replay_audit()
            self._login_backfill_progress()

    # Adds the cleared rooms and the opened doors that the log lacks but the finished nodes of the account show.
    def _login_backfill_progress(self) -> None:
        self._backfill_cleared_rooms()
        self._backfill_route_status()

    # Adds the rooms of finished nodes that the audit log has no cleared row for; a failure is logged and ends the backfill.
    def _backfill_cleared_rooms(self) -> None:
        try:
            finished_nodes = set(state_store.get_finished_node_ids(self._fight.account_id))
            cleared_keys = state_store.get_cleared_room_keys(self._fight.account_id)
            backfilled = []
            for floor_id, rooms in fight_rooms.MAP_CONNECT.items():
                for room_num, room_data in rooms.items():
                    room_key = (floor_id, room_num)
                    owner = self._backfill_room_owner(room_key, room_data, finished_nodes, cleared_keys)
                    if owner:
                        self._fight._cleared_rooms.add(room_key)
                        backfilled.append((room_key, owner))
            if backfilled:
                self._fight.log(f"[fs] _cleared_rooms backfilled from persisted "
                         f"cleared_room_keys (audit log had no room_cleared "
                         f"row, but the owning node is genuinely finished): "
                         f"{backfilled}")
        except Exception as e:
            self._fight.log(f"[fs] _cleared_rooms backfill failed: {e}")

    # The node that owns a room that should be backfilled as cleared, or None when it should not be.
    # A room already cleared, or never cleared on a fresh run, or owned by an unfinished node is left alone.
    # So is a room of the run's own start node or a later one, which is logged.
    def _backfill_room_owner(self, room_key: tuple, room_data: dict, finished_nodes: set, cleared_keys: set) -> Optional[tuple]:
        if room_key in self._fight._cleared_rooms:
            return None
        if self._fight._run_start_ci is None and room_key not in cleared_keys:
            return None
        owner = chapter_nodes.LAST_ROOM_ID_TO_NODE.get(room_data.get("logic_num"))
        if not (owner and owner[0] in finished_nodes):
            return None
        if self._fight._run_start_ci is not None:
            owner_ci = chapter_nodes.NODE_CHAIN_INDEX.get(owner[0])
            if owner_ci is not None and owner_ci >= self._fight._run_start_ci:
                self._fight.log(f"[fs] _cleared_rooms backfill: "
                         f"SKIPPING {room_key} (owner node "
                         f"{owner[0]} order {owner_ci} >= "
                         f"this run's own start order "
                         f"{self._fight._run_start_ci} -- it's the "
                         f"retry target itself or later, not "
                         f"a durably-earlier finished node)")
                return None
        return owner

    # Opens for good the doors that a fight end opens, in rooms of nodes finished before this run; a failure is logged.
    def _backfill_route_status(self) -> None:
        try:
            finished_nodes = set(state_store.get_finished_node_ids(self._fight.account_id))
            room_to_node: dict = {}
            for node_id, node_rooms in chapter_nodes.NODE_BACKTRACK_ROOMS.items():
                for room_key in node_rooms:
                    room_to_node.setdefault(room_key, node_id)
            route_status = state_store.get_route_status(self._fight.account_id)
            backfilled: list = []
            for scene_id, directions in room_index.FIGHT_END_DOORS.items():
                logic_num = next((ln for ln, info in fight_rooms.ROOM_EVENTS.items()
                                  if info.get("scene_logic_id") == scene_id), None)
                if logic_num is None:
                    continue
                for floor_id, rooms in fight_rooms.MAP_CONNECT.items():
                    for room_num, room_data in rooms.items():
                        if room_data.get("logic_num") != logic_num:
                            continue
                        if self._is_finished_earlier(room_to_node.get((floor_id, room_num)), finished_nodes):
                            self._open_fight_end_routes(floor_id, room_num, room_data, directions, route_status, backfilled)
            if backfilled:
                self._fight.log(f"[fs] route_status backfilled for FIGHT_END-gated "
                         f"TP direction(s) whose owning node is strictly "
                         f"earlier than this run's own retry target: "
                         f"{backfilled}")
        except Exception as e:
            self._fight.log(f"[fs] route_status backfill failed: {e}")

    # Whether `owner` is a finished node that comes strictly before the node this run started in.
    def _is_finished_earlier(self, owner, finished_nodes) -> bool:
        if owner is None or owner not in finished_nodes:
            return False
        if self._fight._run_start_ci is not None:
            owner_ci = chapter_nodes.NODE_CHAIN_INDEX.get(owner)
            if owner_ci is not None and owner_ci >= self._fight._run_start_ci:
                return False
        return True

    # Saves as open the routes through the fight end doors of one room, skipping those already known or with no target room.
    # `route_status` is the saved routes, kept in step, and the keys newly opened are added to `backfilled`.
    def _open_fight_end_routes(self, floor_id: int, room_num: int, room_data: dict, directions: set, route_status: dict, backfilled: list) -> None:
        for direction in directions:
            target = (room_data.get("connections", {})
                      .get(direction, {}).get("target_room_num"))
            if target is None:
                continue
            low, high = sorted((int(room_num), int(target)))
            key = f"{floor_id}:{low}-{high}"
            if key in route_status:
                continue
            state_store.set_route_status(
                self._fight.account_id, floor_id, room_num, target, True)
            route_status[key] = True
            backfilled.append(key)

    # Rebuilds the state of the run from its log.
    def _login_replay_audit(self) -> None:
        try:
            self._fight.run_audit._replay_run_audit()
        except Exception as _e:
            self._fight.log(f"[fs] run-audit slice-replay failed "
                     f"(fight still proceeds): {_e}")

    # Notes whether the room the fight starts in was cleared.
    def _login_start_room(self) -> None:
        if self._fight.current_floor_id is not None and self._fight.current_room_num is not None:
            self._fight.fight_end_seen = (self._fight.current_floor_id, self._fight.current_room_num) in self._fight._cleared_rooms

    # Answers the game in plain: this connection's key half and the number that lets it recover a dropped connection.
    def _login_reply(self, session_id: int) -> None:
        server_dh = crypt.dhexchange(self._fight.server_key)
        server_dh_b64 = crypt.base64encode(server_dh)

        resp = {
            "errcode": 0,
            "server_dh_key": server_dh_b64,
            "recover_session": self._fight._rec_allocate(),
        }
        packed = self._fight.host.gen_response("c2gs_fast_login_fs", session_id, resp)
        self._fight.log(f"[fs] fast_login_fs resp ({len(packed)}B): {packed.hex()}")
        self._fight.send_packet(packed, fight_connection.FAST_LOGIN_PROTO_ID, plain=True)

    # Agrees the key with the game's half and starts the two cipher streams, or stays plain without a key half.
    def _login_start_encryption(self, client_dh_b64) -> None:
        if client_dh_b64:
            client_dh = crypt.base64decode(client_dh_b64)
            secret = crypt.dhsecret(client_dh, self._fight.server_key)
            key = crypt.make_rc4_key(secret, start=fight_connection.RC4_COUNTER_START)
            self._fight.rc4_w = crypt.RC4(key)
            self._fight.rc4_r = crypt.RC4(key)
            self._fight.log(f"[fs] login OK secret={secret.hex()} rc4 keyed (counters 4-7)")
        else:
            self._fight.log("[fs] WARNING: no client_dh_key; staying Plain")
