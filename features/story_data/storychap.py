# Routes, tower layout and unlock order for story chapters 4 and later.

from typing import Optional
import os

from features.story_data import sidestory
import gamedata

# The story chapters from chapter 4 on, built from the game's own chapter, tower and scene logic config.
_PATH = os.path.join(gamedata.DATA_DIR, "storychapters", "chapters.json")
try:
    DATA = gamedata.read_json(_PATH)
except Exception as _e:
    print(f"[gate] WARNING: could not load {_PATH}: {_e}; story chapters 4+ are unavailable")
    DATA = {"chapters": {}, "god_npc_default": 3001000, "choose_npcs": {}}

# Point id (the chapter's episode) -> the chapter with its floors, its rooms and its nodes.
CHAPTERS = {int(k): v for k, v in DATA["chapters"].items()}
# The character used when a chapter names none: the one most tower rows name, the plain Combo character.
GOD_NPC_DEFAULT = DATA["god_npc_default"]
# Choice NPC id -> the scene event logic that handles its options.
CHOOSE_NPCS = {int(k): v for k, v in DATA["choose_npcs"].items()}
sidestory._add_mazes(CHAPTERS)

# The scene skill of a chapter whose God character has no scene skill row, such as Azi's side story.
# The game's skill button needs a row for the id it is given and fails an assert without one.
# This row has one level and no magic, so the button works and its detail panel stays blank.
HEADLESS_SCENE_SKILL = 3001061
for _ch in CHAPTERS.values():
    if (_ch.get("tower_char_id") and not _ch.get("scene_skill_id")
            and any(r.get("god_skill_enable") for _fl in _ch["floors"] for r in _fl["rooms"].values())):
        _ch["scene_skill_id"] = HEADLESS_SCENE_SKILL
        _ch["scene_skill_headless"] = True

# Node id -> the node, with the point it belongs to added.
NODES = {}
for _pt, _ch in CHAPTERS.items():
    for _nid, _n in _ch["nodes"].items():
        _n["point_id"] = _pt
        NODES[int(_nid)] = _n

# Point id -> the nodes of that chapter that no node comes before, where a run can start.
FIRST_NODES = {pt: [n["node_id"] for n in ch["nodes"].values() if not n["pre"]] for pt, ch in CHAPTERS.items()}
# The game's room lock state "unlocked" (locked is 2), the value the tower info carries.
ROOM_LOCK_STATE_UNLOCK = 3
# Point id -> the chapter number that the game lists it under.
CHAPTER_ID_OF_POINT = {pt: ch["chapter_id"] for pt, ch in CHAPTERS.items()}


# Point id -> the EX stage of chapter 7.5, with its tower, floor, room and chapter.
EX_POINTS = {int(k): v for k, v in DATA.get("ex_points", {}).items()}
# The three goals of an EX stage: clear it, clear it in 180 seconds and clear it in 120 seconds.
_EX_STARS = [{"condition_id": 4, "task_type": 1, "arg": [1, 0]}, {"condition_id": 6, "task_type": 4, "arg": [180, 0]}, {"condition_id": 5, "task_type": 4, "arg": [120, 0]}]


# The folder with the squad rules of the game's stages.
_TEAM_DIR = gamedata.DATA_DIR
try:
    _CHAPTER_TEAM = gamedata.read_json(os.path.join(_TEAM_DIR, "chapter_team.json"))
    _FIXED_BUDDY = gamedata.read_json(os.path.join(_TEAM_DIR, "fixed_buddy.json"))
except Exception as _e:
    print(f"[gate] WARNING: could not load chapter_team / fixed_buddy: {_e}; story chapter squads are used as the client sent them")
    _CHAPTER_TEAM, _FIXED_BUDDY = {}, {}
# The game's kinds of squad member: a character of the player, and a fixed robot.
BUDDY_PLAYER, BUDDY_ROBOT = 1, 2


# The squad rule of the floor `floor_idx` of the stage `point_id`, or None when it has none.
# The extracted file keeps a stage's rules as a list, except where the game's own table is a sparse array that does not start at 1
# (chapter 7 EX, stages 10075100 and 910075100, floors 15 to 20): there they are a dict keyed by the floor number as a string.
# Both are read, or every floor of those stages has no rule and ex7-5's reserved seat for Yuli is never found.
def floor_team_cfg(point_id: int, floor_idx: int):
    rows = _CHAPTER_TEAM.get(str(point_id)) or []
    for fc in (rows.values() if isinstance(rows, dict) else rows):
        if isinstance(fc, dict) and fc.get("FloorIdx") == floor_idx:
            return fc
    return None


