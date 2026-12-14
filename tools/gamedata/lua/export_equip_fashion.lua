-- Reads equip/equip_fashion (weapon skins) from the extracted luapack config
-- and writes equip_fashion.json: { "<id>": {sub_type, buddy_id, is_hide} }.
-- Same "read it the game's way" approach as tools/export_buddies.lua.
--
--   lua5.4 export_equip_fashion.lua > equip_fashion.json   (run from the folder tools/gamedata/clientconfig.py wrote)

LanguageMgr = setmetatable({}, {__index = function() return function() return "" end end})
setmetatable(_G, {__index = function() return LanguageMgr end})

local PREFIXES = {"XLS", "8XLS", "PoXLS", "_eXLS", "QXLS", "4XLS", "]XLS",
                  "T_XLS", "0/XLS", "5/XLS", " /XLS"}
local function load_cfg(sp)
  for _, p in ipairs(PREFIXES) do
    local f = io.open(p .. "/" .. sp .. ".lua", "rb")
    if f then f:close() return assert(loadfile(p .. "/" .. sp .. ".lua", "bt"))() end
  end
  error("config not found: " .. sp)
end

local cfg = load_cfg("equip/equip_fashion")

local ids = {}
for id in pairs(cfg) do ids[#ids + 1] = id end
table.sort(ids)

local parts = {}
for _, id in ipairs(ids) do
  local row = cfg[id]
  parts[#parts + 1] = string.format(
    '  "%s": {"sub_type": %d, "buddy_id": %d, "is_hide": %s}',
    tostring(id), tonumber(row.EquipSubType) or 0,
    tonumber(row.BuddyId) or 0, row.IsHide and "true" or "false")
end
io.write("{\n" .. table.concat(parts, ",\n") .. "\n}\n")
