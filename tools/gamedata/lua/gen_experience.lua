-- Dumps the Experience tasks (chain_centre.centre_event: the first Quest-screen tab) and the independent stages (FightType 14) their conditions name
-- to gate/data/experience_tasks.json. Run by tools/gamedata/build.py over the folder clientconfig.py wrote:   lua5.4 gen_experience.lua <dir> <out.json>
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
local cond = xls("condition/condition")
local award, agroup, item = xls("award/award"), xls("award/award_group"), xls("item/item")
local tower, floor, map, room = raw("tower"), raw("tower_floor"), raw("tower_map"), raw("tower_room")
local ev = xls("chain_centre/centre_event")
local desc = xls("chain_centre/centre_event_group_desc")

local function award_items(group_id)
  local out = {}
  for _, aid in ipairs(agroup[group_id or 0] or {}) do
    local r = aid ~= 0 and award[aid]
    if r and item[r.ItemId] then out[#out + 1] = {r.ItemId, r.Num} end
  end
  return out
end

local tasks, epis = {}, {}
for _, id in ipairs(keys(ev)) do
  local r = ev[id]
  local conds = {}
  for _, cid in ipairs(r.Condition or {}) do
    if cid ~= 0 then
      local c = assert(cond[cid], "no condition " .. cid)
      assert(c.Type == 1024, "unhandled condition type " .. c.Type)
      conds[#conds + 1] = {id = cid, epi = c.Param[1], value = c.Value}
      epis[c.Param[1]] = true
    end
  end
  tasks[#tasks + 1] = {id = r.Id, group = r.GroupId, sort = r.Sort, task_type = r.TaskType, deliver = r.Deliver, open_type = r.OpenType,
    award = r.Award, award_items = award_items(r.Award), conditions = conds}
end

local points = {}
for _, epi in ipairs(keys(epis)) do
  local c = assert(cp[epi], "no chapter_point " .. epi)
  local t = assert(tower[c.FightId], "no tower " .. c.FightId)
  local fl = floor[t.FloorGroup[1][1]]
  local mp = fl and map[fl.MapGroup[1][1]]
  local rm = mp and room[mp.RoomGroup[1][1]]
  assert(rm, "no room for " .. epi)
  local conn = dofile(D .. "/raw/tower_map_connect/" .. mp.MapID .. ".txt")
  local room_num
  for _, k in ipairs(keys(conn.RoomDic)) do room_num = k break end
  points[#points + 1] = {epi_id = epi, fight_type = c.FightType, tower_id = c.FightId, floor_id = fl.FloorID, map_id = mp.MapID, room_id = rm.RoomID,
    room_num = room_num, scene_logic = rm.SceneLogicID, tower_type = t.Type, recommend_fight = c.RecomFightVal}
end

-- the Field Station "bird" dispatch missions (building.building_adventure_task with a ChainCentreEventId): each one, once completed, hands out the Experience
-- task of that centre_event group; its Condition ids say when the mission is offered
local at = xls("building/building_adventure_task")
local birds = {}
for _, id in ipairs(keys(at)) do
  local r = at[id]
  if r.ChainCentreEventId and r.ChainCentreEventId > 0 then
    local conds = {}
    for _, cid in ipairs(r.Condition or {}) do
      if cid ~= 0 then
        local c = assert(cond[cid], "no condition " .. cid)
        conds[#conds + 1] = {id = cid, type = c.Type, param = c.Param[1], value = c.Value}
      end
    end
    birds[#birds + 1] = {task_id = r.Id, group = r.ChainCentreEventId, quality = r.Quality, conditions = conds}
  end
end

local types = {}
for _, k in ipairs(keys(desc)) do types[#types + 1] = {task_type = desc[k].TaskType, label = desc[k].LabelNum} end

local f = assert(io.open(OUT, "w"))
f:write(enc({tasks = tasks, points = points, types = types, birds = birds}) .. string.char(10))
f:close()
print("tasks", #tasks, "points", #points, "birds", #birds)
