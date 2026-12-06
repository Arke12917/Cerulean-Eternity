# The character tutorial fights and how many floors each has.

import gamedata

_CONFIG = gamedata.table("buddy_teach_cfg")    # tutorial -> (fight, (map, room) per floor, entrance, character)
# Tutorial -> how many floors it has, which the tutorial list counts progress against.
FLOOR_COUNTS = gamedata.table("buddy_teach_points")
# Tutorial -> its fight: one single-room floor per lesson, and the character it teaches (None for the general one).
STAGES = {tutorial: dict(tower_id=fight, fight_id=fight, floors=[map_id for map_id, _room in floors],
                         room_ids=[room for _map, room in floors], floor_id=floors[0][0], room_num=1,
                         room_id=floors[0][1], cur_tp_dir=direction, buddy_id=character)
          for tutorial, (fight, floors, direction, character) in _CONFIG.items()}
ACTIVITY_TYPE_SHOWN = 2    # the "activate_type" the tutorial screen shows each tutorial with
