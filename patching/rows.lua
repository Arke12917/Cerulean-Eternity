-- Prints the rows of a table chunk of the game, sorted: the key, a tab, then the value (a list of texts is joined by commas).
-- Used for the two asset index tables (patching/asset_index.py). The chunk is run with no library but the standard one.
local f = assert(loadfile(arg[1], "b"))
local t = f()
local out = {}
for k, v in pairs(t) do
  if type(v) == "table" then
    local c = {}
    for _, x in ipairs(v) do c[#c + 1] = x end
    out[#out + 1] = k .. "\t" .. table.concat(c, ",")
  else
    out[#out + 1] = k .. "\t" .. tostring(v)
  end
end
table.sort(out)
io.write(table.concat(out, "\n"), "\n")
