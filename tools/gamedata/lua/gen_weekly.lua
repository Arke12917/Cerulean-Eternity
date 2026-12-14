-- Dumps the Infinite Multiverse (WEEK_ACTY) config to gate/data/weekly_multiverse.json.
-- Run by tools/gamedata/build.py over the folder clientconfig.py wrote:   lua5.4 gen_weekly.lua <dir> <out.json>
--   points[epi_id]  = {kind "fixed"|"pvp", fight_type 11|12, tower_id, floor_id, map_id, room_id, room_num, scene_logic, star_rating,
--                      star_conditions [{condition_id, task_type, arg[2]}] (chapter_star_rating -> chapter_star_rating_condition, in order),
--                      recommend_fight}      -- the tower chain is chapter_point.FightId -> tower -> tower_floor -> tower_map -> tower_room
--   fixed[]         = the prepare_war_epi rows (the Peripheral Area): hurdle index, episode, position, unlock chain, open condition, buffs, weights
--   fixed_tasks[]   = task group prepare_war_epi_task (stars collected in the area): {id, group, condition, type, value, award}
--   pvp             = the rotating Core Area: summary, segments, schedule (period -> pool groups, both scheme columns), groups, episodes,
--                     fraction_rewards (segment -> [[stars, award items]]), tasks (summary.TaskGroup)
--   buffs[group]    = the stage buff group's battle_buff ids (week_acty_buff.BuffList; Type 37 stat buffs / Type 52 spell balls): the server pushes them with
--                     gs2c_battle_buff_list at the fight start, the client's BuffMgr applies them
LanguageMgr = setmetatable({}, {__index = function() return function(_, k) return tostring(k) end end})
local D, OUT = arg[1], arg[2]
local function xls(n) return dofile(D .. "/XLS/" .. n .. ".lua") end
local function raw(n) return dofile(D .. "/raw/" .. n .. ".txt") end

