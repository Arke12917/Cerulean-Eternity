-- Dumps how the game links its combine recipes (item.item_combine_alias, building.building_combine) to gate/data/item_combine_links.json.
-- aliases: item id -> the recipes that make it (the bag combine window crafts a missing material through them);
-- replacements: recipe id -> {combine building level -> the recipe that replaces it at that level}.
-- Run:   lua5.4 gen_combine_links.lua <dir with XLS/> <out.json>
local D, OUT = arg[1], arg[2]
local function xls(n) return dofile(D .. "/XLS/" .. n .. ".lua") end

-- The keys of `t` in ascending order.
local function sorted_keys(t)
  local k = {}
  for key in pairs(t) do k[#k + 1] = key end
  table.sort(k)
  return k
end

local aliases, parts = xls("item/item_combine_alias"), {}
for _, item in ipairs(sorted_keys(aliases)) do
  local ids = {}
  for _, recipe in ipairs(sorted_keys(aliases[item])) do ids[#ids + 1] = tostring(aliases[item][recipe]) end
  parts[#parts + 1] = string.format('"%d":[%s]', item, table.concat(ids, ","))
end
local alias_text = "{" .. table.concat(parts, ",") .. "}"

local replaced, parts2 = xls("building/building_combine"), {}
for _, recipe in ipairs(sorted_keys(replaced)) do
  local levels = {}
  for _, level in ipairs(sorted_keys(replaced[recipe])) do
    levels[#levels + 1] = string.format('"%d":%d', level, replaced[recipe][level].AfterRepleceId)
  end
  parts2[#parts2 + 1] = string.format('"%d":{%s}', recipe, table.concat(levels, ","))
end
local f = assert(io.open(OUT, "wb"))
f:write('{"aliases":' .. alias_text .. ',"replacements":{' .. table.concat(parts2, ",") .. "}}" .. string.char(10))
f:close()
