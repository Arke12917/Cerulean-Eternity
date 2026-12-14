-- Resolves every treasure chest's award chain
--   episode_box.episode_box[id].AwardID -> award.award_group[gid] (15 slots)
--   -> award.award[slot].{ItemId, Num}
-- and writes episode_box_awards.json: { "<chest_id>": [ {id, count}, ... ] }.
-- Feeds fighted.py's update_episode_box_status award_list (the reward popup,
-- which is also what triggers MSG_TREASURE_CHEST_OPEN_FINISH -> the ENTITY
-- chest actually being removed from the scene).
--
--   lua5.4 export_episode_box_awards.lua > episode_box_awards.json   (run from the folder tools/gamedata/clientconfig.py wrote)

LanguageMgr = setmetatable({}, {__index = function() return function() return "" end end})
setmetatable(_G, {__index = function() return LanguageMgr end})

local PREFIXES = {"xaXLS", "j_XLS", "XLS", "8XLS", "PoXLS", "_eXLS", "QXLS",
                  "4XLS", "]XLS", "T_XLS", "KXLS", "gXLS"}
local function load_cfg(sp)
  for _, p in ipairs(PREFIXES) do
    local f = io.open(p .. "/" .. sp .. ".lua", "rb")
    if f then f:close() return assert(loadfile(p .. "/" .. sp .. ".lua", "bt"))() end
  end
  error("config not found: " .. sp)
end

local box   = load_cfg("episode_box/episode_box")
local groups = load_cfg("award/award_group")
local awards = load_cfg("award/award")
-- item.item -- skip award items that don't exist in THIS build's item table
-- (e.g. 980001-3 / 980010 / 980020 are in the award config but not item.item
-- in GLOBAL v1.2.100). Sending one crashes the client's reward-pickup UI
-- (refresh_left_pick_up_tips reads item_cfg.Quality on nil), which is the
-- ONLY thing that fires MSG_TREASURE_CHEST_OPEN_FINISH -> an ENTITY chest is
-- then never removed from the scene.
local item_cfg = load_cfg("item/item")
-- Ancient Marks (award type 26, ids 980000-989999) live in buddy.buddy_puzzle, not item.item. The mark system is built (gate/gated.py
-- _grant_puzzles, protocols 4400-4410) and the client's reward UI resolves them through ShareRes.get_item_cfg's award_type fallback, so keep them.
local puzzle_cfg = load_cfg("buddy/buddy_puzzle")

local ids = {}
for id in pairs(box) do ids[#ids + 1] = id end
table.sort(ids)

local parts = {}
for _, id in ipairs(ids) do
  local gid = box[id].AwardID
  local g = gid and groups[gid]
  local out_items = {}
  if g then
    for i = 1, 15 do
      local a = g[i]
      if a and a ~= 0 then
        local r = awards[a]
        if r and r.ItemId and r.Num and (item_cfg[tonumber(r.ItemId)] or puzzle_cfg[tonumber(r.ItemId)]) then
          out_items[#out_items + 1] = string.format('{"id": %d, "count": %d}',
            tonumber(r.ItemId), tonumber(r.Num))
        end
      end
    end
  end
  parts[#parts + 1] = string.format('  "%s": [%s]',
    tostring(id), table.concat(out_items, ", "))
end
io.write("{\n" .. table.concat(parts, ",\n") .. "\n}\n")