local function keys(t)
  local k = {}
  for key in pairs(t) do k[#k + 1] = key end
  table.sort(k, function(a, b)
    if type(a) == type(b) then return a < b end
    return tostring(a) < tostring(b)
  end)
  return k
end

local function enc(v)
  local t = type(v)
  if t == "nil" then return "null" end
  if t == "boolean" or t == "number" then
    if t == "number" and math.type(v) == "integer" then return tostring(v) end
    return tostring(v)
  end
  if t == "string" then
    return '"' .. v:gsub('[%c"\\]', function(c) return string.format("\\u%04x", c:byte()) end) .. '"'
  end
  if t == "table" then
    if #v > 0 or next(v) == nil then
      local o = {}
      for i = 1, #v do o[i] = enc(v[i]) end
      return "[" .. table.concat(o, ",") .. "]"
    end
    local o = {}
    for _, k in ipairs(keys(v)) do o[#o + 1] = enc(tostring(k)) .. ":" .. enc(v[k]) end
    return "{" .. table.concat(o, ",\n") .. "}"
  end
  error("cannot encode " .. t)
end

local cp = xls("chapter/chapter_point")
local rating, rcond = xls("chapter/chapter_star_rating"), xls("chapter/chapter_star_rating_condition")
local cond = xls("condition/condition")
local task, task_by_group = xls("condition/task"), xls("condition/task_by_group")
local award, agroup = xls("award/award"), xls("award/award_group")
local tower, floor, map, room = raw("tower"), raw("tower_floor"), raw("tower_map"), raw("tower_room")
local battle_buff = xls("battle/battle_buff")

local function award_items(group_id)
  local out = {}
  for _, aid in ipairs(agroup[group_id] or {}) do
    if aid ~= 0 and award[aid] then out[#out + 1] = {award[aid].ItemId, award[aid].Num} end
  end
  return out
end

local function cond_row(id)
  local c = cond[id]
  if not c then return nil end
  local p = {}
  for i = 1, 3 do p[i] = c.Param[i] or 0 end
  return {id = id, type = c.Type, params = p, value = c.Value}
end

local function point(epi_id, kind)
  local c = cp[epi_id]
  if not c then return nil, "no chapter_point" end
  local t = tower[c.FightId]
  if not t then return nil, "no tower " .. tostring(c.FightId) end
  local fl = floor[t.FloorGroup[1][1]]
  local mp = fl and map[fl.MapGroup[1][1]]
  local rm = mp and room[mp.RoomGroup[1][1]]
  if not rm then return nil, "no room" end
  local ok, conn = pcall(dofile, D .. "/raw/tower_map_connect/" .. mp.MapID .. ".txt")
  if not ok then return nil, "no tower_map_connect " .. mp.MapID end
  local room_num
  for _, k in ipairs(keys(conn.RoomDic)) do room_num = k break end
  local conds = {}
  local rt = rating[c.StarRating]
  for i, cid in ipairs(rt and rt.Condition or {}) do
    if cid ~= 0 then
      local r = assert(rcond[cid], "no star condition " .. cid)
      conds[#conds + 1] = {condition_id = cid, task_type = r.ConditionType, arg = {r.Arg[1] or 0, r.Arg[2] or 0}}
    end
  end
  -- the stage timer: the scene logic's "show countdown, fail at 0" action (Type 66) carries the seconds
  local time_limit
  local folder, name = rm.SceneLogicID:match("^(%w+)%.(.+)$")
  local fh = folder and io.open(D .. "/raw/scene_logic/" .. folder:lower() .. "/" .. name .. ".txt", "r")
  if fh then
    local text = fh:read("a")
    fh:close()
    time_limit = tonumber(text:match("Seconds%s*=%s*(%d+)[^{}]-Type%s*=%s*66"))
  end
  return {
    time_limit = time_limit,
    kind = kind, fight_type = c.FightType, tower_id = c.FightId, floor_id = fl.FloorID, map_id = mp.MapID, room_id = rm.RoomID,
    room_num = room_num, scene_logic = rm.SceneLogicID, star_rating = c.StarRating, star_conditions = conds,
    recommend_fight = c.RecomFightVal, tower_type = t.Type,
  }
end

local points, missing, missing_seen = {}, {}, {}
local function add_point(epi_id, kind)
  local p, why = point(epi_id, kind)
  if p then points[tostring(epi_id)] = p
  elseif not missing_seen[epi_id] then missing_seen[epi_id] = true; missing[#missing + 1] = {epi_id, why} end
end

-- the buff groups (shared by both parts)
local bufftab = xls("activity/week_acty_buff")
local buffs, buff_missing = {}, {}
for _, gid in ipairs(keys(bufftab)) do
  local list = bufftab[gid].BuffList
  if type(list) ~= "table" then list = {list} end
  local ids = {}
  for _, mid in ipairs(list) do
    if battle_buff[mid] then ids[#ids + 1] = mid else buff_missing[#buff_missing + 1] = {gid, mid} end
  end
  buffs[tostring(gid)] = ids
end

-- Peripheral Area (fixed)
local prep = xls("activity/prepare_war_epi")
local fixed = {}
for _, id in ipairs(keys(prep)) do
  local r = prep[id]
  local o = r.OpenCondition ~= 0 and cond_row(r.OpenCondition) or nil
  fixed[#fixed + 1] = {
    id = r.Id, epi_id = r.EpiID, pos = r.Pos, name = r.EpiName,
    unlock_epi_id = r.UnLockEpiId or 0, unlock_epi_star = r.UnLockEpiStar or 0, unlock_epi_star_num = r.UnLockEpiStarNum or 0,
    unlock_fraction = r.UnLockEpiFraction or 0, open_condition = o, buff_group = r.BuffGroupId, rune_group = r.RuneGroupId,
    star_condition = r.StarCondition, star_reward = r.StarReward,
    weights = {base = r.BaseScore, live = r.LiveScore, second = r.SecondScore, fixed_second = r.FixedSecondScore, damage = r.DamageScore, wave = r.WaveScore},
  }
  add_point(r.EpiID, "fixed")
end

local function task_rows(group)
  local ids = {}
  for id, t in pairs(task) do if t.Group == group then ids[#ids + 1] = id end end
  table.sort(ids)
  local out = {}
  for _, id in ipairs(ids) do
    local t = task[id]
    local c = cond_row(t.Condition[1])
    out[#out + 1] = {id = id, group = group, condition = c, award = award_items(t.Award)}
  end
  return out
end
local fixed_task_group = xls("activity/prepare_war_epi_task")[1].TaskGroup
local fixed_tasks = task_rows(fixed_task_group)

-- Core Area (rotating)
local summary = xls("activity/week_acty_pvp_summary")[1]
local segs, segtab = {}, xls("activity/week_acty_segment")
for _, id in ipairs(keys(segtab)) do
  local s = segtab[id]
  segs[#segs + 1] = {id = s.Id, stage_num = s.StageNum, segment_type = s.SegmentType, epi_cfg_id = s.EpiCfgID, condition = s.Condition, recommend_fight = s.RecommendFight}
end
local segsrv = xls("activity/week_acty_segment_server")
local sched_tab = xls("activity/week_acty_pvp_episode_group")[1]
local schedule = {abroad = {}, cn = {}}
for _, p in ipairs(keys(sched_tab)) do
  schedule.abroad[tostring(p)] = sched_tab[p].AbroadStageEpiGroup or {}
  schedule.cn[tostring(p)] = sched_tab[p].StageEpiGroup or {}
end
local pool = xls("activity/week_acty_episode")
local groups = {}
for _, gid in ipairs(keys(pool)) do
  local g = pool[gid]
  groups[tostring(gid)] = {
    stage_name = g.StageName, stage_desc = g.StageDesc, stage_reset = g.StageReset, buff_group = g.BuffGroupId, episodes = g.EpisodeList,
    weights = {base = 0, live = g.LiveScore, second = g.SecondScore, fixed_second = g.FixedSecondScore, damage = g.DamageScore, wave = g.WaveScore},
  }
  for _, e in ipairs(g.EpisodeList) do add_point(e, "pvp") end
end
local epcfg, episodes = xls("activity/week_pvp_episode_config"), {}
for _, id in ipairs(keys(epcfg)) do episodes[tostring(id)] = {rune_group = epcfg[id].RuneGroupId, name = epcfg[id].EpiName} end

local frac, fraction_rewards = xls("activity/segment_fraction_reward"), {}
for _, seg in ipairs(keys(frac)) do
  local l = {}
  for _, k in ipairs(keys(frac[seg])) do l[#l + 1] = {frac[seg][k].Fraction, award_items(frac[seg][k].RewardGroupId)} end
  table.sort(l, function(a, b) return a[1] < b[1] end)
  fraction_rewards[tostring(seg)] = l
end

local tscheme = xls("time/time_scheme")
-- the distinct cycles: rotation-table rows whose two pool groups hold identical content (buff group, environment text and, per episode, tower / recommended power /
-- star rating / enemy list) are one cycle. cycles[i] = {rows = the table rows that repeat it, groups = its two pool groups}; row_cycle[row] = i.
local function group_sig(g)
  local o = {}
  for _, e in ipairs(pool[g].EpisodeList) do
    local c = cp[e]
    o[#o + 1] = c and table.concat({c.FightId, c.RecomFightVal, c.StarRating, table.concat(c.EnemyPreviewList, ".")}, "/") or ("missing" .. e)
  end
  return pool[g].BuffGroupId .. "|" .. pool[g].StageDesc .. "|" .. pool[g].StageName .. "|" .. table.concat(o, ";")
end
local cycles, row_cycle, cycle_seen = {}, {}, {}
for _, r in ipairs(keys(sched_tab)) do
  local row = sched_tab[r].AbroadStageEpiGroup
  local key = group_sig(row[1]) .. "##" .. group_sig(row[2])
  if not cycle_seen[key] then
    cycles[#cycles + 1] = {rows = {r}, groups = row}
    cycle_seen[key] = #cycles
  else
    table.insert(cycles[cycle_seen[key]].rows, r)
  end
  row_cycle[tostring(r)] = cycle_seen[key]
end

local pvp = {
  summary = {
    open_time_abroad = tscheme[summary.OpenTime] and tscheme[summary.OpenTime].Abroad, open_time_cn = tscheme[summary.OpenTime] and tscheme[summary.OpenTime].CN,
    id = summary.Id, buddy_add_ratio = summary.BuddyAddRatio, change_segment_cnt = summary.ChangeSegmentCnt, condition = cond_row(summary.Condition),
    open_time_scheme = summary.OpenTime, refresh_period_days = summary.RefreshPeriod, shop_id = summary.ShopId, task_group = summary.TaskGroup,
    mail_id = summary.MailId, segment_mail_id = summary.SegmentMailID,
  },
  segments = segs, segment_server = {show_max_segment = segsrv.show_max_segement, start_segment = segsrv.start_segment},
  schedule = schedule, cycles = cycles, row_cycle = row_cycle, groups = groups, episodes = episodes, fraction_rewards = fraction_rewards, tasks = task_rows(summary.TaskGroup),
}

local f = assert(io.open(OUT, "w"))
f:write(enc({points = points, fixed = fixed, fixed_task_group = fixed_task_group, fixed_tasks = fixed_tasks, pvp = pvp, buffs = buffs}) .. "\n")
f:close()
local n = 0
for _ in pairs(points) do n = n + 1 end
print("points", n, "missing", #missing, "buff ids without a battle_buff row", #buff_missing)
for _, m in ipairs(missing) do io.write(" ", m[1], ":", m[2]) end
print()