# A stage's own squad rule sits in the chapter's team table under this number plus the stage's id.
# It is far above every floor number (the largest is 20), so it never meets a floor's rule.
# The client reads that rule before its floor's rule (Lua patch 143), which lets one stage of a floor differ from the others.
STAGE_RULE_BASE = 1000


# The number under which the squad rule that applies to the stage `stage` on the floor `floor_idx` of `point_id` is kept.
# That is the stage's own rule when it has one, else the floor's.
def stage_rule_key(point_id: int, stage: int, floor_idx: int) -> int:
    own = STAGE_RULE_BASE + int(stage)
    return own if floor_team_cfg(point_id, own) is not None else floor_idx


# The squad `team` as the rule of its floor makes it, or `team` itself when the floor has no rule that applies.
# Fixed robots take their seats, banned seats stay empty, and the player's characters keep the others.
# A character that a fixed robot displaced fills the first empty seat, and a robot pool fills what is left.
def correct_fight_team(point_id, floor_idx, team) -> dict:
    cfg = floor_team_cfg(point_id, floor_idx)
    buddys = (team or {}).get("buddys") or []
    if cfg is None or (not (cfg.get("BuddyId") or []) and not any(cfg.get("BanPos") or []) and not any(b.get("buddy_type") == BUDDY_ROBOT for b in buddys)):
        return team
    fixed = [(v or 0) for v in (cfg.get("BuddyId") or [])]
    fixed_ids = {_FIXED_BUDDY[str(f)]["BuddyId"] for f in fixed if f and str(f) in _FIXED_BUDDY}
    ban_ids = set(cfg.get("BanBuddy") or [])
    ban_pos = list(cfg.get("BanPos") or [])
    mine = {b["pos"]: b for b in buddys if b.get("buddy_id") and b.get("buddy_type") == BUDDY_PLAYER and b["buddy_id"] not in fixed_ids}
    seats = []
    for pos in (1, 2, 3):
        fid = fixed[pos - 1] if pos <= len(fixed) else 0
        if fid and str(fid) in _FIXED_BUDDY:
            seats.append({"pos": pos, "type": BUDDY_ROBOT, "id": _FIXED_BUDDY[str(fid)]["BuddyId"], "fixed": True})
        elif pos <= len(ban_pos) and ban_pos[pos - 1]:
            seats.append({"pos": pos, "type": 0, "id": 0, "ban": True})
        else:
            seats.append({"pos": pos, "type": 0, "id": 0})
    first_replaced = first_empty = None
    for seat in seats:
        mb = mine.get(seat["pos"])
        if mb:
            if seat.get("fixed"):
                if first_replaced is None and mb["buddy_id"] not in ban_ids:
                    first_replaced = mb["buddy_id"]
            elif seat.get("ban"):
                pass
            elif mb["buddy_id"] in ban_ids:
                seat["id"] = 0
            else:
                seat["id"], seat["type"] = mb["buddy_id"], BUDDY_PLAYER
        if first_empty is None and not seat.get("ban") and seat["id"] == 0:
            first_empty = seat
    if first_replaced is not None and first_empty is not None:
        first_empty["id"], first_empty["type"] = first_replaced, BUDDY_PLAYER
    pool = cfg.get("RobotPool") or []
    if first_empty is not None and cfg.get("FillRobot") == 1 and pool:
        used = {s["id"] for s in seats if s["id"]}
        empties = [s for s in seats if not s["id"] and not s.get("ban")]
        for rid in pool:
            if not empties:
                break
            bid = _FIXED_BUDDY.get(str(rid), {}).get("BuddyId")
            if bid is None or bid in used or bid in ban_ids:
                continue
            seat = empties.pop(0)
            seat["id"], seat["type"] = bid, BUDDY_ROBOT
            used.add(bid)
    out = dict(team)
    out["buddys"] = [{"buddy_type": s["type"], "buddy_id": s["id"], "pos": s["pos"]} for s in seats if s["id"]]
    if cfg.get("MainPos"):
        out["main_pos"] = cfg["MainPos"]
    return out


# The route of each EX stage by its point id: the tower, floor and room it starts in, and its three goals.
def ex_routes() -> dict:
    return {pt: {"tower_id": e["tower_id"], "floor_id": e["floor_id"], "room_num": e["room_num"], "room_id": e["room_id"], "parent_chapter_id": e["chapter_id"],
                 "star_conditions": [dict(c, arg=list(c["arg"])) for c in _EX_STARS]} for pt, e in EX_POINTS.items()}


