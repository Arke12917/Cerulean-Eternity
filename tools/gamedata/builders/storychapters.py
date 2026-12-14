# Generate gate/data/storychapters/chapters.json: the real floors / rooms / nodes of the story chapters 4+ (and the sub story), from the client's OWN static config. Nothing per-chapter is hand-typed.
#
# Run it with tools/gamedata/build.py
#
# Reuses tools/sidestory.py's readers (luarawconfig bundle: tower / tower_floor / tower_map_connect / tower_room / scene_logic; luaconfig bundle: chapter.* and battle.*). Per chapter point
# (chapter_point FightType 10 = LONG_CHAPTER):
#   tower_id            chapter_point.FightId
#   floors              ALL floors of the tower (tower.FloorGroup), rooms exactly as sidestory emits them
#   nodes               chapter_node rows whose EpisodeId is the point: type (1 battle / 2 story), tag, floor_idx, first/last room id, TpDir, next-main / gap ("behind") links, story id (Param of a story node)
#   task_groups         battle task groups the room scripts add / complete
# Design rules (user 2026-11-01, memory feedback-ch4plus-universal-setup): universal setup, no mid-node resume, no-backtrack by default.
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sidestory as g

# chapter ids to build -> label. Point / tower / nodes are all read from config.
CHAPTERS = {10041: "ch4", 10051: "ch5", 10061: "ch6", 10071: "ch7", 10075: "ch7ex", 10081: "ch8", 11001: "eons",
            # the Side Story dungeons (chapter-select page 2): FightType 10 chapters whose nodes (chapter_node ids 9001..9805, EpisodeId 10019xxx) are listed by chapter_episode_node. Chapter
            # 92031 (Azi, tower 319) shipped with Condition 999 = "Stay Tuned" in every capture; it is built too since 2026-11-14 (luaconfig #65 opens the chapter row on all three targets).
            90011: "side1", 92011: "side2", 92021: "side3", 92031: "side8", 92041: "side4", 92051: "side5", 92061: "side6", 92071: "side7"}
EXTRA_POINTS = {}
# The chapters' EX ("challenge") stages: difficulty chapter -> label. Single-room boss arenas, shaped like the ch1-3 EX stages in gated.EX_POINT_TO_TOWER. They also gate the next chapter
# (chapter.Condition = cond_episode_had_pass of the previous chapter's EX point), so each is needed for the story to continue.
EX_CHAPTERS = {20041: "ch4ex", 20051: "ch5ex", 20061: "ch6ex", 20071: "ch7ex_boss", 20081: "ch8ex", 20091: "eonsex"}


# {key: {field: value}} (non-table fields; table fields as lists) of a luaconfig chunk.
def chunk_rows(name):
    rows = g.lua('''LanguageMgr = setmetatable({}, {__index = function() return function(_, n) return "T:" .. tostring(n) end end})
local t = dofile("@DIR/f0.lua")
local ids = {} for id in pairs(t) do ids[#ids+1] = id end table.sort(ids, function(a, b) return tostring(a) < tostring(b) end)
for _, id in ipairs(ids) do local v = t[id] local out = {}
  for k, x in pairs(v) do
    if type(x) == "table" then local p = {} for _, y in ipairs(x) do p[#p+1] = tostring(y) end out[#out+1] = k .. "=[" .. table.concat(p, ",") .. "]"
    else out[#out+1] = k .. "=" .. tostring(x) end
  end
  table.sort(out) print(tostring(id) .. "\\t" .. table.concat(out, "\\t"))
end''', g.cfg_chunk(name))
    out = {}
    for l in rows:
        parts = l.split('\t')
        row = {}
        for p in parts[1:]:
            k, _, v = p.partition('=')
            row[k] = v
        out[parts[0]] = row
    return out


