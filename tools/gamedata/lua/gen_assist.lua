-- Dumps the assist-buddy pool settings (helpfight.help_fight_push / element_push) and every buddy's element to gate/data/assist_pool.json.
-- Run by tools/gamedata/build.py over the folder clientconfig.py wrote:   lua5.4 gen_assist.lua <dir> <out.json>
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

local hp = xls("helpfight/help_fight_push")[1]
local ep = xls("helpfight/element_push")
local buddy = xls("buddy/buddy")
local pushable = {}
for _, id in ipairs(keys(ep)) do if ep[id].IsPush then pushable[#pushable + 1] = id end end
local el = {}
for _, id in ipairs(keys(buddy)) do
  local r = buddy[id]
  if type(id) == "number" and r.Element then el[tostring(id)] = r.Element end
end
-- helpfight.buddy_correction: the caps a borrowed support character is held to, by the BORROWER's Seer level (MinLevel..MaxLevel)
local bc = xls("helpfight/buddy_correction")
local correction = {}
for _, id in ipairs(keys(bc)) do
  local r = bc[id]
  correction[#correction + 1] = {min_level = r.MinLevel, max_level = r.MaxLevel, buddy_level = r.BuddyLevel, buddy_break = r.BuddyBreakLevel,
    equip_level = r.EquipLevel, equip_break = r.EquipBreakLevel}
end
-- buddy.buddy_skill_level[skill_id][lv].NeedBreak: the character break a skill level needs (array indexed by Lv; 0 = no requirement)
local sl = xls("buddy/buddy_skill_level")
local need_break = {}
for _, sid in ipairs(keys(sl)) do
  local rows, arr = sl[sid], {}
  for _, lv in ipairs(keys(rows)) do if type(lv) == "number" then arr[lv] = rows[lv].NeedBreak or 0 end end
  need_break[tostring(sid)] = arr
end
-- chapter.chapter_point rows that allow a support character (IsAssistBuddy)
local cp = xls("chapter/chapter_point")
local points = {}
for _, id in ipairs(keys(cp)) do if type(cp[id]) == "table" and cp[id].IsAssistBuddy then points[#points + 1] = id end end
local f = assert(io.open(OUT, "w"))
f:write(enc({push_number = hp.PushNumber, friend_number = hp.FriendNumber, refresh_cd = hp.RefreshCD, stranger_help_cnt = hp.StrangerHelpCnt,
  friend_point_limit = hp.FriendPointLimit, friend_help_award = hp.FriendHelpAward, stranger_help_award = hp.StrangerHelpAward, elements = pushable, buddy_element = el, correction = correction, skill_need_break = need_break,
  assist_points = points}) .. string.char(10))
f:close()
print("elements", #pushable)
