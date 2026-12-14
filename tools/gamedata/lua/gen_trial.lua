-- Dumps the Trial of Prophecy (CLIMBING_TOWER, challenge type 18) config to gate/data/trial_of_prophecy.json.
-- Run by tools/gamedata/build.py over the folder clientconfig.py wrote:   lua5.4 gen_trial.lua <dir> <out.json>
--   trials[]  = chapter.climbing_tower rows: {id, order, name, award_group_items (the displayed total), condition = the unlock condition row}
--   points[]  = chapter.climbing_tower_point rows: {id, group, serial, epi_id, pre_id, difficulty, condition (the "previous stage 3 stars" row), name,
--               tower_id, floor_id, map_id, room_id, room_num, scene_logic, tower_type, star_rating,
--               star_conditions [{condition_id, task_type, arg[2]}] (chapter_star_rating -> chapter_star_rating_condition, in order),
--               star_rewards [[[item, count] ...] per star condition] (chapter_star_rating.RewardGroupId -> award_group -> award)}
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

local cp = xls("chapter/chapter_point")
local rating, rcond = xls("chapter/chapter_star_rating"), xls("chapter/chapter_star_rating_condition")
local cond = xls("condition/condition")
local award, agroup = xls("award/award"), xls("award/award_group")
local tower, floor, map, room = raw("tower"), raw("tower_floor"), raw("tower_map"), raw("tower_room")
local ct, ctp = xls("chapter/climbing_tower"), xls("chapter/climbing_tower_point")

local function award_items(group_id)
  local out = {}
  for _, aid in ipairs(agroup[group_id] or {}) do
    if aid ~= 0 and award[aid] then out[#out + 1] = {award[aid].ItemId, award[aid].Num} end
  end
  return out
end

local function cond_row(id)
  local c = id and id ~= 0 and cond[id]
  if not c then return nil end
  local p = {}
  for i = 1, 3 do p[i] = c.Param[i] or 0 end
  return {id = id, type = c.Type, params = p, value = c.Value}
end

local trials = {}
for _, id in ipairs(keys(ct)) do
  local r = ct[id]
  trials[#trials + 1] = {id = r.Id, order = r.Order, name = r.Name, award_group = r.AwardGroup, award_group_items = award_items(r.AwardGroup),
    condition = cond_row(r.Condition), star_id = r.StarId}
end

local points = {}
for _, id in ipairs(keys(ctp)) do
  local r = ctp[id]
  local c = assert(cp[r.PointId], "no chapter_point " .. r.PointId)
  local t = assert(tower[c.FightId], "no tower " .. c.FightId)
  local fl = floor[t.FloorGroup[1][1]]
  local mp = fl and map[fl.MapGroup[1][1]]
  local rm = mp and room[mp.RoomGroup[1][1]]
  assert(rm, "no room for " .. r.PointId)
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
  points[#points + 1] = {
    id = r.Id, group = r.Group, serial = r.Serial, epi_id = r.PointId, pre_id = r.PreId or 0, difficulty = r.Difficulty, name = r.Name,
    condition = cond_row(r.Condition), tower_id = c.FightId, floor_id = fl.FloorID, map_id = mp.MapID, room_id = rm.RoomID, room_num = room_num,
    scene_logic = rm.SceneLogicID, tower_type = t.Type, star_rating = c.StarRating, star_conditions = conds, star_rewards = rewards,
    recommend_fight = c.RecomFightVal,
  }
end

local f = assert(io.open(OUT, "w"))
f:write(enc({trials = trials, points = points}) .. "\n")
f:close()
print("trials", #trials, "points", #points)
