-- Dumps the Retrieval (gacha) config tables to gate/data/retrieval.json.
-- Run by tools/gamedata/build.py over the folder clientconfig.py wrote (its XLS/ tree).
--   lua5.4 gen_retrieval.lua <dir> <out.json>
LanguageMgr = {get_text = function(_, k) return tostring(k) end}
local function enc(v)
  local t = type(v)
  if t == "table" then
    local n, isarr = 0, true
    for k in pairs(v) do n = n + 1 if type(k) ~= "number" then isarr = false end end
    local o = {}
    if isarr and n > 0 then
      local maxk = 0 for k in pairs(v) do if k > maxk then maxk = k end end
      if maxk == n or maxk <= 4 then   -- small sparse arrays (DrawCnt = {[2] = 10}) keep their holes as null
        for i = 1, maxk do o[i] = enc(v[i]) end
        return "[" .. table.concat(o, ",") .. "]"
      end
    end
    if n == 0 then return "[]" end
    local keys = {} for k in pairs(v) do keys[#keys + 1] = k end
    table.sort(keys, function(a, b) return tostring(a) < tostring(b) end)
    for _, k in ipairs(keys) do o[#o + 1] = string.format("%q:%s", tostring(k), enc(v[k])) end
    return "{" .. table.concat(o, ",") .. "}"
  elseif t == "string" then return string.format("%q", v):gsub("\\n", "\n")
  elseif t == "boolean" then return tostring(v)
  elseif v == nil then return "null"
  else return tostring(v) end
end
local D, OUT = arg[1], arg[2]
local function load(cat, name) return dofile(D .. "/XLS/" .. cat .. "/" .. name .. ".lua") end
-- Content the Global config lacks but the CN client serves (the backported Balalaika banners, pools 1006 / 3007): the CN pack's draw / drop
-- chunks (extract them into $CN_DIR) are merged in for these pool ids, and for any layer / leaf / guarantee row the Global tables do not have.
local CN_DIR = os.getenv("CN_DIR")
local CN_POOLS = {[1006] = true, [3007] = true}
local function load_cn(cat, name)
  if not CN_DIR then return {} end
  return dofile(CN_DIR .. "/XLS/" .. cat .. "/" .. name .. ".lua")
end
local function merged(cat, name)
  local t = load(cat, name)
  for id, row in pairs(load_cn(cat, name)) do if t[id] == nil then t[id] = row end end
  return t
end
local pool = load("draw", "draw_pool")
for id, row in pairs(load_cn("draw", "draw_pool")) do if CN_POOLS[id] then pool[id] = row end end
local pools = {}
for id, r in pairs(pool) do
  pools[id] = {Group = r.Group, Type = r.Type, CostId = r.CostId, CostCnt = r.CostCnt, Discount = r.Discount,
    DrawCnt = r.DrawCnt, DropList = r.DropList, Guarantee = r.Guarantee, Arg = r.Arg, Count = r.Count,
    FreeCount = r.FreeCount, LimitedTimeFreeId = r.LimitedTimeFreeId, DayLimitCnt = r.DayLimitCnt, Sort = r.Sort}
end
local layers = {}
for id, r in pairs(merged("drop", "drop_layer")) do
  local cells, keys = {}, {}
  for k in pairs(r.DropCells) do keys[#keys + 1] = k end  -- sparse (index 1 is missing in some layers): ipairs would skip them
  table.sort(keys)
  for _, k in ipairs(keys) do local c = r.DropCells[k] cells[#cells + 1] = {c.CellId, c.Probability, c.DropCount} end
  layers[id] = cells
end
local base = {}
for id, r in pairs(merged("drop", "drop_layer_base")) do base[id] = {r.ItemId, r.MinCount, r.MaxCount} end
local guar = {}
for id, r in pairs(merged("drop", "drop_guarantee")) do
  local e = {}
  for _, g in ipairs(r) do e[#e + 1] = {g.Index, g.CellId, g.InheritId, g.WatchCount} end
  table.sort(e, function(a, b) return a[1] < b[1] end)
  guar[id] = e
end
local groups = {}
for id, r in pairs(load("draw", "draw_pool_group")) do groups[id] = {SaveType = r.SaveType, Arg = r.Arg} end
local choose = {}
for id, r in pairs(load("draw", "draw_pool_choose_group")) do choose[id] = {Group = r.Group, BuddyId = r.BuddyId, DropList = r.DropList, ItemId = r.ItemId} end
local sel = {}
for id, r in pairs(load("draw", "draw_select_reward")) do sel[id] = {BuddyId = r.BuddyId, Count = r.Count, DrawPool = r.DrawPool} end
local quality = {}
for id, r in pairs(load("buddy", "buddy")) do quality[id] = r.Quality end
local out = {
  buddy_quality = quality,
  pools = pools, layers = layers, base = base, guarantee = guar,
  guarantee_limit = load("drop", "drop_guarantee_limit"), groups = groups, choose = choose, select_reward = sel,
  free_draw = (function()
    local ts, t = load("time", "time_scheme"), {}
    for id, r in pairs(load("draw", "limit_time_free_draw")) do
      t[id] = {FreeCount = r.FreeCount, DailyRefresh = r.DailyRefresh, Start = ts[r.StartTime] and ts[r.StartTime].Abroad,
        End = ts[r.EndTime] and ts[r.EndTime].Abroad}
    end
    return t
  end)(),
}
local f = assert(io.open(OUT, "w")) f:write(enc(out)) f:close()
