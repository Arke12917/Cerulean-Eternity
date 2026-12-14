# Extract the client's bag capacities (item.award_type: AwardType, IdBegin..IdEnd, MaxGrid) into gate/data/bag_capacity.json.
#
# MaxGrid is the number of grids (distinct stacks / instances) a bag holds: items 200 (ids 1000-500000), equipment / weapons 2000 (ids 2001001-2099999), ... Types with no id range (IdBegin 0) are not
# addressed by item id and are skipped. A grant that would need more grids than the bag has goes out as the "Insufficient Warehouse Space" mail instead (gate/mail.py, gate/bag_capacity.py).
# Run it with tools/gamedata/build.py
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sidestory as g     # noqa: E402

OUT = os.path.join(g.ROOT, 'gate', 'data', 'bag_capacity.json')


def main():
    table = g.configtree.load_table('XLS/item/award_type.lua')
    rows = []
    for key in sorted(table):
        row = table[key]
        if row['IdEnd'] > 0:
            rows.append({'award_type': row['AwardType'], 'id_begin': row['IdBegin'], 'id_end': row['IdEnd'], 'max_grid': row['MaxGrid']})
    doc = {'_comment': 'Bag capacity per award type (tools/gamedata/builders/bag_capacity.py, item.award_type): an item id inside [id_begin, id_end] lives in that bag, which holds max_grid grids.', 'types': rows}
    with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(doc, f, indent=1)
    print('wrote', OUT, rows)


if __name__ == '__main__':
    main()
