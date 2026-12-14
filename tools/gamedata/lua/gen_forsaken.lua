-- Dumps the Forsaken Eternity (VERSION_ACTIVITY 25) minigame config to gate/data/forsaken_eternity.json.
-- Run by tools/gamedata/build.py over the folder clientconfig.py wrote:   lua5.4 gen_forsaken.lua <dir> <out.json>
--   puzzle  = Puzzle Game (activity 29, ui puzzle_game_stage_panel): episodes (activity.puzzle_game_episode, ActivityId 29), task group + tasks
--   music   = Music Game (activity 30, ui music_game_main_panel): chapters (music_mini_game_chapter), episodes (music_mini_game_episode), task groups
--   mobius  = Mobius / mini-game compilation (activity 23, ui ui_act_battle_game): episodes (activity_mini_game_episode, ActivityId 23), their chapter_point
--             rows (FightType 19) with star ratings, task group
--   open_time = the Abroad column of the row's time.time_scheme (unix seconds)
--   tasks[] = {id, group, cond_id, type, params[3], value, items [[item, count] ...]} (condition.task -> condition.condition, award_group -> award)
LanguageMgr = setmetatable({}, {__index = function() return function(_, k) return tostring(k) end end})
local D, OUT = arg[1], arg[2]
local function xls(n) return dofile(D .. "/XLS/" .. n .. ".lua") end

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

local scheme, routine = xls("time/time_scheme"), xls("activity/routine_activity")
local function at(id) return scheme[id] and tonumber(scheme[id].Abroad) or 0 end      -- the Global client reads the Abroad column
local task, bygroup, cond = xls("condition/task"), xls("condition/task_by_group"), xls("condition/condition")
local award, agroup = xls("award/award"), xls("award/award_group")
local cp = xls("chapter/chapter_point")
local rating, rcond = xls("chapter/chapter_star_rating"), xls("chapter/chapter_star_rating_condition")

