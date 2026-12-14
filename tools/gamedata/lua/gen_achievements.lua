-- Dumps the achievement system config to gate/data/achievements.json.
-- Run by tools/gamedata/build.py over the folder clientconfig.py wrote (its XLS/ tree).
--   lua5.4 gen_achievements.lua <dir> <out.json>
-- groups[gid]      = {classify (1 character / 2 general), routine, unlock_buddy (buddy id of the unlock condition, type 1077, else 0), progress = {progress task ids per column, 0 = none}}
-- achievements[id] = {group, task (condition.task id), cond (condition id), type, params (first 3), value, hide, award = [[item, count], ...]}
-- progress[id]     = {group (whose achievements it counts), need (count of completed achievements), award = [[item, count], ...]}
LanguageMgr = {get_text = function(_, k) return tostring(k) end}
local D, OUT = arg[1], arg[2]
local function load(n) return dofile(D .. "/XLS/" .. (n:gsub("__", "/")) .. ".lua") end
local function sorted_keys(t)
  local k = {}
  for key in pairs(t) do k[#k + 1] = key end
  table.sort(k, function(a, b) return tostring(a) < tostring(b) end)
  return k
end
local function arr(t) local o = {} for _, v in ipairs(t) do o[#o + 1] = tostring(v) end return "[" .. table.concat(o, ",") .. "]" end

local ach, grp = load("achievement__achievement"), load("achievement__achievement_group")
local ptask, pmap = load("achievement__achievement_progress_task"), load("achievement__achievement_progress_map")
local task, cond = load("condition__task"), load("condition__condition")
local award, agroup = load("award__award"), load("award__award_group")

local function award_items(group_id)
  local out = {}
  for _, aid in ipairs(agroup[group_id] or {}) do
    if aid ~= 0 and award[aid] then out[#out + 1] = "[" .. award[aid].ItemId .. "," .. award[aid].Num .. "]" end
  end
  return "[" .. table.concat(out, ",") .. "]"
end

local lines = {}
local gl = {}
for _, gid in ipairs(sorted_keys(grp)) do
  local g = grp[gid]
  local c = g.Condition ~= 0 and cond[g.Condition] or nil
  local buddy = (c and c.Type == 1077) and c.Param[1] or 0
  assert(g.Condition == 0 or c, "group " .. gid .. " has an unknown unlock condition")
  gl[#gl + 1] = string.format('"%s":{"classify":%d,"routine":%d,"unlock_buddy":%d,"progress":%s}', gid, g.Classify, g.IsRoutine, buddy, arr({g.ProgressTask[1] or 0, g.ProgressTask[2] or 0, g.ProgressTask[3] or 0, g.ProgressTask[4] or 0}))
end
local al = {}
for _, id in ipairs(sorted_keys(ach)) do
  local a = ach[id]
  local t = assert(task[a.TaskId], "no task " .. a.TaskId)
  local cid = t.Condition[1]
  local c = assert(cond[cid], "no condition " .. cid)
  al[#al + 1] = string.format('"%s":{"group":%d,"task":%d,"cond":%d,"type":%d,"params":%s,"value":%d,"hide":%d,"award":%s}', id, a.GroupId, a.TaskId, cid, c.Type, arr({c.Param[1], c.Param[2], c.Param[3]}), c.Value, a.IsHide, award_items(t.Award))
end
local pl = {}
for _, id in ipairs(sorted_keys(ptask)) do
  local p = ptask[id]
  local c = assert(cond[p.Condition], "no progress condition " .. p.Condition)
  assert(c.Type == 1060 and pmap[id].GroupId == c.Param[1], "progress task " .. id .. " does not count its own group")
  pl[#pl + 1] = string.format('"%s":{"group":%d,"need":%d,"award":%s}', id, pmap[id].GroupId, c.Value, award_items(p.Award))
end
local f = assert(io.open(OUT, "w"))
f:write('{\n"groups":{\n' .. table.concat(gl, ",\n") .. '},\n"achievements":{\n' .. table.concat(al, ",\n") .. '},\n"progress":{\n' .. table.concat(pl, ",\n") .. '}\n}\n')
f:close()