# The EX chapters in the form the game lists them, each with its one stage.
# `best_time_of` gives the best clear time of a point, or None; a cleared stage shows the goals of 180 and 120 seconds.
def ex_entries(best_time_of) -> list:
    out = []
    for pt, e in sorted(EX_POINTS.items()):
        bt = best_time_of(pt)
        out.append({"id": e["chapter_id"], "dp": 0, "dp_list": [],
                    "episode_list": [{"id": pt, "chapter_id": e["chapter_id"], "complete_cnt": 1 if bt is not None else 0, "daily_challenge_cnt": 0, "buy_challenge_cnt": 0, "history_max_floor": 0,
                                      "star_staing_state": [1, 1 if bt <= 180 else 0, 1 if bt <= 120 else 0] if bt is not None else []}],
                    "complete": bt is not None})
    return out


# The last node of the chapter `point_id`, the highest of those with no node after them, or None.
def final_node(point_id: int):
    ch = CHAPTERS[point_id]["nodes"]
    ends = [n["node_id"] for n in ch.values() if not n["next_main"]]
    return max(ends) if ends else None


# The chapters in the form the game lists them; one is complete when its last node is in `finished`.
def chapter_entries(finished: set) -> list:
    out = []
    for pt, ch in sorted(CHAPTERS.items()):
        fin = final_node(pt)
        out.append({"id": ch["chapter_id"], "dp": 0, "dp_list": [],
                    "episode_list": [{"id": pt, "chapter_id": ch["chapter_id"], "complete_cnt": 0, "daily_challenge_cnt": 0, "buy_challenge_cnt": 0, "history_max_floor": 0, "star_staing_state": []}],
                    "complete": bool(fin and fin in finished)})
    return out


# Whether `node_id` is a node of a story chapter.
def is_node(node_id) -> bool:
    return node_id in NODES


# The floor that the node `node` lies on, or None.
def floor_of_node(node: dict):
    ch = CHAPTERS[node["point_id"]]
    for fl in ch["floors"]:
        if fl["floor_idx"] == node["floor_idx"]:
            return fl
    return None


# The room number of the room with the id `room_id` on the floor `fl`, ignoring the maze's internal rooms; None when none.
def room_num_of_id(fl: dict, room_id: int) -> Optional[int]:
    for rn, r in fl["rooms"].items():
        if r["room_id"] == room_id and not r.get("maze_origin"):
            return int(rn)
    return None


# The room that the node `node` starts in: its first room, or the floor's start room when it names none.
def first_room_num(node):
    fl = floor_of_node(node)
    if fl is None:
        return None
    rn = room_num_of_id(fl, node["first_room_id"]) if node["first_room_id"] else None
    return rn if rn is not None else fl["start_room_num"]


# The room numbers that belong to the node `node`.
# A node that is alone on its floor owns all of the floor.
# Otherwise it owns the rooms reached from its first room, without crossing into the first room of another node on that floor.
def node_rooms(node):
    fl = floor_of_node(node)
    ch = CHAPTERS[node["point_id"]]
    siblings = [n for n in ch["nodes"].values() if n["type"] == 1 and n["floor_idx"] == node["floor_idx"]]
    own = first_room_num(node)
    if len(siblings) <= 1:
        return {int(rn) for rn, r in fl["rooms"].items() if not r.get("maze_origin")}
    stops = {first_room_num(n) for n in siblings if n["node_id"] != node["node_id"]}
    seen, todo = {own}, [own]
    while todo:
        cur = todo.pop()
        for c in fl["rooms"][str(cur)]["connections"].values():
            t = c["target_room_num"]
            if t not in seen and t not in stops and str(t) in fl["rooms"]:
                seen.add(t)
                todo.append(t)
    return seen


# Whether the floor `fl` is a plain chain of rooms: no room leads to more than two others.
def floor_is_chain(fl: dict) -> bool:
    rooms = {int(rn): r for rn, r in fl["rooms"].items() if not r.get("maze_origin")}
    for rn, r in rooms.items():
        if len({c["target_room_num"] for c in r["connections"].values() if c["target_room_num"] != rn}) > 2:
            return False
    return bool(rooms)


