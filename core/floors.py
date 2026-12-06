# Where a floor stands in a chapter's order of floors, and the message that moves the hero between rooms.


# The 1-based place of the floor `floor_id` in `floor_order`, 1 when it is not in it.
# The maze scene swap needs a number even for a floor outside the chapter, and 1 is what the game takes then.
def floor_index(floor_order: list, floor_id: int) -> int:
    return floor_order.index(floor_id) + 1 if floor_id in floor_order else 1


# The message that tells the game the hero went through a door: the room left, and the direction of the door taken.
# `tower_id` is the tower of the chapter, `floor_idx` and `room_num` place the room, and `src_tp_dir` is the door's direction.
def tp_room_body(tower_id: int, floor_idx: int, room_num: int, src_tp_dir: int) -> dict:
    return {"tower_id": tower_id, "floor_idx": floor_idx, "room_num": room_num, "src_tp_dir": src_tp_dir}
