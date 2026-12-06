# The scene state machine of a story chapter node (chapters 4 and later): its rooms, nodes, God skill, banner tasks and settling.

from typing import Optional, TYPE_CHECKING
import time

import state_store
from features.battle_team import story_heroes
from features.story_data import storychap
from features.stage_machines import side_story_machine

if TYPE_CHECKING:
    from fighted import Session as FightSession


# Runs one story chapter for one fight session, following the node the player is in.
# It is a side-story machine whose stage is the chapter's floors, with the node bookkeeping of the story added.
class StoryChapterMachine(side_story_machine.SideStoryMachine):
    # `fight` is the fight session, `point_id` the chapter and `node_id` the node being played.
    # With no node given the chapter's first is taken.
    def __init__(self, fight: "FightSession", point_id, node_id) -> None:
        ch = storychap.CHAPTERS[point_id]
        stage = {"floors": ch["floors"], "task_groups": ch["task_groups"], "tower_id": ch["tower_id"],
                 "tower_char_id": ch["tower_char_id"]}
        super().__init__(fight, point_id, stage=stage)
        self.point_id = point_id    # the chapter, which is the stage id
        self.chapter = ch    # the chapter's data: floors, nodes, tasks and the scene skill
        self.cur_node = node_id or (min(storychap.FIRST_NODES[point_id]) if storychap.FIRST_NODES.get(point_id) else None)    # the node
        node = storychap.NODES.get(self.cur_node)
        self.cur_floor_idx = node["floor_idx"] if node else 1    # the floor of the node, which tells floors that share a map apart
        self.settled: set = set()    # the nodes whose settling was done, so each settles once
        self._pending_god_abort: set = set()    # the God magics of the node just left, removed when the next scene is ready
        self.chains: dict = {}    # the banner task chain of each floor map, from the chapter's per-node tasks
        for per_node in ch["node_tasks"].values():
            for grp, ts in per_node.items():
                self.chains.setdefault(int(grp), ts)
        self.chain_idx: dict = {}    # the position in the banner chain that each floor map has reached
        self.stage["task_groups"] = dict(self.stage["task_groups"])
        for map_id, ts in self.chains.items():
            if ts:
                self.stage["task_groups"].setdefault(str(ts[0]["group"]), ts)

    # Writes a log line with the chapter and the node, so lines of different nodes tell apart.
    def log(self, msg: str) -> None:
        self._fight.log(f"[sc {self.point_id} n{self.cur_node}] {msg}")

    # The floor of the chapter on the map `map_id`; where several floors share a map, the one at or after the node's floor.
    def _floor(self, map_id: int):
        cands = [fl for fl in self.stage["floors"] if fl["map_id"] == map_id]
        if len(cands) <= 1:
            return cands[0] if cands else None
        ahead = [fl for fl in cands if fl["floor_idx"] >= self.cur_floor_idx]
        return min(ahead, key=lambda fl: fl["floor_idx"]) if ahead else max(cands, key=lambda fl: fl["floor_idx"])

    # Whether the door `d` of `room` leads back to a cleared room; a story chapter forbids that on the floors of a chain.
    def _is_backtrack(self, fl: dict, room: dict, d: int) -> bool:
        if room.get("maze_punishment") or not storychap.floor_is_chain(fl):
            return False
        conn = room["connections"].get(str(d))
        return bool(conn) and (fl["map_id"], conn["target_room_num"]) in self.cleared

    # The hero who joins the squad on this floor as (slot, hero id, chapter, floor), or None when the floor has no such hero.
    # The floor's team data bans a hero, and the banned hero joins in the place the data marks.
    def sub_hero(self):
        slot = story_heroes.sub_hero_slot(storychap.floor_team_cfg(self.point_id, self.cur_floor_idx))
        return (slot[0], slot[1], self.point_id, self.cur_floor_idx) if slot else None

    # The scene skill of the chapter, or None when it has none.
    def god_skill_id(self) -> Optional[int]:
        return self.chapter.get("scene_skill_id") or None

    # The level of the chapter's scene skill that the player's finished nodes grant, or 0 when it is not granted.
    # The client drops the skill with each run, so the server pushes it again whenever a scene is ready.
    def _granted_god_skill_level(self):
        sid = self.god_skill_id()
        if not sid or not self._fight.account_id:
            return 0
        finished = {int(x) for x in state_store.get_finished_node_ids(self._fight.account_id)} | set(self.settled)
        lv = 0
        for ch in storychap.CHAPTERS.values():
            if ch.get("scene_skill_id") != sid:
                continue
            for n in ch["nodes"].values():
                if n["type"] != 1 or n["node_id"] not in finished:
                    continue
                fl = storychap.floor_of_node(n)
                for rn in storychap.node_rooms(n):
                    lv = max([lv] + list((fl["rooms"].get(str(rn)) or {}).get("god_skill_levels") or []))
        return lv or self._enabled_without_grant_level(sid, finished)

    # The level 1 of the scene skill `sid` when the chapter's data enables it without any grant list, else 0.
    # Only a chapter whose rooms list no skill levels at all is enabled this way, by a finished or current node's room.
    def _enabled_without_grant_level(self, sid, finished) -> int:
        chapters = [ch for ch in storychap.CHAPTERS.values() if ch.get("scene_skill_id") == sid]
        for ch in chapters:
            for fl in ch["floors"]:
                if any(r.get("god_skill_levels") for r in fl["rooms"].values()):
                    return 0
        for nid in finished | {self.cur_node}:
            n = storychap.NODES.get(nid)
            if not n or n["type"] != 1 or n["point_id"] not in {ch["point_id"] for ch in chapters}:
                continue
            fl = storychap.floor_of_node(n)
            if any((fl["rooms"].get(str(rn)) or {}).get("god_skill_enable") for rn in storychap.node_rooms(n)):
                return 1
        return 0

    # Scene ready: removes the God magics of the node just left, and pushes the scene skill the finished nodes grant.
    def on_scene_ready(self) -> None:
        super().on_scene_ready()
        if self._pending_god_abort:
            ids, self._pending_god_abort = sorted(self._pending_god_abort), set()
            self._fight.squad._push_abort_god_magics(ids)
            self.log(f"God magics of the node just left removed on the first scene of the new node: {ids}")
        sid = self.god_skill_id()
        lv = self._granted_god_skill_level() if sid else 0
        if lv > 0:
            self._fight.squad._push_scene_skill(sid, lv)
            self.log(f"scene skill {sid} level {lv} pushed (granted by a finished node; the client drops it with each run)")

    # The node that the door `d` of `room` on `fl` leads into, or None when it leads to no node.
    def _exit_target_node(self, fl, room, d):
        conn = room["connections"].get(str(d))
        if conn:
            return storychap.node_of_room(self.point_id, fl["floor_idx"], conn["target_room_num"])
        if d == room["end_dir"]:
            nxt = next((f for f in self.stage["floors"] if f["floor_idx"] == fl["floor_idx"] + 1), None)
            return storychap.node_of_room(self.point_id, nxt["floor_idx"], nxt["start_room_num"]) if nxt else None
        return None

    # The doors of the room `room_num` that must not be made, as direction -> the node it leads into.
    # The last room of a node that ends on its own has no door out of the node.
    # The settle panel or the chapter map enters the next node instead.
    def _auto_end_blocked_dirs(self, fl: dict, room: dict, room_num: int) -> dict:
        nid = storychap.node_of_room(self.point_id, fl["floor_idx"], room_num)
        node = storychap.NODES.get(nid) if nid is not None else None
        if not (node and node["type"] == 1 and not node["tp_dir"] and storychap.last_room_num(node) == room_num):
            return {}
        blocked = {}
        for d in side_story_machine.SideStoryMachine._exit_dirs(self, fl, room):
            target = self._exit_target_node(fl, room, d)
            if target is not None and target != nid:
                blocked[d] = target
        return blocked

    # Whether the door `d` of the current room is one that is not made, for the tp points of the session.
    def blocks_exit(self, d: int) -> bool:
        fl, room, key = self._cur()
        return room is not None and d in self._auto_end_blocked_dirs(fl, room, key[1])

    # Whether the current room ends from its own script and has not been cleared, which the scene's finish action then settles.
    def room_ends_from_script(self) -> bool:
        fl, room, key = self._cur()
        return bool(room is not None and room.get("finish_end_action") and key not in self.cleared)

    # The door directions of `room` without the ones that lead out of a node that ends on its own.
    def _exit_dirs(self, fl: dict, room: dict) -> list:
        dirs = super()._exit_dirs(fl, room)
        rn = storychap.room_num_of_id(fl, room["room_id"])
        blocked = self._auto_end_blocked_dirs(fl, room, rn) if rn is not None else {}
        for d, target in blocked.items():
            self.log(f"exit tp{d} of room {rn} not created: the last room of a node that ends on its own (no TpDir); "
                     f"it leads into node {target}, entered through the settle panel / chapter map")
        return [d for d in dirs if d not in blocked]

    # Crossing a door that leaves a node ending on its own is ignored; any other crossing is the side-story machine's.
    def on_judge_tp(self, area_key: str) -> bool:
        m = side_story_machine.TP_AREA.match(area_key) if isinstance(area_key, str) else None
        if m:
            fl, room, key = self._cur()
            if room is not None and int(m.group(1)) in self._auto_end_blocked_dirs(fl, room, key[1]):
                self.log(f"judge_tp {area_key}: ignored -- the exit out of a node that ends on its own (no TpDir) is not offered")
                return True
        return super().on_judge_tp(area_key)

    # Moves the player to the room, and enters the node that room belongs to when it is another.
    def _move_to(self, map_id: int, room_num: int) -> None:
        super()._move_to(map_id, room_num)
        fl = self._floor(map_id)
        if fl is None:
            return
        self.cur_floor_idx = fl["floor_idx"]
        nid = storychap.node_of_room(self.point_id, fl["floor_idx"], room_num)
        if nid is not None and nid != self.cur_node:
            self._enter_node(nid)

    # The God magics that the rooms of `node` start, which are removed when the player leaves it.
    def _god_magics_of(self, node):
        fl = storychap.floor_of_node(node)
        out = set()
        for rn in storychap.node_rooms(node):
            out |= set((fl["rooms"].get(str(rn)) or {}).get("god_magics") or [])
        return out

    # The player enters the node `node_id`: removes the old node's God magics, starts its tasks over and tells the gate.
    # The node's floor scratch is wiped, so the node starts fresh; a failure of the wipe or of the gate is logged only.
    def _enter_node(self, node_id) -> None:
        fight = self._fight
        old = self.cur_node
        self.cur_node = node_id
        node = storychap.NODES[node_id]
        self.log(f"current node {old} -> {node_id} ({node['tag']})")
        if old is not None and old != node_id and old in storychap.NODES:
            ids = sorted(self._god_magics_of(storychap.NODES[old]))
            if ids:
                fight.squad._push_abort_god_magics(ids)
                self.log(f"God magics of the node just left ({old}) removed before the client loads the new node's scene: {ids}")
        self.tasks = {}
        self.accepted_groups = set()
        self.cond_counts = {}
        self.track_task_id = 0
        self.chain_idx = {}
        fight._story_point_id = self.point_id
        fight._story_floor_num = node["floor_idx"]
        if fight.account_id:
            try:
                storychap.reset_persisted(fight.account_id, node_id)
            except Exception as e:
                self.log(f"floor scratch wipe for node {node_id} failed: {e}")
        gate_session = fight._gate_session()
        if gate_session is not None and fight.account_id:
            try:
                gate_session.story_nodes.enter_side_stage(node_id)
            except Exception as e:
                self.log(f"gate sc_set_node({node_id}) failed: {e}")

    # The rooms that a banner task is shown in: the room ids at the head of its "room_contace" entries.
    @staticmethod
    def _contact_rooms(task: dict) -> set:
        out = set()
        for rc in task.get("room_contace") or []:
            head = str(rc).split("&")[0]
            if head.isdigit():
                out.add(int(head))
        return out

    # Sends the banner tasks of the floor's chain, with the task shown on the banner; a floor with no chain sends the plain list.
    # The banner shows one task of the chain at a time, the one of the room the player is in, and the ones before it as done.
    def push_task_list(self):
        fight = self._fight
        chain = self.chains.get(fight.current_floor_id) or []
        if not chain:
            return super().push_task_list()
        idx = self._chain_position(chain)
        for i, t in enumerate(chain):
            if t["id"] not in self.tasks and i < idx:
                self.tasks[t["id"]] = {"state": side_story_machine.TASK_COMPLETE,
                                       "progress": {c["id"]: c["value"] for c in t["conds"]}, "marked": True}
        if chain[idx]["id"] not in self.tasks:
            self._receive_task(chain[idx]["id"], chain[idx])
        done_by_script = [i for i, t in enumerate(chain) if self.tasks.get(t["id"], {}).get("state") == side_story_machine.TASK_COMPLETE]
        all_done = bool(done_by_script) and max(done_by_script) == len(chain) - 1
        if done_by_script:
            idx = max(idx, min(max(done_by_script) + 1, len(chain) - 1))
        self.chain_idx[fight.current_floor_id] = idx
        ids = {t["id"] for t in chain}
        tl = [{"id": t["id"], "state": self._banner_state(i, idx, all_done), "dur_value": 0, "progress": []}
              for i, t in enumerate(chain) if i <= idx]
        active = 0 if all_done else chain[idx]["id"]
        tl.extend(self._tasks_outside_chain(ids))
        if self.track_task_id and self.track_task_id not in ids:
            active = self.track_task_id
        self.track_task_id = active
        fight.push("gs2c_battle_task_list", {"task_list": tl, "mark_task": active})
        self.log(f"battle task banner chain of floor {fight.current_floor_id}: showing {active} (position {idx + 1}/{len(chain)})")

    # The position in `chain` that the banner shows: the first task from the one reached whose room the player is in.
    def _chain_position(self, chain: list) -> int:
        fl, room, key = self._cur()
        idx = self.chain_idx.get(self._fight.current_floor_id, 0)
        rid = room["room_id"] if room else None
        for i in range(idx, len(chain)):
            if rid is not None and rid in self._contact_rooms(chain[i]):
                return i
        return idx

    # The state of the chain's task at position `i` when the banner shows position `idx`.
    # The ones before it, or all when the chain is done, are complete, the one shown is received, and none after it is listed.
    @staticmethod
    def _banner_state(i: int, idx: int, all_done: bool) -> int:
        if i < idx or all_done:
            return side_story_machine.TASK_COMPLETE
        return side_story_machine.TASK_RECEIVE if i == idx else 0

    # The list entries of the received tasks that are not in the chain whose task ids are `ids`.
    def _tasks_outside_chain(self, ids: set) -> list:
        out = []
        for tid, t in self.tasks.items():
            if tid in ids:
                continue
            _, _, cfg = self._group_of(tid)
            if cfg is not None:
                out.append({"id": tid, "state": t["state"], "dur_value": 0, "progress": self._condition_progress(tid, cfg)})
        return out

    # The room's fight ended: clears the room, makes its doors, and settles the node when this is the node's last room.
    # A lost fight, or a room the chapter lacks, is the side-story machine's.
    def on_fight_end(self, body: dict):
        fight = self._fight
        fl, room, key = self._cur()
        args = self.unpack_args(body)
        loss = bool(args) and args[0] is False
        if loss or room is None:
            return super().on_fight_end(body)
        fight.fight_end_seen = True
        self.cleared.add(key)
        self.log(f"fight_end in room {key[1]} (id {room['room_id']}): room cleared")
        fight.push("gs2c_fight_end", {"is_win": True})
        self._open_exits(fl, room, key)
        node = storychap.NODES.get(self.cur_node)
        if self._is_last_room_without_door(node, fl, key):
            self._node_exit(node)

    # Whether `node` is a story node that ends on its own in the last room `key` of the floor `fl`.
    def _is_last_room_without_door(self, node, fl, key) -> bool:
        return bool(node and node["type"] == 1 and node["floor_idx"] == fl["floor_idx"]
                    and storychap.last_room_num(node) == key[1] and not node["tp_dir"])

    # A story of the room begins: when it is the settle story of the node's last room, the node ends with it, at once.
    def on_story_begin(self, story_id) -> None:
        fl, room, key = self._cur()
        if room is None or story_id not in (room.get("settle_stories") or []):
            return
        node = storychap.NODES.get(self.cur_node)
        if not (node and node["type"] == 1 and node["floor_idx"] == fl["floor_idx"] and storychap.last_room_num(node) == key[1]):
            return
        if node["node_id"] in self.settled:
            return
        fight = self._fight
        fight.fight_end_seen = True
        self.cleared.add(key)
        self.log(f"settle story {story_id} begins in the last room of node {node['node_id']} ({node['tag']}): the node ends with it")
        fight.push("gs2c_fight_end", {"is_win": True})
        self._node_exit(node, now=True, keep_run=True)

    # The client asks before the door `tp_dir` in room `room_num` of floor `floor_ord`: settles the node that ends there.
    # Answers whether a node settles. The player's own node is tried first, then every node of the chapter.
    def on_tp_before(self, floor_ord, room_num, tp_dir) -> bool:
        node = storychap.NODES.get(self.cur_node)
        if node and node["tp_dir"] == tp_dir and node["floor_idx"] == floor_ord and storychap.last_room_num(node) == room_num:
            self._node_exit(node)
            return True
        for n in self.chapter["nodes"].values():
            if n["type"] == 1 and n["tp_dir"] == tp_dir and n["floor_idx"] == floor_ord and storychap.last_room_num(n) == room_num:
                self._node_exit(n)
                return True
        self.log(f"221 tp_next_room_before (floor {floor_ord}, room {room_num}, dir {tp_dir}): no node settles here")
        return False

    # Settles the node `node`, once: at once when `now`, else after a running story ends.
    # `keep_run` is passed on to the settling, for a node that ends with its settle story.
    def _node_exit(self, node, now: bool = False, keep_run: bool = False) -> None:
        nid = node["node_id"]
        if nid in self.settled:
            return
        self.settled.add(nid)
        fight = self._fight
        if now:
            self.do_node_exit({"node_id": nid, "tag": node["tag"], "keep_run": keep_run})
            return
        if fight._story_active:
            fight._pending_node_exit = {"node_id": nid, "tag": node["tag"], "sc": True}
            fight._pending_node_exit_defer_started = time.time()
            self.log(f"node {nid} ({node['tag']}) exit deferred until the story ends")
            return
        self.do_node_exit({"node_id": nid, "tag": node["tag"]})

    # Completes every banner task of the chain of the node's floor, so the banner shows the floor as done.
    def _complete_floor_chain(self, node: dict) -> None:
        fl = storychap.floor_of_node(node)
        for t in (self.chains.get(fl["map_id"]) or []) if fl else []:
            cur = self.tasks.get(t["id"])
            if cur is None or cur["state"] != side_story_machine.TASK_COMPLETE:
                self.tasks.setdefault(t["id"], {"state": side_story_machine.TASK_RECEIVE, "progress": {}})
                self._complete_task(t["id"], t)

    # Settles the node of `node_exit`: records it finished, grants its rewards, and tells the client the node and what it unlocks.
    # `node_exit` has the node's id and tag, and `keep_run` when the player stays in the run.
    # Without a gate session the push is dropped.
    def do_node_exit(self, node_exit: dict) -> None:
        fight = self._fight
        nid, tag = node_exit["node_id"], node_exit["tag"]
        gate_session = fight._gate_session()
        if fight.account_id:
            first_clear = state_store.mark_node_finished(fight.account_id, nid)
            if gate_session is not None:
                gate_session.story_nodes.grant_rewards(nid, first_clear)
        if gate_session is None:
            self.log(f"WARNING: node {nid} ({tag}) settled but no live gate session -- chapter_node_save / unlock DROPPED")
            return
        try:
            gate_session.journey_events.refresh()
        except Exception as e:
            self.log(f"journey-event refresh failed (node exit still proceeds): {e}")
        try:
            self._complete_floor_chain(storychap.NODES[nid])
        except Exception as e:
            self.log(f"completing the floor's banner chain failed: {e}")
        gate_session.story_nodes.push_save({"node_id": nid, "result_list": [], "max_node_id": nid})
        unlock_nodes = [{"node_id": nid, "state": 1}] + [{"node_id": u, "state": 2} for u in storychap.unlocks_after(nid)]
        gate_session.story_nodes.push_unlock({"nodes": unlock_nodes})
        self.log(f"node {nid} ({tag}) settled: chapter_node_save + unlock {unlock_nodes}")
        if storychap.story_follows(nid) and not node_exit.get("keep_run"):
            gate_session.progress.leave()