# The node of the chapter `point_id` that owns the room `room_num` of the floor `floor_idx`, or None.
def node_of_room(point_id, floor_idx, room_num):
    ch = CHAPTERS[point_id]
    for n in ch["nodes"].values():
        if n["type"] == 1 and n["floor_idx"] == floor_idx and room_num in node_rooms(n):
            return n["node_id"]
    return None


# The room that ends the node `node`, or None when it names none.
def last_room_num(node):
    fl = floor_of_node(node)
    return room_num_of_id(fl, node["last_room_id"]) if fl and node["last_room_id"] else None


# The story gap nodes that follow the node `node_id` before the next main node, in order.
def gap_nodes_after(node_id: int) -> list:
    n = NODES.get(node_id)
    if not n:
        return []
    ch = CHAPTERS[n["point_id"]]["nodes"]
    gaps, cur = [], n["behind"]
    while cur and cur != n["next_main"] and str(cur) in ch and ch[str(cur)]["type"] == 2:
        gaps.append(cur)
        cur = ch[str(cur)]["behind"]
    return gaps


# Whether a story node comes right after the node `node_id`, either the next main node or a gap.
def story_follows(node_id: int) -> bool:
    n = NODES.get(node_id)
    if not n:
        return False
    ids = [n["next_main"]] + gap_nodes_after(node_id)
    return any(i and NODES.get(i, {}).get("type") == 2 for i in ids)


# The nodes that finishing the node `node_id` opens: the next main node, the gaps after it and the node behind a gap.
def unlocks_after(node_id: int) -> list:
    n = NODES.get(node_id)
    if not n:
        return []
    out = []
    if n["next_main"]:
        out.append(n["next_main"])
    for g in gap_nodes_after(node_id):
        if g not in out:
            out.append(g)
    if n["type"] == 2 and n["behind"] and n["behind"] not in out and str(n["behind"]) in CHAPTERS[n["point_id"]]["nodes"]:
        out.append(n["behind"])
    return out


# The nodes the game lists, as (node id, state) pairs: 1 for a finished node, 2 for one that is open.
# The open ones are what the finished nodes unlock and the first nodes of every chapter.
def node_list_states(finished: set) -> list:
    out, have = [], set()
    for nid in sorted(finished):
        if nid in NODES:
            out.append((nid, 1))
            have.add(nid)
    for nid in sorted(finished):
        if nid in NODES:
            for u in unlocks_after(nid):
                if u not in have and u not in finished:
                    out.append((u, 2))
                    have.add(u)
    for pt, firsts in FIRST_NODES.items():
        for f in firsts:
            if f not in have:
                out.append((f, 2))
                have.add(f)
    return out


# The route of each chapter by its point id: the tower, floor and room of its first node; the chapters have no stars.
def routes() -> dict:
    out = {}
    for pt, ch in CHAPTERS.items():
        firsts = sorted(FIRST_NODES[pt])
        n = NODES[firsts[0]] if firsts else None
        fl = floor_of_node(n) if n and n["floor_idx"] else ch["floors"][0]
        if fl is None:
            fl = ch["floors"][0]
        rn = fl["start_room_num"]
        out[pt] = dict(tower_id=ch["tower_id"], floor_id=fl["map_id"], room_num=rn, room_id=fl["rooms"][str(rn)]["room_id"], cur_tp_dir=0, star_conditions=[],
                       scene_logic=fl["rooms"][str(rn)]["scene_logic"], storychap=True, chapter_id=ch["chapter_id"])
    return out


# The tower of the node `node_id` in the form the game receives, with every floor of its chapter.
# The rooms that are not mazes carry all their doors as unlocked.
def tower_info(node_id, tower_uuid) -> dict:
    node = NODES[node_id]
    ch = CHAPTERS[node["point_id"]]
    return {
        "tower_id": ch["tower_id"],
        "floor_list": sidestory.floor_list(ch["floors"], ROOM_LOCK_STATE_UNLOCK),
        "start_floor_idx": 1,
        "cur_floor_idx": node["floor_idx"],
        "cur_room_num": first_room_num(node),
        "cur_tp_dir": 0,
        "tower_uuid": tower_uuid,
        "node_id": node_id,
    }


# Clears what the account saved about the floor of the node `node_id`; returns how much was cleared, 0 for no floor.
def reset_persisted(account_id: str, node_id: int) -> int:
    import state_store
    node = NODES[node_id]
    fl = floor_of_node(node)
    if fl is None:
        return 0
    return state_store.reset_floor_scratch(account_id, [fl["map_id"]], [r["room_id"] for r in fl["rooms"].values()])
