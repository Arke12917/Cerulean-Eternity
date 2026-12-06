-- Loads two chunks of the game and compares, deeply, the values they return. Used for the data tables of the luaconfig pack.
-- A chunk may call the game's language manager while it loads, so a stand-in answers every call of it with a text made of the call itself.
-- Prints EQUAL, or DIFF and the first place that differs, or LOAD FAIL.
-- Loads two chunks and compares the values they return, deeply.
local function run(path)
  local lm = setmetatable({}, {__index = function(_, name) return function(_, ...) return name .. ":" .. table.concat({...}, ",") end end})
  local f, e = loadfile(path, "b", setmetatable({LanguageMgr = lm}, {__index = _G}))
  if not f then return nil, e end
  return pcall(f)
end
local seen = {}
local function eq(x, y, p)
  if type(x) ~= type(y) then return false, p .. " type" end
  if type(x) ~= "table" then
    if x ~= y and not (x ~= x and y ~= y) then return false, p .. " value " .. tostring(x) .. " vs " .. tostring(y) end
    return true
  end
  if x == y then return true end
  for k, v in pairs(x) do local ok, w = eq(v, y[k], p .. "." .. tostring(k)); if not ok then return false, w end end
  for k in pairs(y) do if x[k] == nil then return false, p .. " extra " .. tostring(k) end end
  return true
end
local ok1, x = run(arg[1]); local ok2, y = run(arg[2])
if not ok1 or not ok2 then print("LOAD FAIL", ok1, ok2, tostring(x), tostring(y)); os.exit(0) end
local ok, why = eq(x, y, "root")
print(ok and "EQUAL" or ("DIFF " .. tostring(why)))