# ({story ids a PLAY_STORY action plays with IsSettleStory = true}, FinishiConditionDict is empty). A settle story is the node-ending story: the client delays the room's fight_end while it plays
# (scene_logic.lua fight_end) and shows the node settle only after the server's gs2c_chapter_node_save (tower_mgr.lua on_chapter_node_save -> record_fight_end_node_data /
# check_show_recore_node_save); a room with an EMPTY FinishiConditionDict never reports a fight_end of its own.
def room_story_facts(asset_key):
    rows = g.lua('''local t = dofile("@DIR/f0.lua")
local function walk(x, f) if type(x) == "table" then f(x) for _, v in pairs(x) do walk(v, f) end end end
local seen = {}
walk(t.Events or {}, function(n) if n.Type == 10 and n.IsSettleStory == true and n.StoryId and not seen[n.StoryId] then seen[n.StoryId] = true print("S " .. n.StoryId) end end)
print("E " .. tostring(next(t.FinishiConditionDict or {}) == nil))''', g.text(asset_key))
    stories = [int(l.split()[1]) for l in rows if l.startswith('S ')]
    empty = any(l == 'E true' for l in rows)
    return stories, empty


# {task id: {group, sort, pre, room_contace [str]}} of every battle_task row (the cosmetic "Find X" chains: Group == a floor's map id; RoomContace = the room(s) the navigator points at, as
# "<room id>" or "<room id>&<target>").
def chain_rows():
    rows = g.lua('''LanguageMgr = setmetatable({}, {__index = function() return function(_, n) return "T:" .. tostring(n) end end})
local t = dofile("@DIR/f0.lua")
for id, v in pairs(t) do print(id .. "|" .. v.Group .. "|" .. tostring(v.Sort) .. "|" .. tostring(v.PreTaskId or 0) .. "|" .. table.concat(v.RoomContace or {}, ",")) end''', g.cfg_chunk('XLS/battle/battle_task.lua'))
    out = {}
    for l in rows:
        tid, grp, sort, pre, rc = l.split('|')
        out[int(tid)] = {'group': int(grp), 'sort': int(sort), 'pre': int(pre), 'room_contace': [x for x in rc.split(',') if x]}
    return out


def ival(row, key, default=0):
    v = row.get(key)
    if v in (None, '', 'nil'):
        return default
    try:
        return int(v)
    except ValueError:
        return default


# The levels a room script sets through SET_GOD_SKILL_LEVEL (LOGIC_ACTION 45, SkillLevel): the grant of the chapter's scene skill (ch6's 6-3 sets level 1 of the Mist-clearing Lamp, scene_skill 3001063).
# The client keeps that level (TowerMgr.v_scene_skill_data) only for the run, so a node entered later needs it pushed again (fighted / storychap_sm).
def god_skill_levels(asset_key):
    body = '''local t = dofile("@DIR/f0.lua")
local lv = {}
local function walk(x, f) if type(x) == "table" then f(x) for _, v in pairs(x) do walk(v, f) end end end
walk(t.Events or {}, function(n) if n.Type == 45 and n.SkillLevel ~= nil then lv[#lv + 1] = n.SkillLevel end end)
table.sort(lv) print(table.concat(lv, ","))'''
    rows = g.lua(body, g.text(asset_key))
    return sorted({int(x) for x in rows[0].split(',') if x}) if rows else []


# True when a room script switches the stage-skill button on (ENABLE_GOD_SKILL, LOGIC_ACTION 17, Enable = true). The button shows only while the client holds the scene skill's data
# (TowerMgr.v_scene_skill_data, from the server's gs2c_scene_skill), which a SET_GOD_SKILL_LEVEL grant makes the client report; a chapter that enables the button but never grants a level
# (side6 'An Old Friend Returns', the Sprint Boost skill 3290001, one level only) needs the server to supply it (fight/storychap_sm.py).
def god_skill_enable(asset_key):
    body = '''local t = dofile("@DIR/f0.lua")
local on = false
local function walk(x, f) if type(x) == "table" then f(x) for _, v in pairs(x) do walk(v, f) end end end
walk(t.Events or {}, function(n) if n.Type == 17 and n.Enable == true then on = true end end)
print(on and "1" or "0")'''
    rows = g.lua(body, g.text(asset_key))
    return bool(rows) and rows[0].strip() == '1'


