-- Dumps the Petteia's Deduction (Minesweeper, routine_activity 39) config to gate/data/minesweeper.json.
-- Run by tools/gamedata/build.py over the folder clientconfig.py wrote:   lua5.4 gen_minesweeper.lua <dir> <out.json>
--   activity     = XLS/minesweeper/minesweeper row 39 (BaseFloor, ChapterGroupId[], Begin / EndTime schemes -> Abroad unix s)
--   chapters[]   = minesweeper_chapter (tier rows: level bracket, group, bless pool, knowledge level id, score award id, rank)
--   floors       = {group id: {floor idx: {type, monster_limit, fixed [[row, col, grid]], random [[grid, count]]}}}
--   grids        = minesweeper_grid by id (type, args, score, award_time / award_score, drop [[grid, weight]])
--   blesses      = minesweeper_bless (quality, can_repeat); bless_pools = {pool id: [[bless id, weight]]}; bless_qualities = {id: limit}
--   levels       = {knowledge level id: [{level, need_score, start (Abroad unix s or null), buffs [magic id]}]}; score_awards = {award id: [{key_id, need_score, items [[item, n]]}]}
--   shop         = {shop id: [{id, award_type, award_param, cost}]}; misc; episode_groups = {id: [episode id]}
--   battles[]    = every chapter_point of the episode groups (FightType 20): the one-room tower route like gen_ponder's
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
  if t == "boolean" or t == "number" then return tostring(v) end
  if t == "string" then
    return '"' .. v:gsub('[%c"\\]', function(c) return string.format("\\u%04x", c:byte()) end) .. '"'
  end
  local isarr, n = true, 0
  for k in pairs(v) do n = n + 1; if type(k) ~= "number" then isarr = false end end
  local parts = {}
  if isarr and n == #v then
    for i = 1, n do parts[#parts + 1] = enc(v[i]) end
    return "[" .. table.concat(parts, ",") .. "]"
  end
  for _, k in ipairs(keys(v)) do parts[#parts + 1] = enc(tostring(k)) .. ":" .. enc(v[k]) end
  return "{" .. table.concat(parts, ",") .. "}"
end

local ACT = 39
local ts = xls("time/time_scheme")
local function at(scheme) return scheme and ts[scheme] and ts[scheme].Abroad or nil end
local function list(t) local o = {} for _, k in ipairs(keys(t)) do o[#o + 1] = t[k] end return o end

local ms = xls("minesweeper/minesweeper")[ACT]
local activity = {base_floor = ms.BaseFloor, groups = {}}
for i, gid in ipairs(ms.ChapterGroupId) do
  activity.groups[#activity.groups + 1] = {group_id = gid, begin = at(ms.BeginTime[i]), ["end"] = at(ms.EndTime[i])}
end
local ra = xls("activity/routine_activity")[ACT]
activity.open_time, activity.stop_time, activity.mail_id = at(ra.OpenTime), at(ra.StopTime), ms.MailId[1]

local chapters = {}
for _, id in ipairs(keys(xls("minesweeper/minesweeper_chapter"))) do
  local r = xls("minesweeper/minesweeper_chapter")[id]
  chapters[#chapters + 1] = {id = id, group_id = r.GroupId, level = r.Level, bless_pool = r.BlessId, knowledge_level_id = r.KnowledgeLevelId, score_award_id = r.ScoreAwardId,
                             rank_num = r.RankNum, buff_id = r.BuffId}
end

local floors = {}
local floor_cfg = xls("minesweeper/minesweeper_floor")
for _, gid in ipairs(keys(floor_cfg)) do
  floors[tostring(gid)] = {}
  for _, idx in ipairs(keys(floor_cfg[gid])) do
    local f = floor_cfg[gid][idx]
    local fixed, random = {}, {}
    for _, i in ipairs(keys(f.FixedGrid or {})) do local g = f.FixedGrid[i]; fixed[#fixed + 1] = {g[1], g[2], g[3]} end
    for _, i in ipairs(keys(f.RandomGrid or {})) do local g = f.RandomGrid[i]; random[#random + 1] = {g[1], g[2]} end
    floors[tostring(gid)][tostring(idx)] = {type = f.Type, monster_limit = f.MonsterLimit, fixed = fixed, random = random}
  end
end

local grids = {}
local grid_cfg = xls("minesweeper/minesweeper_grid")
for _, id in ipairs(keys(grid_cfg)) do
  local g = grid_cfg[id]
  local drop = {}
  for _, i in ipairs(keys(g.DropGrid or {})) do drop[#drop + 1] = {g.DropGrid[i][1], g.DropGrid[i][2]} end
  grids[tostring(id)] = {type = g.Type, args = list(g.Args or {}), score = g.Score, award_time = g.AwardTime, award_score = g.AwardScore, drop = drop}
end

local blesses, bless_pools, bless_qualities = {}, {}, {}
local bless_cfg = xls("minesweeper/minesweeper_bless")
for _, id in ipairs(keys(bless_cfg)) do
  local b = bless_cfg[id]
  blesses[tostring(id)] = {quality = b.Quality, can_repeat = b.CanRepeat and true or false, magic = list(b.MagicId or {})}
end
local pool_cfg = xls("minesweeper/minesweeper_bless_pool")
for _, id in ipairs(keys(pool_cfg)) do
  local pool = {}
  for _, k in ipairs(keys(pool_cfg[id].DropList)) do local d = pool_cfg[id].DropList[k]; pool[#pool + 1] = {d[1], d[2]} end
  bless_pools[tostring(id)] = pool
end
local quality_cfg = xls("minesweeper/minesweeper_bless_quality")
for _, id in ipairs(keys(quality_cfg)) do bless_qualities[tostring(id)] = quality_cfg[id].Limit end

local levels = {}
local level_cfg = xls("minesweeper/minesweeper_level")
for _, lid in ipairs(keys(level_cfg)) do
  local rows = {}
  for _, k in ipairs(keys(level_cfg[lid])) do
    local r = level_cfg[lid][k]
    rows[#rows + 1] = {level = r.Level, need_score = r.NeedScore, start = at(r.StartTime), buffs = list(r.BuffId or {})}
  end
  table.sort(rows, function(a, b) return a.level < b.level end)
  levels[tostring(lid)] = rows
end

local award_group, award = xls("award/award_group"), xls("award/award")
local function items_of(group_id)
  local grp = assert(award_group[group_id], "no award group " .. tostring(group_id))
  local out = {}
  for slot = 1, 15 do
    local aid = grp[slot]
    if aid and aid ~= 0 then out[#out + 1] = {award[aid].ItemId, award[aid].Num} end
  end
  return out
end
local score_awards = {}
local sa_cfg = xls("minesweeper/minesweeper_score_award")
for _, aid in ipairs(keys(sa_cfg)) do
  local rows = {}
  for _, k in ipairs(keys(sa_cfg[aid])) do
    local r = sa_cfg[aid][k]
    rows[#rows + 1] = {key_id = r.KeyId, need_score = r.NeedScore, items = items_of(r.AwardGroupId)}
  end
  table.sort(rows, function(a, b) return a.need_score < b.need_score end)
  score_awards[tostring(aid)] = rows
end

local shop = {}
local shop_cfg = xls("minesweeper/minesweeper_shop")
for _, sid in ipairs(keys(shop_cfg)) do
  local rows = {}
  for _, k in ipairs(keys(shop_cfg[sid])) do
    local r = shop_cfg[sid][k]
    rows[#rows + 1] = {id = r.Id, award_type = r.AwardType, award_param = r.AwardParam, cost = r.ConsumeCount}
  end
  table.sort(rows, function(a, b) return a.id < b.id end)
  shop[tostring(sid)] = rows
end

local misc = xls("minesweeper/minesweeper_misc")[1]
local misc_out = {row = misc.Row, col = misc.Col, repeat_buddy_stamina = misc.RepeatBuddyStamina, stamina_limit = misc.StaminaLimit, stamina_sub = {}}
for _, i in ipairs(keys(misc.StaminaSub)) do misc_out.stamina_sub[#misc_out.stamina_sub + 1] = {misc.StaminaSub[i][1], misc.StaminaSub[i][2]} end

local episode_groups, battles = {}, {}
local eg_cfg = xls("minesweeper/minesweeper_episode_group")
local cp = xls("chapter/chapter_point")
local tower, floor, map, room = raw("tower"), raw("tower_floor"), raw("tower_map"), raw("tower_room")
local seen = {}
for _, gid in ipairs(keys(eg_cfg)) do
  episode_groups[tostring(gid)] = list(eg_cfg[gid].EpisodeId)
  for _, epi in ipairs(episode_groups[tostring(gid)]) do
    if not seen[epi] then
      seen[epi] = true
      local c = assert(cp[epi], "no chapter_point " .. epi)
      local t = assert(tower[c.FightId], "no tower " .. c.FightId)
      local fl = floor[t.FloorGroup[1][1]]
      local m = fl and map[fl.MapGroup[1][1]]
      local rm = m and room[m.RoomGroup[1][1]]
      assert(rm, "no room for " .. epi)
      local conn = dofile(D .. "/raw/tower_map_connect/" .. m.MapID .. ".txt")
      local room_num
      for _, k in ipairs(keys(conn.RoomDic)) do room_num = k break end
      battles[#battles + 1] = {epi_id = epi, fight_type = c.FightType, tower_id = c.FightId, floor_id = fl.FloorID, map_id = m.MapID, room_id = rm.RoomID, room_num = room_num,
                               scene_logic = rm.SceneLogicID, tower_type = t.Type, star_conditions = {}}
    end
  end
end
table.sort(battles, function(a, b) return a.epi_id < b.epi_id end)

local f = assert(io.open(OUT, "w"))
f:write(enc({activity_id = ACT, activity = activity, chapters = chapters, floors = floors, grids = grids, blesses = blesses, bless_pools = bless_pools, bless_qualities = bless_qualities,
             levels = levels, score_awards = score_awards, shop = shop, misc = misc_out, episode_groups = episode_groups, battles = battles}), "\n")
f:close()
print("wrote " .. OUT, #chapters .. " chapters", #battles .. " battles")
