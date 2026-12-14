-- Pure Energy Bonus (battle pass) data -> JSON on stdout. Run in the directory holding the decompiled-or-compiled luaconfig chunks
-- (tools/gamedata/clientconfig.py writes the chunks to <dir>/XLS/<folder>/<name>.lua; they are loaded as they are):
--   lua5.4 tools/gen_battle_pass_json.lua [season_id=9] > gate/data/battle_pass.json
-- Needs: battle_passport/{battle_passport,battle_passport_group_data}, award/{award,award_group}, condition/{task,task_by_group},
--        task/{daily_task,daily_task_reward,weekly_task,weekly_task_reward,random_task}
LanguageMgr = {get_text = function(_, k) return tostring(k) end}
local D = arg[1]
local function load(dir, name) return dofile(D .. "/XLS/" .. dir .. "/" .. name .. ".lua") end
local bp = load("battle_passport", "battle_passport")
local gd = load("battle_passport", "battle_passport_group_data")
local aw = load("award", "award")
local ag = load("award", "award_group")
local task = load("condition", "task")
local tbg = load("condition", "task_by_group")
local cond = load("condition", "condition")
local keys = load("battle_passport", "battle_passport_key")
local season = bp[tonumber(arg[2] or 9)]

local function items(group_id)
  local out = {}
  local g = ag[group_id]
  if g then
    for _, aid in ipairs(g) do
      local r = aw[aid]
      if r and r.ItemId then out[#out + 1] = string.format("[%d,%d]", r.ItemId, r.Num) end
    end
  end
  return "[" .. table.concat(out, ",") .. "]"
end
local function choices(group_id)
  local out = {}
  local g = ag[group_id]
  if g then
    for _, aid in ipairs(g) do
      local r = aw[aid]
      if r and r.ItemId then out[#out + 1] = string.format("[%d,%d,%d]", aid, r.ItemId, r.Num) end
    end
  end
  return "[" .. table.concat(out, ",") .. "]"
end

local out = {}
local function add(s) out[#out + 1] = s end

local levels = {}
for _, r in ipairs(gd[season.Group]) do
  local sel = r.SelectAward and string.format('"select":{"group":%d,"choices":%s},', r.SelectAward, choices(r.SelectAward)) or ""
  local selsr = r.SelectSeniorAward and string.format('"select_senior":{"group":%d,"choices":%s},', r.SelectSeniorAward, choices(r.SelectSeniorAward)) or ""
  levels[#levels + 1] = string.format('{"lv":%d,"big":%s,%s%s"normal":%s,"senior":%s}', r.Level, tostring(r.IsBigAward == true), sel, selsr,
    r.Award ~= 0 and items(r.Award) or "[]", r.SeniorAward ~= 0 and items(r.SeniorAward) or "[]")
end

local task_ids = {}
local function collect(ids) for _, id in ipairs(ids) do task_ids[id] = true end end
local daily, daily_pts, weekly, weekly_pts = {}, {}, {}, {}
for _, r in ipairs(load("task", "daily_task")) do daily[#daily + 1] = r.TaskId end
for _, r in ipairs(load("task", "daily_task_reward")) do daily_pts[#daily_pts + 1] = r.TaskId end
for _, r in ipairs(load("task", "weekly_task")) do weekly[#weekly + 1] = r.TaskId end
for _, r in ipairs(load("task", "weekly_task_reward")) do weekly_pts[#weekly_pts + 1] = r.TaskId end
local season_tasks = {}
for id in pairs(tbg[season.TaskGroup] or {}) do season_tasks[#season_tasks + 1] = id end
table.sort(season_tasks)
local random_by_day = {}
for _, r in ipairs(load("task", "random_task")) do
  local ids = {}
  for id in pairs(tbg[r.TaskGroup] or {}) do ids[#ids + 1] = id end
  table.sort(ids)
  random_by_day[#random_by_day + 1] = string.format('"%d":[%s]', r.Id, table.concat(ids, ","))
  collect(ids)
end
collect(daily); collect(daily_pts); collect(weekly); collect(weekly_pts); collect(season_tasks)

local tasks = {}
local sorted = {}
for id in pairs(task_ids) do sorted[#sorted + 1] = id end
table.sort(sorted)
for _, id in ipairs(sorted) do
  local t = task[id]
  local c = t and cond[t.Condition[1]]
  if t and c then
    tasks[#tasks + 1] = string.format('"%d":{"type":%d,"param":%d,"value":%d,"items":%s}', id, c.Type, c.Param[1] or 0, c.Value, items(t.Award))
  end
end

local function list(t) return "[" .. table.concat(t, ",") .. "]" end
add('{"_comment":"Pure Energy Bonus (battle pass, client monthtask / passport_mgr), season ' .. season.Id .. '. Extracted from XLS/battle_passport/*, award/*, condition/task*, task/* (tools/dump_luaconfig_chunks.py + tools/gen_battle_pass_json.lua). Level rows: normal/senior = item,count lists of the award groups; select/select_senior = choose-one groups [award_id,item,count] (c2gs_get_battle_pass_special_reward sends the award_id). items 12 = BATTLEPASSPORT_EXP (becomes pass exp, not a currency), 8/9 = DAILY/WEEKLY_TASK_POINT. buy[1]/[2]/[3] = immediate rewards of the senior purchase / senior->special upgrade / direct special purchase (BuyAwardGroup).",')
add(string.format('"season":{"id":%d,"grade_exp":%d,"circulate_exp":%d,"week_max_exp":%d,"buy_max_grade":%d,"cost_item":%d,"cost_count":%d,"circulate":%s,"buy":{"1":%s,"2":%s,"3":%s},"levels":[%s]},',
  season.Id, season.GradeExp, season.CirculateExp, season.WeekGetMaxExp, season.BuyMaxGrade, season.CostItemId, season.CostItemCount,
  items(season.CirculateAward), items(season.BuyAwardGroup[1]), items(season.BuyAwardGroup[2]), items(season.BuyAwardGroup[3]), table.concat(levels, ",")))
local keylist = {}
for _, r in ipairs(keys) do
  local q = {}
  for _, k in ipairs(r.sdkkey) do q[#q + 1] = '"' .. k .. '"' end
  keylist[#keylist + 1] = string.format('"%d":[%s]', r.Id, table.concat(q, ","))
end
add('"buy_keys":{' .. table.concat(keylist, ",") .. '},')
add(string.format('"daily":%s,"daily_points":%s,"weekly":%s,"weekly_points":%s,"season_tasks":%s,"random_by_weekday":{%s},', list(daily), list(daily_pts), list(weekly), list(weekly_pts), list(season_tasks), table.concat(random_by_day, ",")))
add('"tasks":{' .. table.concat(tasks, ",") .. '}}')
print(table.concat(out, "\n"))
