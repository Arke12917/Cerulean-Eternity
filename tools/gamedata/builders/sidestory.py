# Generate gate/data/sidestory/stages.json: the real floors / rooms / connections of the side-story ("Experience task") stages, from the client's OWN static config (no device dump, nothing hand-typed).
#
# Run it with tools/gamedata/build.py
#
# Sources, all in the luarawconfig bundle of the served Global overlay (`5d591fc0...ab`, TextAssets with Lua table text):
#   xls/tower/tower.txt                         tower -> FloorGroup {{tower_floor id, from, floor number}, ...}   (tower 303 has THREE floors, every other stage one)
#   xls/tower/tower_floor.txt                   tower_floor id -> MapGroup {{map_id, weight}}                      (floor id == map id for all of these)
#   xls/tower/tower_map_connect/<map_id>.txt    RoomDic: RoomNum -> {LogicNum (= room id), StartDir, EndDir, RoomType, RoomConnectDic {SrcDir -> {TargetRoomNum, TargetDir, IsLocked}}}
#   xls/tower/tower_room.txt                    room id -> SceneLogicID
#   xls/scene_logic/<dir>/<room id>.txt         the room's own scripted Events: a LOGIC_EVENT.FIGHT_END (7) event whose actions hold an OPEN_APPOINT_TP_DIR (51) withholds that exit until the script opens it
#                                               (the same rule fight/fighted.py derives for the chapter rooms, `_FIGHT_END_GATED_TP_DIRS`).
#   battle task groups: the TaskGroupId of every ADD_BATTLE_TASK_GROUP (21) action and the group owning every COMPLETE_TASK (5) id in the stage's room scripts -> battle.battle_task rows (Sort, Type,
#                                               Condition ids) + battle.battle_condition (Value). Every condition these stages use is type 100008 (cond_battle_api_cnt: a counter the script itself advances with ADD_BATTLE_TASK_CONDITION).
# The stage list itself (epi id -> tower) comes from gate/data/experience_tasks.json (tools/gen_experience.lua). That file's own `room_num` / `room_id` is NOT used: for several stages it names the
# floor's END room (e.g. 30101: room_num 3 = EndDir room, the real start is RoomNum 18 / room 3010101), which made the client treat the first scene as the last room of the stage.
import json
import os
import subprocess
import sys
import tempfile

import configtree

ROOT = configtree.ROOT
TMP = configtree.TMP
LOGIC_EVENT_FIGHT_END, LOGIC_ACTION_OPEN_APPOINT_TP_DIR = 7, 51
text = configtree.text
cfg_chunk = configtree.cfg_chunk
lua = configtree.lua


def tower_floors(tower_id):
    rows = lua('local tw = dofile("@DIR/f0.lua") local r = tw[%d] for _, f in ipairs(r.FloorGroup) do print(f[1], f[3]) end' % tower_id, text('assets/lua/xls/tower/tower.txt'))
    out = []
    for l in rows:
        floor_tbl, floor_num = (int(x) for x in l.split())
        mg = lua('local tf = dofile("@DIR/f0.lua") local r = tf[%d] print(r.MapGroup[1][1])' % floor_tbl, text('assets/lua/xls/tower/tower_floor.txt'))
        out.append({'floor_idx': floor_num, 'floor_table_id': floor_tbl, 'map_id': int(mg[0])})
    return sorted(out, key=lambda f: f['floor_idx'])


def floor_rooms(map_id):
    body = '''local t = dofile("@DIR/f0.lua")
local ks = {} for k in pairs(t.RoomDic) do ks[#ks+1] = k end table.sort(ks)
for _, k in ipairs(ks) do local r = t.RoomDic[k]
  local cs = {} for d, c in pairs(r.RoomConnectDic) do cs[#cs+1] = d .. ":" .. c.TargetRoomNum .. ":" .. c.TargetDir .. ":" .. (c.IsLocked and 1 or 0) end table.sort(cs)
  print(k .. "|" .. r.LogicNum .. "|" .. r.StartDir .. "|" .. r.EndDir .. "|" .. r.RoomType .. "|" .. table.concat(cs, ","))
end'''
    rooms = {}
    for l in lua(body, text('assets/lua/xls/tower/tower_map_connect/%d.txt' % map_id)):
        rn, logic, sd, ed, rt, cs = l.split('|')
        conns = {}
        for c in [x for x in cs.split(',') if x]:
            src, tgt_rn, tgt_dir, locked = (int(v) for v in c.split(':'))
            conns[str(src)] = {'target_room_num': tgt_rn, 'target_dir': tgt_dir, 'locked': bool(locked)}
        rooms[str(int(rn))] = {'room_id': int(logic), 'start_dir': int(sd), 'end_dir': int(ed), 'room_type': int(rt), 'connections': conns}
    return rooms