# Ids of battle.scene_skill (a tower's TowerCharId that is one of them IS the tower's scene skill: ch6/ch7 3001063 = Mist-clearing Lamp, ch4/ch5 3001104).
def load_scene_skill_ids():
    body = '''LanguageMgr = setmetatable({}, {__index = function() return function(_, n) return "T:" .. tostring(n) end end})
local t = dofile("@DIR/f0.lua")
local o = {} for id in pairs(t) do o[#o + 1] = id end table.sort(o) print(table.concat(o, ","))'''
    rows = g.lua(body, g.cfg_chunk('XLS/battle/scene_skill.lua'))
    return {int(x) for x in rows[0].split(',') if x}


def main():
    scene_skill_ids = load_scene_skill_ids()
    chapter = chunk_rows('XLS/chapter/chapter.lua')
    point = chunk_rows('XLS/chapter/chapter_point.lua')
    node = chunk_rows('XLS/chapter/chapter_node.lua')
    all_tasks = g.load_battle_tasks()
    chain_cfg = chain_rows()
    tower_chars = g.load_tower_chars()
    out = {}
    plan = []
    for cid, label in CHAPTERS.items():
        pt = int(chapter[str(cid)]['Point'].strip('[]').split(',')[0])
        plan.append((pt, label, cid))
    for pt, (label, cid) in EXTRA_POINTS.items():
        plan.append((pt, label, cid))
    for pt, label, cid in plan:
        prow = point.get(str(pt))
        if prow is None:
            # the extra points (ex 7) are not in chapter_point: borrow the chapter's own tower
            prow = point[str(int(chapter[str(cid)]['Point'].strip('[]').split(',')[0]))]
        tower_id = ival(prow, 'FightId')
        floors = g.tower_floors(tower_id)
        out_floors = []
        for f in floors:
            rooms = g.floor_rooms(f['map_id'])
            starts = [rn for rn, r in rooms.items() if r['start_dir'] > 0]
            ends = [rn for rn, r in rooms.items() if r['end_dir'] > 0]
            for rn, r in rooms.items():
                r['scene_logic'] = g.room_scene_logic(r['room_id'])
                key = g.scene_logic_asset(r['scene_logic'], r['room_id'])
                r['scene_logic_asset'] = key
                r['fight_end_gated_dirs'] = g.fight_end_gated_dirs(key) if key else []
                r['settle_stories'], r['finish_empty'] = room_story_facts(key) if key else ([], False)
                r['god_skill_levels'] = god_skill_levels(key) if key else []
                r['god_skill_enable'] = god_skill_enable(key) if key else False
                r['finish_end_action'] = g.finish_end_action(key) if key else False
                r['god_magics'] = g.god_cast_magics(key) if key else []
                if r['room_type'] == 28:
                    r['maze_group'] = g.maze_group(r['room_id'])
            out_floors.append({'floor_idx': f['floor_idx'], 'floor_table_id': f['floor_table_id'], 'map_id': f['map_id'],
                               'start_room_num': int(starts[0]) if starts else None, 'end_room_nums': [int(e) for e in ends], 'rooms': rooms})
        nodes = {}
        for nid, n in node.items():
            if ival(n, 'EpisodeId') != pt:
                continue
            nodes[nid] = {
                'node_id': int(nid), 'type': ival(n, 'NodeType'), 'tag': n.get('TagNumName', ''), 'floor_idx': ival(n, 'FloorId'),
                'first_room_id': ival(n, 'FirstRoomId'), 'last_room_id': ival(n, 'LastRoomId'), 'tp_dir': ival(n, 'TpDir') or None,
                'pre': ival(n, 'PreNodeId'), 'next_main': ival(n, 'NextMainNodeId'), 'behind': ival(n, 'BehindNodeId'), 'param': ival(n, 'Param'),
                'layout': n.get('LayoutPoint', '')}
        groups, completes = set(), set()
        for fl in out_floors:
            for r in fl['rooms'].values():
                if r['scene_logic_asset']:
                    gr, c = g.script_task_refs(r['scene_logic_asset'])
                    groups |= gr
                    completes |= c
        for tid in completes:
            if tid in all_tasks:
                groups.add(all_tasks[tid]['group'])
        task_groups = {}
        for gid in sorted(groups):
            ts = sorted((t for t in all_tasks.values() if t['group'] == gid), key=lambda t: (t['sort'], t['id']))
            if ts:
                task_groups[str(gid)] = ts
        # chain per node: tasks whose Group is the node's Param (battle_task_by_group, the client's own lookup, battle_task_mgr.lua); floor-level grouping by map id is probed too
        node_tasks = {}
        for nid, n in nodes.items():
            keys = {n['param']} if n['type'] == 1 else set()
            fl = next((f for f in out_floors if f['floor_idx'] == n['floor_idx']), None)
            if fl and n['type'] == 1:
                keys.add(fl['map_id'])
            for k in keys:
                ts = sorted((t for t in all_tasks.values() if t['group'] == k), key=lambda t: (t['sort'], t['id']))
                if ts:
                    node_tasks.setdefault(nid, {})[str(k)] = [dict(t, room_contace=chain_cfg.get(t['id'], {}).get('room_contace', [])) for t in ts]
        out[str(pt)] = {'point_id': pt, 'node_tasks': node_tasks, 'script_completes': sorted(completes), 'chapter_id': cid, 'label': label, 'tower_id': tower_id, 'tower_char_id': tower_chars[0].get(tower_id, 0), 'scene_skill_id': tower_chars[0].get(tower_id, 0) if tower_chars[0].get(tower_id, 0) in scene_skill_ids else 0,
                        'floors': out_floors, 'nodes': nodes, 'task_groups': task_groups}
        ctypes = sorted({c['type'] for ts in task_groups.values() for t in ts for c in t['conds']} | {c['type'] for d in node_tasks.values() for ts in d.values() for t in ts for c in t['conds']})
        print('  node chains', {nid: {k: len(v) for k, v in d.items()} for nid, d in node_tasks.items()})
        print(label, 'point', pt, 'tower', tower_id, 'floors', len(out_floors), 'nodes', len(nodes), 'task groups', len(task_groups), 'cond types', ctypes)
    ex_points = {}
    for ecid, label in EX_CHAPTERS.items():
        ept = int(chapter[str(ecid)]['Point'].strip('[]').split(',')[0])
        tower = ival(point[str(ept)], 'FightId')
        fl = g.tower_floors(tower)
        assert len(fl) == 1, (ept, 'EX tower with several floors', fl)
        rooms = g.floor_rooms(fl[0]['map_id'])
        assert len(rooms) == 1, (ept, 'EX arena with several rooms', rooms)
        rn, r = next(iter(rooms.items()))
        ex_points[str(ept)] = {'point_id': ept, 'label': label, 'chapter_id': ecid, 'tower_id': tower, 'floor_id': fl[0]['map_id'], 'room_num': int(rn), 'room_id': r['room_id'],
                               'star_rating': ival(point[str(ept)], 'StarRating'), 'condition': ival(chapter[str(ecid)], 'Condition', 0)}
        print(label, ex_points[str(ept)])
    doc = {'_comment': 'Generated by tools/gamedata/builders/storychapters.py from the client\'s own chapter / tower / scene_logic config. Do not edit by hand; re-run the generator.',
           'god_npc_default': tower_chars[1], 'choose_npcs': {str(k): v for k, v in sorted(g.load_choose_npcs().items())}, 'chapters': out, 'ex_points': ex_points}
    path = os.path.join(g.ROOT, 'gate', 'data', 'storychapters')
    os.makedirs(path, exist_ok=True)
    with open(os.path.join(path, 'chapters.json'), 'w', encoding='utf-8', newline='\n') as f:
        json.dump(doc, f, indent=1, sort_keys=True, ensure_ascii=False)


if __name__ == '__main__':
    main()
