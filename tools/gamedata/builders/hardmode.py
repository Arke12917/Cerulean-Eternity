# Generate gate/data/hardmode/stages.json: the Hard-mode chapters (chapter.chapter ChapterMode 3, linked from each normal chapter's HardChapter), their points, and every point's real floors / rooms /
# connections / scripted gates / battle tasks, from the client's OWN static config. The stage records are built by tools/sidestory.py's build_stage (a hard point's FightId is a multi-room
# tower, the same shape as a side-story stage), so the same fight machine can run them.
#
# Run it with tools/gamedata/build.py
# A stage that fails build_stage's asserts (an unexpected start/end room count, a task condition type the machine doesn't know) is listed in the report and left out of the file; nothing is guessed.
#
# Per point: tower (chapter_point.FightId), RecomFightVal, FrontPointId, FightNum, and its star goals / rewards (chapter_point.StarRating -> chapter_star_rating: Condition[i] -> chapter_star_rating_condition,
# RewardGroupId[i] -> award.award_group). Per chapter: Condition / ShowCondition resolved to the chapter_node ids they check (condition Type 1083, Param[1]).
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sidestory as g

CHAPTER_MODE_HARD = 3
COND_CHAPTER_NODE_FINISH = 1083


# One lua pass over the chapter / star / award / condition tables. Returns the raw rows as python structures.
def load_config():
    body = '''LanguageMgr = setmetatable({}, {__index = function() return function(_, n) return "T:" .. tostring(n) end end})
local ch, cp, sr, src, cond = dofile("@DIR/f0.lua"), dofile("@DIR/f1.lua"), dofile("@DIR/f2.lua"), dofile("@DIR/f3.lua"), dofile("@DIR/f4.lua")
local award, ag = dofile("@DIR/f5.lua"), dofile("@DIR/f6.lua")
local function list(t) local o = {} for _, v in ipairs(t or {}) do o[#o+1] = tostring(v) end return table.concat(o, ",") end
local function items(gid) local o = {} for _, a in ipairs(ag[gid] or {}) do local r = a ~= 0 and award[a] if r then o[#o+1] = r.ItemId .. ":" .. r.Num end end return table.concat(o, ",") end
local normal_of = {} for id, c in pairs(ch) do if c.HardChapter and c.HardChapter > 0 then normal_of[c.HardChapter] = id end end
for id, c in pairs(ch) do if c.ChapterMode == %d then
  print("C|" .. id .. "|" .. tostring(normal_of[id] or 0) .. "|" .. c.Order .. "|" .. list(c.Condition) .. "|" .. tostring(c.ShowCondition or 0) .. "|" .. list(c.Point))
end end
for id, p in pairs(cp) do
  local hard = false for cid, c in pairs(ch) do if c.ChapterMode == %d then for _, pid in ipairs(c.Point) do if pid == id then hard = true end end end end
  if hard then
    local s = sr[p.StarRating] or {}
    local cs = {} for _, cid in ipairs(s.Condition or {}) do local c = src[cid] cs[#cs+1] = cid .. ":" .. c.ConditionType .. ":" .. c.Arg[1] end
    local rs = {} for _, gid in ipairs(s.RewardGroupId or {}) do rs[#rs+1] = gid .. "=" .. items(gid) end
    print("P|" .. id .. "|" .. p.FightId .. "|" .. p.FightType .. "|" .. p.RecomFightVal .. "|" .. p.FrontPointId .. "|" .. p.FightNum .. "|" .. p.SerialNum .. "|" .. p.StarRating .. "|" .. table.concat(cs, ",") .. "|" .. table.concat(rs, ";"))
  end
end
for id, c in pairs(cond) do if c.Type == %d then print("N|" .. id .. "|" .. c.Param[1]) end end''' % (CHAPTER_MODE_HARD, CHAPTER_MODE_HARD, COND_CHAPTER_NODE_FINISH)
    files = [g.cfg_chunk(n) for n in ('XLS/chapter/chapter.lua', 'XLS/chapter/chapter_point.lua', 'XLS/chapter/chapter_star_rating.lua', 'XLS/chapter/chapter_star_rating_condition.lua',
                                      'XLS/condition/condition.lua', 'XLS/award/award.lua', 'XLS/award/award_group.lua')]
    return g.lua(body, *files)


