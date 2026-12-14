-- Dumps the main-story node rewards (chapter.chapter_node AwardId = first clear, RepeatAwardId = repeat clears, + Cost / RepeatCost) to gate/data/chapter_node_awards.json.
-- Run by tools/gamedata/build.py over the folder clientconfig.py wrote:   lua5.4 gen_node_awards.lua <dir> <out.json>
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

local node, award, agroup, item = xls("chapter/chapter_node"), xls("award/award"), xls("award/award_group"), xls("item/item")
local comm = xls("commcfg/commcfg")
-- Decoration picture-frame photos (main_scene_video.chartlet) are handed out inside award groups as pseudo-item ids (99xxxx) that are NOT in the item
-- table; the server grants them through the chartlet list, not the bag (gate/data/chartlet_ids.json + _grant_items). Accept those too.
local ok_ch, chartlet = pcall(xls, "main_scene_video/chartlet")
if not ok_ch then chartlet = {} end
-- Outfits (character outfits, weapon skins) are not in the item table either: the client resolves them through item.award_type's id ranges, and the
-- server grants them as ownership (gate/outfits.py), not as bag items.
local function is_outfit(id)
  for _, t in pairs(xls("item/award_type")) do
    if (t.TabName == "buddy_fashion" or t.TabName == "equip_fashion") and id >= t.IdBegin and id <= t.IdEnd then return true end
  end
  return false
end
-- items of an award group that exist in THIS build's item table (an unknown id crashes the client's reward UI), plus known chartlet ids
local function items(gid)
  local out = {}
  for _, aid in ipairs(agroup[gid or 0] or {}) do
    local r = aid ~= 0 and award[aid]
    if r and (item[r.ItemId] or chartlet[r.ItemId] or is_outfit(r.ItemId)) then out[#out + 1] = {r.ItemId, r.Num} end
  end
  return out
end
local nodes = {}
for _, id in ipairs(keys(node)) do
  local r = node[id]
  local first, rep = items(r.AwardId), items(r.RepeatAwardId)
  if #first > 0 or #rep > 0 then
    nodes[tostring(id)] = {first = first, repeat_ = rep, cost = r.Cost or 0, repeat_cost = r.RepeatCost or 0}
  end
end
local f = assert(io.open(OUT, "w"))
f:write(enc({vit_to_exp = comm.OneVitToExp.value, nodes = nodes}) .. string.char(10))
f:close()
local n = 0 for _ in pairs(nodes) do n = n + 1 end
print("nodes with awards", n, "OneVitToExp", comm.OneVitToExp.value)