def room_scene_logic(room_id):
    rows = lua('local tr = dofile("@DIR/f0.lua") local r = tr[%d] print(r.SceneLogicID)' % room_id, text('assets/lua/xls/tower/tower_room.txt'))
    return rows[0]


MAZE_GROUP = 'assets/lua/xls/tower/maze_room_group.txt'


# The maze a RoomType-28 room opens: its scene (tower_room MapInfo), and the group it belongs to (tower_room Arg[1] -> maze_room_group.lua, the server-side maze table the chapter-2 code
# also cites): pick rooms (MazeType 1, in Id order) with the dir whose TpDirType is 2 (the correct one), the punishment room (MazeType 2) and its exit dir, final rooms (MazeType 3).
def maze_group(room_id):
    rows = lua('''local tr = dofile("@DIR/f0.lua") local mg = dofile("@DIR/f1.lua") local r = tr[%d]
print("MAP|" .. tostring(r.MapInfo) .. "|" .. tostring(r.Arg and r.Arg[1] or 0))
local g = mg[r.Arg and r.Arg[1] or 0] or {}
for rid, v in pairs(g) do print("R|" .. v.Id .. "|" .. v.MazeType .. "|" .. v.RoomID .. "|" .. table.concat(v.TpDirType, ",")) end''' % room_id,
               text('assets/lua/xls/tower/tower_room.txt'), text(MAZE_GROUP))
    info = {'map_info': None, 'group': 0, 'steps': [], 'punish': None, 'final': []}
    pick = []
    for l in rows:
        p = l.split('|')
        if p[0] == 'MAP':
            info['map_info'], info['group'] = p[1], int(p[2])
        else:
            rid_id, mtype, rid, dirs = int(p[1]), int(p[2]), int(p[3]), [int(x) for x in p[4].split(',')]
            mark = (dirs.index(2) + 1) if 2 in dirs else None
            if mtype == 1:
                pick.append((rid_id, {'room_id': rid, 'correct_dir': mark}))
            elif mtype == 2:
                info['punish'] = {'room_id': rid, 'exit_dir': mark}
            else:
                info['final'].append({'room_id': rid, 'exit_dir': mark})
    info['steps'] = [v for _, v in sorted(pick, key=lambda t: t[0])]
    return info


# xls/scene_logic/<dir>/<room id>.txt: <dir> is the part of the SceneLogicID before the '.'.
def scene_logic_asset(scene_logic_id, room_id):
    d = scene_logic_id.split('.')[0]
    tail = scene_logic_id.split('.', 1)[1] if '.' in scene_logic_id else str(room_id)    # the file is named by the SceneLogicID's own number, which is NOT always the room id (ch4: room 1411 -> 'Sc05.104101')
    for dd in (d, d.lower()):          # the bundle's directories are lower-case ('extrastory', 'chapter6'), the SceneLogicID keeps the config's case ('ExtraStory.3210101')
        for name in (tail, str(room_id)):
            k = 'assets/lua/xls/scene_logic/%s/%s.txt' % (dd, name)
            if configtree.has(k):
                return k
    return None


def fight_end_gated_dirs(asset_key):
    body = '''local t = dofile("@DIR/f0.lua")
local dirs = {}
local function walk(x, f) if type(x) == "table" then f(x) for _, v in pairs(x) do walk(v, f) end end end
for _, ev in ipairs(t.Events or {}) do
  if ev.Type == %d then walk(ev, function(n) if n.Type == %d and n.Direction ~= nil then dirs[n.Direction] = true end end) end
end
local o = {} for d in pairs(dirs) do o[#o+1] = d end table.sort(o) print(table.concat(o, ","))''' % (LOGIC_EVENT_FIGHT_END, LOGIC_ACTION_OPEN_APPOINT_TP_DIR)
    rows = lua(body, text(asset_key))
    return [int(x) for x in rows[0].split(',') if x] if rows else []


# True when a room script ends the room itself AFTER opening an exit by script, so marking the room passed at the open would make the client drop the FINISH_END: an area event (Type 3) running FINISH_END (ER-12 / 7-5), or one event running both OPEN_APPOINT_TP_DIR (51) and FINISH_END (7-18's "clear" event).
def finish_end_action(asset_key):
    body = '''local t = dofile("@DIR/f0.lua")
local function walk(x, f) if type(x) == "table" then f(x) for _, v in pairs(x) do walk(v, f) end end end
local hit = false
for _, ev in ipairs(t.Events or {}) do
  local f20, f51 = false, false
  walk(ev, function(n) if n.Type == 20 then f20 = true elseif n.Type == 51 then f51 = true end end)
  if f20 and (ev.Type == 3 or f51) then hit = true end
end
print(hit and "1" or "0")'''
    rows = lua(body, text(asset_key))
    return bool(rows) and rows[0].strip() == '1'