def parse(rows):
    chapters, points, nodes = {}, {}, {}
    for l in rows:
        k, *p = l.split('|')
        if k == 'C':
            cid, normal, order, cond, show, pts = p
            chapters[int(cid)] = {'chapter_id': int(cid), 'normal_chapter_id': int(normal), 'order': int(order),
                                  'condition_ids': [int(x) for x in cond.split(',') if x and x != '0'], 'show_condition_id': int(show),
                                  'point_ids': [int(x) for x in pts.split(',') if x and x != '0']}
        elif k == 'P':
            pid, fight_id, fight_type, recom, front, fight_num, serial, star_rating, conds, rewards = p
            stars = []
            for c in [x for x in conds.split(',') if x]:
                cid, ctype, arg = (int(v) for v in c.split(':'))
                stars.append({'condition_id': cid, 'task_type': ctype, 'arg': [arg, 0]})
            rw = []
            for r in [x for x in rewards.split(';') if x]:
                gid, its = r.split('=')
                rw.append({'group_id': int(gid), 'items': [[int(a) for a in i.split(':')] for i in its.split(',') if i]})
            points[int(pid)] = {'epi_id': int(pid), 'tower_id': int(fight_id), 'fight_type': int(fight_type), 'recommend_fight': int(recom), 'front_point_id': int(front),
                                'fight_num': int(fight_num), 'serial': serial, 'star_rating': int(star_rating), 'stars': stars, 'star_rewards': rw}
        else:
            nodes[int(p[0])] = int(p[1])
    return chapters, points, nodes


def main():
    report = '--report' in sys.argv
    chapters, points, node_conds = parse(load_config())
    g.TOWER_CHARS = g.load_tower_chars()
    all_tasks = g.load_battle_tasks()
    stages, failed = {}, {}
    for pid in sorted(points):
        try:
            stages[str(pid)] = g.build_stage(points[pid], all_tasks)
        except AssertionError as e:
            failed[pid] = 'assert: %s' % (e,)
        except Exception as e:                      # a missing asset / unexpected shape: report it, never guess
            failed[pid] = '%s: %s' % (type(e).__name__, e)
    for c in chapters.values():
        # a chapter_node id each Condition / ShowCondition checks (client: cond_chapter_node_finish, Param[1])
        c['unlock_nodes'] = [node_conds[i] for i in c['condition_ids'] if i in node_conds]
        c['show_nodes'] = [node_conds[c['show_condition_id']]] if c['show_condition_id'] in node_conds else []
        c['unresolved_conditions'] = [i for i in c['condition_ids'] + [c['show_condition_id']] if i and i not in node_conds]
    doc = {'_comment': 'Generated by tools/gamedata/builders/hardmode.py from the client\'s own chapter / chapter_point / star-rating / tower / scene_logic config. Do not edit by hand; re-run the generator. '
                       'stages = sidestory.build_stage records (floors / rooms / gates / battle tasks); points = star goals + rewards; chapters = hard chapters and their unlock nodes.',
           'god_npc_default': g.TOWER_CHARS[1], 'choose_npcs': {str(k): v for k, v in sorted(g.load_choose_npcs().items())},
           'chapters': {str(k): v for k, v in sorted(chapters.items())}, 'points': {str(k): v for k, v in sorted(points.items())}, 'stages': stages}
    print('chapters %d  points %d  stages built %d  failed %d' % (len(chapters), len(points), len(stages), len(failed)))
    for pid, why in sorted(failed.items()):
        print('  FAILED', pid, 'tower', points[pid]['tower_id'], why[:300])
    if report:
        for pid, st in sorted((int(k), v) for k, v in stages.items()):
            rooms = [(fl['floor_idx'], rn, r['room_type'], r['scene_logic'], r['fight_end_gated_dirs'], bool(r.get('maze_group'))) for fl in st['floors'] for rn, r in sorted(fl['rooms'].items(), key=lambda t: int(t[0]))]
            print(pid, 'tower', st['tower_id'], 'floors', len(st['floors']), 'rooms', len(rooms), 'tasks', {k: len(v) for k, v in st['task_groups'].items()}, 'types', sorted({r[2] for r in rooms}),
                  'gated', [(r[1], r[4]) for r in rooms if r[4]], 'maze', [r[1] for r in rooms if r[5]])
        return
    path = os.path.join(g.ROOT, 'gate', 'data', 'hardmode')
    os.makedirs(path, exist_ok=True)
    with open(os.path.join(path, 'stages.json'), 'w', encoding='utf-8', newline='\n') as f:
        json.dump(doc, f, indent=1, sort_keys=True, ensure_ascii=False)
    print('wrote', os.path.join(path, 'stages.json'))


if __name__ == '__main__':
    main()
