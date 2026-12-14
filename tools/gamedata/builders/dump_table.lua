-- Runs one config chunk (Lua text or bytecode) and prints its table as JSON on stdout.
-- Every table is written as a JSON object keyed by the Lua key as a string, even a list, so the reader sees the same shape for all of them.
-- usage: lua5.4 dump_table.lua <chunk file>
local path = arg[1]

-- Stands in for any game global a chunk reaches for: it can be indexed and called, and gives back its own name.
local function stand_in(name)
  return setmetatable({}, {
    __index = function(_, key) return stand_in(name .. "." .. tostring(key)) end,
    __call = function(_, _, key) return tostring(key) end,
    __tostring = function() return name end,
  })
end
-- The game's language manager: a text key gives the key itself, so the table holds the key and not a translation.
LanguageMgr = setmetatable({}, {__index = function() return function(_, key) return tostring(key) end end})
setmetatable(_G, {__index = function(_, key) return stand_in(tostring(key)) end})

-- How a control character is written in a JSON string.
local escapes = {['"'] = '\\"', ['\\'] = '\\\\', ['\n'] = '\\n', ['\r'] = '\\r', ['\t'] = '\\t'}

-- The JSON string for `text`; a control character is escaped and a byte that is not text is written as \u00XX.
local function quote(text)
  text = text:gsub('[%c"\\]', function(char) return escapes[char] or string.format("\\u%04x", char:byte()) end)
  return '"' .. text .. '"'
end

-- The keys of the table `source` in a fixed order: numbers first, then everything else by its text.
local function sorted_keys(source)
  local keys = {}
  for key in pairs(source) do keys[#keys + 1] = key end
  table.sort(keys, function(a, b)
    if type(a) == type(b) and type(a) ~= "boolean" then return a < b end
    return tostring(a) < tostring(b)
  end)
  return keys
end

-- Appends the JSON of `value` to the list `out`; a table nested deeper than `depth` levels is cut off.
local function encode(value, out, depth)
  local kind = type(value)
  if kind == "boolean" then
    out[#out + 1] = tostring(value)
  elseif kind == "number" then
    if math.type(value) == "integer" then
      out[#out + 1] = tostring(value)
    elseif value ~= value or value == math.huge or value == -math.huge then
      out[#out + 1] = "null"
    else
      out[#out + 1] = string.format("%.14g", value)
    end
  elseif kind == "string" then
    out[#out + 1] = quote(value)
  elseif kind == "table" and depth < 40 then
    out[#out + 1] = "{"
    local first = true
    for _, key in ipairs(sorted_keys(value)) do
      if not first then out[#out + 1] = "," end
      first = false
      out[#out + 1] = quote(tostring(key)) .. ":"
      encode(value[key], out, depth + 1)
    end
    out[#out + 1] = "}"
  else
    out[#out + 1] = "null"
  end
end

local handle = assert(io.open(path, "rb"))
local source = handle:read("a")
handle:close()
local chunk = assert(load(source, "=" .. path, "bt"))
local result = chunk()
local out = {}
encode(result, out, 0)
io.write(table.concat(out))
