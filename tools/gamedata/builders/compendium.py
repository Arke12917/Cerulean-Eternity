# Generate gate/data/compendium.json (the chapter Collection menu = "compendium") from the client's own luaconfig.   Run it with tools/gamedata/build.py
# collections          chapter.collection rows: chapter id -> its collection item ids (item.item, Type 18) -- what the menu lists
# battle_to_collection battle item (battle.battle_item, the in-fight "document" a collectible NPC drops) -> its menu entry. The two rows describe the same book: identical WorldDesc + Icon
#                      (e.g. battle item 560101 / item 900101 are both "<The Complete Language>"; the Name text key can differ, 560102 / 900102); no explicit link field exists in the config, so this is the data-derived pairing
# fixed_drop_items     npc.functional_npc rows of Type 2 (FIXED_DROP): npc id -> the battle item it drops. Arg[1] is either a battle item id or a drop id (drop.drop_layer_base ItemId)
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sidestory as g   # noqa: E402

d = tempfile.mkdtemp()
for k, v in {'bi': 'XLS/battle/battle_item.lua', 'it': 'XLS/item/item.lua', 'c': 'XLS/chapter/collection.lua', 'f': 'XLS/npc/functional_npc.lua', 'dl': 'XLS/drop/drop_layer_base.lua'}.items():
    open(f'{d}/{k}.lua', 'wb').write(g.cfg_chunk(v))
open(d + '/r.lua', 'w').write('''LanguageMgr=setmetatable({},{__index=function() return function(_,n) return "T:"..tostring(n) end end})
local bi=dofile("%s/bi.lua") local it=dofile("%s/it.lua") local c=dofile("%s/c.lua") local f=dofile("%s/f.lua") local dl=dofile("%s/dl.lua")
local by={}
for id,b in pairs(bi) do local k=tostring(b.WorldDesc).."|"..tostring(b.Icon) by[k]=by[k] or {} table.insert(by[k],id) end
for _,ch in pairs(c) do local ids={} for _,cid in pairs(ch.CollectionIds) do ids[#ids+1]=cid end table.sort(ids) print("COL|"..ch.Id.."|"..table.concat(ids,",")) end
for _,ch in pairs(c) do for _,cid in pairs(ch.CollectionIds) do local x=it[cid] local k=tostring(x.WorldDesc).."|"..tostring(x.Icon) local m=by[k] or {} table.sort(m) if #m>0 then print("MAP|"..m[1].."|"..cid.."|"..#m) end end end
for id,n in pairs(f) do if n.Type==2 and n.Arg and n.Arg[1] and tonumber(n.Arg[1]) and tonumber(n.Arg[1])~=0 then local a=tonumber(n.Arg[1]) local item=a if dl[a] then item=dl[a].ItemId end print("FIX|"..id.."|"..tostring(item).."|"..(dl[a] and "drop" or "item")) end end
''' % (d, d, d, d, d))
out = subprocess.run(['lua5.4', d + '/r.lua'], capture_output=True, text=True)
assert out.returncode == 0, out.stderr
cols, mp, fx = {}, {}, {}
for l in out.stdout.splitlines():
    p = l.split('|')
    if p[0] == 'COL':
        cols[int(p[1])] = [int(x) for x in p[2].split(',') if x]
    elif p[0] == 'MAP':
        assert int(p[3]) == 1, ('ambiguous pairing', l)
        mp[int(p[1])] = int(p[2])
    elif p[0] == 'FIX':
        fx[int(p[1])] = int(p[2])
res = {'collections': {str(k): v for k, v in sorted(cols.items())}, 'battle_to_collection': {str(k): v for k, v in sorted(mp.items())},
       'fixed_drop_items': {str(k): v for k, v in sorted(fx.items())}}
path = os.path.join(g.ROOT, 'gate', 'data', 'compendium.json')
json.dump(res, open(path, 'w', encoding='utf-8'), indent=1, sort_keys=True)
print('collections', sum(len(v) for v in cols.values()), 'pairings', len(mp), 'fixed-drop npcs', len(fx))
print(out.stdout.count('|drop'), 'drop-resolved');print('300122 ->', fx.get(300122), '-> menu entry', mp.get(fx.get(300122)))