# Magic ids a room script casts on the God NPC (CAST_MAGIC 16 with Target = "God"): they live on God until something removes them (the client keeps no per-node tower in a continuous run).
def god_cast_magics(asset_key):
    body = '''local t = dofile("@DIR/f0.lua")
local function walk(x, f) if type(x) == "table" then f(x) for _, v in pairs(x) do walk(v, f) end end end
local seen = {}
walk(t.Events or {}, function(n) if n.Type == 16 and n.Target == "God" and n.MagicId and not seen[n.MagicId] then seen[n.MagicId] = true print(n.MagicId) end end)'''
    return sorted(int(l) for l in lua(body, text(asset_key)) if l.strip())


# (group ids added, task ids completed) by a room script's actions.
def script_task_refs(asset_key):
    body = '''local t = dofile("@DIR/f0.lua")
local function walk(x, f) if type(x) == "table" then f(x) for _, v in pairs(x) do walk(v, f) end end end
walk(t.Events or {}, function(n)
  if n.Type == 21 and n.TaskGroupId then print("G " .. n.TaskGroupId) end
  if n.Type == 5 and n.TaskId then print("C " .. n.TaskId) end
end)'''
    groups, completes = set(), set()
    for l in lua(body, text(asset_key)):
        kind, val = l.split()
        (groups if kind == 'G' else completes).add(int(val))
    return groups, completes


# {task_id: {group, sort, type, conds [(cond id, value)]}} and {cond id: (type, value)} from the client's battle config.
def load_battle_tasks():
    rows = lua('''LanguageMgr = setmetatable({}, {__index = function() return function(_, n) return "T:" .. tostring(n) end end})
local bt = dofile("@DIR/f0.lua") local bc = dofile("@DIR/f1.lua")
for id, t in pairs(bt) do
  local cs = {} for _, cid in ipairs(t.Condition or {}) do if cid ~= 0 then local c = bc[cid] cs[#cs+1] = cid .. ":" .. c.Type .. ":" .. tostring(c.Value) end end
  print(id .. "|" .. t.Group .. "|" .. tostring(t.Sort) .. "|" .. tostring(t.Type) .. "|" .. tostring(t.PreTaskId or 0) .. "|" .. table.concat(cs, ","))
end''', cfg_chunk('XLS/battle/battle_task.lua'), cfg_chunk('XLS/battle/battle_condition.lua'))
    tasks = {}
    for l in rows:
        tid, grp, sort, ty, pre, cs = l.split('|')
        conds = []
        for c in [x for x in cs.split(',') if x]:
            cid, ctype, val = c.split(':')
            conds.append({'id': int(cid), 'type': int(ctype), 'value': int(val)})
        tasks[int(tid)] = {'id': int(tid), 'group': int(grp), 'sort': int(sort), 'type': int(ty), 'pre': int(pre), 'conds': conds}
    return tasks


# {npc id: ServerEventPath} of every CHOOSE_NPC (npc.functional_npc Type 13): after the player picks an option the server answers with the scene call on_npc_choose(option_index, path), which runs
# the client's scene_event_logic.<path> (scene_logic_runner.lua on_npc_choose).
def load_choose_npcs():
    rows = lua('''LanguageMgr = setmetatable({}, {__index = function() return function(_, n) return "T:" .. tostring(n) end end})
local f = dofile("@DIR/f0.lua")
for id, n in pairs(f) do if n.Type == 13 and n.ServerEventPath and n.ServerEventPath ~= "" then print(id .. "|" .. n.ServerEventPath) end end''', cfg_chunk('XLS/npc/functional_npc.lua'))
    return {int(l.split('|')[0]): l.split('|')[1] for l in rows}


# ({tower id: TowerCharId}, the most common non-zero TowerCharId over all tower rows). The client builds the "God" npc (the Combo meter's owner) from the tower row's TowerCharId; a row with 0 gets
# no God npc unless the server's sync_scene_comm_info names one (scenemanager.lua create_god).
def load_tower_chars():
    rows = lua('''local t = dofile("@DIR/f0.lua") local cnt = {}
for id, v in pairs(t) do local c = v.TowerCharId or 0 print("T|" .. id .. "|" .. c) if c ~= 0 then cnt[c] = (cnt[c] or 0) + 1 end end
local best, bn = 0, 0 for c, n in pairs(cnt) do if n > bn then best, bn = c, n end end print("MODE|" .. best)''', text('assets/lua/xls/tower/tower.txt'))
    chars = {int(l.split('|')[1]): int(l.split('|')[2]) for l in rows if l.startswith('T|')}
    return chars, int(next(l for l in rows if l.startswith('MODE|')).split('|')[1])


