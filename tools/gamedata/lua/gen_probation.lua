-- Dumps the Character Trial (activity.buddy_probation, routine_activity 6, ui_buddy_tryout) config to gate/data/buddy_probation.json.
-- Run by tools/gamedata/build.py over the folder clientconfig.py wrote:   lua5.4 gen_probation.lua <dir> <out.json>
--   rows[] = {id, buddy_id, episode_id (the trial's chapter_point), items [[item, count] ...] (award_group AwardId -> award rows), priority, start, end (Abroad unix s)}
-- The rows of the version events (ids 15-30; V1.1 up / down = Forsaken Eternity hub, V1.2 up / down = Whispers of the Stars hub) have their EndTime moved to the "never ends" time scheme 997
-- (2030-04-10) by luaconfig #30 (the client's own hub nodes and lists read the window), so `end` below is that scheme's Abroad time for them; rows 1-14 keep their real window (long over).
LanguageMgr = setmetatable({}, {__index = function() return function(_, k) return tostring(k) end end})
local D, OUT = arg[1], arg[2]
local function xls(n) return dofile(D .. "/XLS/" .. n .. ".lua") end

local function enc(v)
  local t = type(v)
  if t == "nil" then return "null" end
  if t == "boolean" or t == "number" then return tostring(v) end
  if t == "string" then
    return '"' .. v:gsub('[%c"\\]', function(c) return string.format("\\u%04x", c:byte()) end) .. '"'
  end
  local isarr = true
  local n = 0
  for k in pairs(v) do n = n + 1; if type(k) ~= "number" then isarr = false end end
  local parts = {}
  if isarr then
    for i = 1, n do parts[#parts + 1] = enc(v[i]) end
    return "[" .. table.concat(parts, ",") .. "]"
  end
  local ks = {}
  for k in pairs(v) do ks[#ks + 1] = k end
  table.sort(ks, function(a, b) return tostring(a) < tostring(b) end)
  for _, k in ipairs(ks) do parts[#parts + 1] = enc(tostring(k)) .. ":" .. enc(v[k]) end
  return "{" .. table.concat(parts, ",") .. "}"
end

local bp = xls("activity/buddy_probation")
local ts = xls("time/time_scheme")
local award_group = xls("award/award_group")
local award = xls("award/award")
local NEVER_ENDS = 997                       -- time scheme 997: 2030-04-10 (Abroad) / 2030-04-27 (CN)
local FIRST_VERSION_ROW = 15

local ids = {}
for id in pairs(bp) do ids[#ids + 1] = id end
table.sort(ids)
local rows = {}
for _, id in ipairs(ids) do
  local r = bp[id]
  local items = {}
  local grp = award_group[r.AwardId]
  assert(grp, "no award group " .. tostring(r.AwardId))
  for slot = 1, 15 do
    local aid = grp[slot]
    if aid and aid ~= 0 then
      local a = award[aid]
      assert(a, "no award " .. tostring(aid))
      items[#items + 1] = {a.ItemId, a.Num}
    end
  end
  local end_scheme = id >= FIRST_VERSION_ROW and NEVER_ENDS or r.EndTime
  rows[#rows + 1] = {id = id, buddy_id = r.BuddyID, episode_id = r.EpisodeId, award_group = r.AwardId, items = items, priority = r.Priority,
                     start = ts[r.StartTime].Abroad, ["end"] = ts[end_scheme].Abroad}
end
local f = assert(io.open(OUT, "w"))
f:write(enc({rows = rows}), "\n")
f:close()
print("wrote " .. OUT, #rows .. " rows")
