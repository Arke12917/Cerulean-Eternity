-- Dumps the Seer Level table (player.player_upgrade) and the sys_open rows gated by the Seer Level to gate/data/seer_levels.json.
-- Run by tools/gamedata/build.py over the folder clientconfig.py wrote:   lua5.4 gen_seer.lua <dir> <out.json>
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

local up = xls("player/player_upgrade")
local jr, award, agroup, item = xls("player/journey"), xls("award/award"), xls("award/award_group"), xls("item/item")

local so, cond = xls("sysopen/sys_open"), xls("condition/condition")
local levels = {}
for _, k in ipairs(keys(up)) do
  local r = up[k]
  levels[#levels + 1] = {level = r.Level, need_exp = r.NeedEXP, rec_limit = r.RecLimit, rec_award = r.RecAward, award = r.Award}
end
-- systems whose own unlock condition is the Seer Level (condition type 1008, cond_role_lv): sys_open.Id -> level
local sys_levels = {}
-- systems opened by finishing a story node (condition type 1083, cond_node_finish): sys_open.Id -> node id (Param 1)
local sys_nodes = {}
for _, id in ipairs(keys(so)) do
  for _, cid in ipairs(so[id].Condition or {}) do
    local c = cid ~= 0 and cond[cid]
    if c and c.Type == 1008 then sys_levels[tostring(id)] = c.Value end
    if c and c.Type == 1083 then sys_nodes[tostring(id)] = c.Param[1] end
  end
end
-- the Seer-level rewards (player.journey; the "Level N Reward" screen): one per level 2-60, claimed once. Items missing from this build's item table are left out, except Ancient Marks.
local journey = {}
for _, id in ipairs(keys(jr)) do
  local r, items = jr[id], {}
  for _, aid in ipairs(agroup[r.AwardGroup] or {}) do
    local a = aid ~= 0 and award[aid]
    -- Ancient Marks (ids 980000-989999) are not in the item table either, but the inventory grants them as marks.
    if a and (item[a.ItemId] or (a.ItemId >= 980000 and a.ItemId <= 989999)) then items[#items + 1] = {a.ItemId, a.Num} end
  end
  journey[#journey + 1] = {id = r.Id, level = cond[r.Condition].Value, items = items}
end
local f = assert(io.open(OUT, "w"))
f:write(enc({levels = levels, sys_open_levels = sys_levels, sys_open_nodes = sys_nodes, journey = journey}) .. string.char(10))
f:close()
print("levels", #levels)
