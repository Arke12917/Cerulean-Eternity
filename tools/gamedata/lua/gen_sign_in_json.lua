-- Prints the monthly sign-in rewards as JSON {"months": {"1": [[day, item_id, num], ...]}}.
-- usage: lua5.4 gen_sign_in_json.lua <config dir>   (reads XLS/sign_in/sign_in.lua and XLS/award/award.lua)
LanguageMgr = {get_text = function() return "" end}
local sign = dofile(arg[1] .. "/XLS/sign_in/sign_in.lua")
local award = dofile(arg[1] .. "/XLS/award/award.lua")
local out = {}
local months = {}
for m in pairs(sign) do months[#months + 1] = m end
table.sort(months)
for _, m in ipairs(months) do
  local rows = {}
  local list = sign[m]
  table.sort(list, function(a, b) return a.MonthSignDay < b.MonthSignDay end)
  for _, row in ipairs(list) do
    local a = award[row.AwardId]
    assert(a, "no award " .. tostring(row.AwardId))
    assert(row.Month == m)
    rows[#rows + 1] = string.format("[%d,%d,%d]", row.MonthSignDay, a.ItemId, a.Num)
  end
  out[#out + 1] = string.format('"%d":[%s]', m, table.concat(rows, ","))
end
print('{"months":{' .. table.concat(out, ",") .. "}}")