local function award_items(group_id)
  local out = {}
  for _, aid in ipairs(agroup[group_id] or {}) do
    if aid ~= 0 and award[aid] then out[#out + 1] = {award[aid].ItemId, award[aid].Num} end
  end
  return out
end

local function list(t)
  local o = {}
  for _, k in ipairs(keys(t or {})) do if t[k] ~= 0 then o[#o + 1] = t[k] end end
  return o
end

local function tasks_of(group)
  local out = {}
  for _, id in ipairs(keys(bygroup[group] or {})) do
    local r = task[id]
    local c = cond[r.Condition[1]]
    out[#out + 1] = {id = id, group = group, cond_id = r.Condition[1], type = c.Type, params = {c.Param[1] or 0, c.Param[2] or 0, c.Param[3] or 0},
                     value = c.Value, items = award_items(r.Award), name = r.Name, desc = r.Desc}
  end
  return out
end

local out = {}

-- Puzzle Game
local pg, pge = xls("activity/puzzle_game"), xls("activity/puzzle_game_episode")
out.puzzle = {}
for _, aid in ipairs({29}) do
  local eps = {}
  for _, id in ipairs(keys(pge)) do
    local e = pge[id]
    if e.ActivityId == aid then
      eps[#eps + 1] = {id = id, sort = e.SortId, front = e.FrontEpisodeId or 0, open_day = e.OpenDay, pass_time = e.PassTime, epic_pass_time = e.EpicPassTime,
                       graph = e.MapGraphId, sub_graph = list(e.SubGraph)}
    end
  end
  table.sort(eps, function(a, b) return a.sort < b.sort end)
  out.puzzle[tostring(aid)] = {activity_id = aid, open_time = at(routine[aid].OpenTime), mail_id = pg[aid].MailId, task_group = pg[aid].TaskGroupId, episodes = eps, tasks = tasks_of(pg[aid].TaskGroupId)}
end

-- Music Game
local mg, mchap, mep = xls("activity/music_mini_game"), xls("activity/music_mini_game_chapter"), xls("activity/music_mini_game_episode")
out.music = {}
for _, aid in ipairs({30}) do
  local chapters, eps = {}, {}
  for _, cid in ipairs(mg[aid].ChapterId and list(mg[aid].ChapterId) or {}) do
    local c = mchap[cid]
    chapters[#chapters + 1] = {id = cid, sort = c.Sort, start_time = c.StartTime, episodes = list(c.EpisodeId)}
  end
  for _, id in ipairs(keys(mep)) do
    local e = mep[id]
    eps[#eps + 1] = {id = id, front = e.FrontEpisodeId or 0, max_score = e.MaxScore, star_score = list(e.StarScore), duration = e.Duration, start_time = e.StartTime,
                     bgm = e.BGM}
  end
  out.music[tostring(aid)] = {activity_id = aid, mail_id = mg[aid].MailId, task_group = mg[aid].TaskGroupId, hard_task_group = mg[aid].HardTaskGroupId,
                              chapters = chapters, episodes = eps, tasks = tasks_of(mg[aid].TaskGroupId), hard_tasks = tasks_of(mg[aid].HardTaskGroupId)}
end

-- Mobius (activity mini game compilation): one single-room fight per episode (tower Type 4), routed like the Trial of Prophecy / independent stages
local function raw(n) return dofile(D .. "/raw/" .. n .. ".txt") end
local tower, floor, map, room = raw("tower"), raw("tower_floor"), raw("tower_map"), raw("tower_room")
local amg, amge = xls("activity/activity_mini_game"), xls("activity/activity_mini_game_episode")
out.mobius = {}
for _, aid in ipairs({23}) do
  local eps = {}
  for _, id in ipairs(keys(amge)) do
    local e = amge[id]
    if e.ActivityId == aid then
      local c = assert(cp[e.EpisodeId], "no chapter_point " .. e.EpisodeId)
      local t = assert(tower[c.FightId], "no tower " .. c.FightId)
      local fl = floor[t.FloorGroup[1][1]]
      local mp = fl and map[fl.MapGroup[1][1]]
      local rm = mp and room[mp.RoomGroup[1][1]]
      assert(rm, "no room for " .. e.EpisodeId)
      local conn = dofile(D .. "/raw/tower_map_connect/" .. mp.MapID .. ".txt")
      local room_num
      for _, k in ipairs(keys(conn.RoomDic)) do room_num = k break end
      local rt = assert(rating[c.StarRating], "no rating " .. c.StarRating)
      local conds, rewards = {}, {}
      for i, cid in ipairs(rt.Condition) do
        if cid ~= 0 then
          local rc = assert(rcond[cid], "no star condition " .. cid)
          conds[#conds + 1] = {condition_id = cid, task_type = rc.ConditionType, arg = {rc.Arg[1] or 0, rc.Arg[2] or 0}}
          rewards[#rewards + 1] = award_items(rt.RewardGroupId[i] or 0)
        end
      end
      eps[#eps + 1] = {id = id, epi_id = e.EpisodeId, front = e.FrontGameId or 0, type_id = e.MiniGameTypeId, open_scheme = e.OpenTime, open_time = at(e.OpenTime),
                       tower_id = c.FightId, floor_id = fl.FloorID, map_id = mp.MapID, room_id = rm.RoomID, room_num = room_num, scene_logic = rm.SceneLogicID,
                       tower_type = t.Type, fight_type = c.FightType, star_rating = c.StarRating, star_conditions = conds, star_rewards = rewards}
    end
  end
  out.mobius[tostring(aid)] = {activity_id = aid, mail_id = amg[aid].MailId, task_group = amg[aid].TaskGroupId, node = amg[aid].Node, episodes = eps,
                               tasks = tasks_of(amg[aid].TaskGroupId)}
end

local f = assert(io.open(OUT, "w"))
f:write(enc(out), "\n")
f:close()
print("wrote " .. OUT)