# The stage record (floors / rooms / connections / scripted gates / battle task groups) of one point {epi_id, tower_id, fight_type, recommend_fight}. TOWER_CHARS must be loaded.
def build_stage(p, all_tasks):
    floors = tower_floors(p['tower_id'])
    out_floors = []
    for f in floors:
        rooms = floor_rooms(f['map_id'])
        starts = [rn for rn, r in rooms.items() if r['start_dir'] > 0]
        ends = [rn for rn, r in rooms.items() if r['end_dir'] > 0]
        assert len(starts) == 1, (p['epi_id'], f['map_id'], 'start rooms', starts)
        assert len(ends) >= 1, (p['epi_id'], f['map_id'], 'end rooms', ends)
        for rn, r in rooms.items():
            r['scene_logic'] = room_scene_logic(r['room_id'])
            key = scene_logic_asset(r['scene_logic'], r['room_id'])
            r['scene_logic_asset'] = key
            r['fight_end_gated_dirs'] = fight_end_gated_dirs(key) if key else []
            if r['room_type'] == 28:
                r['maze_group'] = maze_group(r['room_id'])
        out_floors.append({'floor_idx': f['floor_idx'], 'floor_table_id': f['floor_table_id'], 'map_id': f['map_id'],
                           'start_room_num': int(starts[0]), 'end_room_nums': [int(e) for e in ends], 'rooms': rooms})
    groups, completes = set(), set()
    for fl in out_floors:
        for r in fl['rooms'].values():
            if r['scene_logic_asset']:
                g, c = script_task_refs(r['scene_logic_asset'])
                groups |= g
                completes |= c
    for tid in completes:
        assert tid in all_tasks, (p['epi_id'], 'complete_task of an unknown task', tid)
        groups.add(all_tasks[tid]['group'])
    task_groups = {}
    for gid in sorted(groups):
        ts = sorted((t for t in all_tasks.values() if t['group'] == gid), key=lambda t: (t['sort'], t['id']))
        assert ts, (p['epi_id'], 'task group without tasks', gid)
        assert all(c['type'] == 100008 for t in ts for c in t['conds']), (p['epi_id'], gid, 'a condition type other than 100008 (script-driven counter)')
        task_groups[str(gid)] = ts
    return {'epi_id': p['epi_id'], 'tower_id': p['tower_id'], 'tower_char_id': TOWER_CHARS[0][p['tower_id']], 'fight_type': p['fight_type'], 'recommend_fight': p['recommend_fight'], 'floors': out_floors,
                                'task_groups': task_groups}


def main():
    global TOWER_CHARS
    TOWER_CHARS = load_tower_chars()
    pts = json.load(open(os.path.join(ROOT, 'gate', 'data', 'experience_tasks.json'), encoding='utf-8'))['points']
    all_tasks = load_battle_tasks()
    stages = {}
    for p in pts:
        stages[str(p['epi_id'])] = build_stage(p, all_tasks)
    doc = {'_comment': 'Generated by tools/gamedata/builders/sidestory.py from the client\'s own tower / tower_floor / tower_map_connect / tower_room / scene_logic config. Do not edit by hand; re-run the generator. '
                       'start_room_num = the room whose StartDir > 0; end_room_nums = rooms with EndDir > 0 (clearing the last floor\'s end room completes the stage, tower.lua check_pass_all_room); '
                       'fight_end_gated_dirs = exits the room\'s own script opens through a FIGHT_END event (OPEN_APPOINT_TP_DIR), so they are not created when the room is cleared.',
           'god_npc_default': TOWER_CHARS[1],
           'choose_npcs': {str(k): v for k, v in sorted(load_choose_npcs().items())},
           'stages': stages}
    path = os.path.join(ROOT, 'gate', 'data', 'sidestory')
    os.makedirs(path, exist_ok=True)
    with open(os.path.join(path, 'stages.json'), 'w', encoding='utf-8', newline='\n') as f:
        json.dump(doc, f, indent=1, sort_keys=True, ensure_ascii=False)
    nrooms = sum(len(fl['rooms']) for s in stages.values() for fl in s['floors'])
    nfloors = sum(len(s['floors']) for s in stages.values())
    print("stages", len(stages), '| floors', nfloors, '| rooms', nrooms)
    for s in stages.values():
        print(' ', s['epi_id'], 'tower', s['tower_id'], 'floors', [(fl['map_id'], 'start rn %d' % fl['start_room_num'], 'end', fl['end_room_nums'], '%d rooms' % len(fl['rooms'])) for fl in s['floors']])


if __name__ == '__main__':
    main()
