-- Dumps the Time and Thoughts (ponder maze, activity 41, Whispers of the Stars) config to gate/data/ponder_maze.json.
-- Run by tools/gamedata/build.py over the folder clientconfig.py wrote:   lua5.4 gen_ponder.lua <dir> <out.json>
--   points[]  = activity.ponder_maze_point rows + their map: {id, map_id, pre_point, unlock_scheme, unlock_time (Abroad unix s), target_ponder, def_ponder}
--   ponders[] = activity.ponder ids (the handbook entries a run can unlock)
--   tasks[]   = task group TaskGroup of the activity: {id, cond_id, type, params[3], value, items [[item, count] ...]}
--   battles[] = every chapter_point named by a battle option (activity.ponder_maze_node_option, OptionType 3 Param[1]), FightType 22: the one-room tower route
--               (tower_id, floor_id, map_id, room_id, room_num, scene_logic) and its star goals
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

local scheme = xls("time/time_scheme")
local function at(id) return id and scheme[id] and tonumber(scheme[id].Abroad) or 0 end      -- the Global client reads the Abroad column
local task, bygroup, cond = xls("condition/task"), xls("condition/task_by_group"), xls("condition/condition")
local award, agroup = xls("award/award"), xls("award/award_group")
local cp = xls("chapter/chapter_point")
local rating, rcond = xls("chapter/chapter_star_rating"), xls("chapter/chapter_star_rating_condition")
local tower, floor, map, room = raw("tower"), raw("tower_floor"), raw("tower_map"), raw("tower_room")
local act, pt, mp = xls("activity/ponder_maze_activity"), xls("activity/ponder_maze_point"), xls("activity/ponder_maze_map")
local ponder, opt = xls("activity/ponder"), xls("activity/ponder_maze_node_option")
local ACT = 41

local function award_items(group_id)
  local out = {}
  for _, aid in ipairs(agroup[group_id] or {}) do
    if aid ~= 0 and award[aid] then out[#out + 1] = {award[aid].ItemId, award[aid].Num} end
  end
  return out
end

local points = {}
for _, pid in ipairs(act[ACT].Point and (function() local l = {} for _, k in ipairs(keys(act[ACT].Point)) do l[#l + 1] = act[ACT].Point[k] end return l end)() or {}) do
  local p, m = pt[pid], mp[pt[pid].MapID]
  points[#points + 1] = {id = pid, map_id = p.MapID, pre_point = p.PrePoint or 0, unlock_scheme = p.UnlockTime or 0, unlock_time = at(p.UnlockTime),
                         target_ponder = m.TargetPonder or 0, def_ponder = m.DefPonder or 0}
end

local ponders = {}
for _, id in ipairs(keys(ponder)) do ponders[#ponders + 1] = id end

local tasks = {}
for _, id in ipairs(keys(bygroup[act[ACT].TaskGroup] or {})) do
  local r = task[id]
  local c = cond[r.Condition[1]]
  tasks[#tasks + 1] = {id = id, group = r.Group, cond_id = r.Condition[1], type = c.Type, params = {c.Param[1] or 0, c.Param[2] or 0, c.Param[3] or 0}, value = c.Value,
                       items = award_items(r.Award)}
end

local battles, seen = {}, {}
for _, oid in ipairs(keys(opt)) do
  local o = opt[oid]
  local epi = o.Param and o.Param[1]
  if epi and cp[epi] and not seen[epi] then
    seen[epi] = true
    local c = cp[epi]
    local t = assert(tower[c.FightId], "no tower " .. c.FightId)
    local fl = floor[t.FloorGroup[1][1]]
    local m = fl and map[fl.MapGroup[1][1]]
    local rm = m and room[m.RoomGroup[1][1]]
    assert(rm, "no room for " .. epi)
    local conn = dofile(D .. "/raw/tower_map_connect/" .. m.MapID .. ".txt")
    local room_num
    for _, k in ipairs(keys(conn.RoomDic)) do room_num = k break end
    local rt = rating[c.StarRating]
    local conds = {}
    for _, cid in ipairs(rt and rt.Condition or {}) do
      if cid ~= 0 then
        local rc = assert(rcond[cid], "no star condition " .. cid)
        conds[#conds + 1] = {condition_id = cid, task_type = rc.ConditionType, arg = {rc.Arg[1] or 0, rc.Arg[2] or 0}}
      end
    end
    battles[#battles + 1] = {epi_id = epi, fight_type = c.FightType, tower_id = c.FightId, floor_id = fl.FloorID, map_id = m.MapID, room_id = rm.RoomID,
                             room_num = room_num, scene_logic = rm.SceneLogicID, tower_type = t.Type, star_conditions = conds}
  end
end
table.sort(battles, function(a, b) return a.epi_id < b.epi_id end)

local f = assert(io.open(OUT, "w"))
f:write(enc({activity_id = ACT, mail_id = act[ACT].MailId, task_group = act[ACT].TaskGroup, points = points, ponders = ponders, tasks = tasks, battles = battles}), "\n")
f:close()
print("wrote " .. OUT, #points .. " points", #ponders .. " ponders", #tasks .. " tasks", #battles .. " battles")
