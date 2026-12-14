# Extract the client's per-unit NPC kind (common_define NPC_KIND: 1 ROLE, 2 MONSTER, 3 ELITE, 4 BOSS, 5 TRAP = the game's "mechanism", 6 OBSTRUCT, 7 SCENE_COMMON ...) into gate/data/npc_kinds.json.
#
# Source: the luaconfig table XLS/fight_debug/monster.lua (`[unit id] = {Kind, Tag, monster_id, monster_name}`), 373 units; most scene machines (XLS/unit/MachineGroup) are in it with Kind 5 (Tag 机关 = mechanism).
# A unit missing from it has an unknown kind (the fight server logs the unknown friendly NPCs it sees). Run it with tools/gamedata/build.py
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sidestory as g     # noqa: E402

OUT = os.path.join(g.ROOT, 'gate', 'data', 'npc_kinds.json')


def main():
    table = g.configtree.load_table('XLS/fight_debug/monster.lua')
    kinds = {int(i): int(row['Kind']) for i, row in table.items() if 'Kind' in row}
    doc = {'_comment': 'NPC_KIND per unit id (tools/gamedata/builders/npc_kinds.py, XLS/fight_debug/monster.lua): 1 ROLE, 2 MONSTER, 3 ELITE, 4 BOSS, 5 TRAP (mechanism), 6 OBSTRUCT, 7 SCENE_COMMON. '
                     'Achievement cond 1078 (Param[1] = 5) counts enemies killed by an NPC of kind 5.',
           'kinds': {str(k): kinds[k] for k in sorted(kinds)}}
    with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(doc, f, ensure_ascii=False, indent=0)
    from collections import Counter
    print('wrote', OUT, len(kinds), 'units', dict(Counter(kinds.values())))


if __name__ == '__main__':
    main()
