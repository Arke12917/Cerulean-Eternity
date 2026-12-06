# The ring tower the game loads for a Tome of Fate run: its floors, card rooms and run summary.

from features.tome_of_fate import cards


# One room of a floor: not yet entered (status 0), with open exits, no locks and nothing random about its layout.
def _room(number: int, room_id: int) -> dict:
    return {"room_num": number, "room_id": room_id, "status": 0, "pack_custom_info": "", "pack_special_status": "",
            "random_room": False, "random_room_connect": [], "lock_list": [], "maze_room": False,
            "maze_room_connect": [], "room_tp_open": True}


# Each floor with its own room, numbered 0, and the room of every card that has a fight, numbered by position.
def floors(stage: int, info: dict) -> list:
    listed = []
    for floor, floor_room in enumerate(info["floors"], start=1):
        rooms = [_room(0, floor_room)]
        rooms += [_room(position, cards.room_id(stage, floor, card, floor_room))
                  for position, card in enumerate(info["floor_cards"][floor - 1], start=1) if cards.has_fight_room(card)]
        listed.append({"map_id": floor_room, "room_tbl": rooms, "status": 0, "floor_idx": floor, "preview_status": False})
    return listed


# The tower on floor `floor` (kept within the ring's floors), with the last finished run's summary `result`.
# `team` is the squad as the fight shows it and `leader` its leader's position when the summary has none.
def tower(stage: int, info: dict, tower_id: int, floor: int, tower_uuid: int, result: dict, team: list,
          leader: int) -> dict:
    floor = max(1, min(int(floor or 1), len(info["floors"])))
    body = {"tower_id": tower_id, "floor_list": floors(stage, info), "start_floor_idx": floor, "cur_floor_idx": floor,
            "cur_room_num": 0, "cur_tp_dir": info.get("cur_tp_dir", 0), "tower_uuid": tower_uuid, "node_id": 0}
    body["curse_tower_data"] = {
        "curse_point_data": {"week_get": 0, "week_get_limit": 0}, "fight_time": 0.0,
        "fight_round": result.get("fight_round", 0), "bless_data": [],
        "ability_count": int(result.get("ability_count", 0)), "buddy_list": team,
        "ornament_count": int(result.get("ornament_count", 0)), "bless_item_count": 0,
        "main_pos": result.get("main_pos") or leader}
    reward = result.get("reward_count")
    body["battle_exchange_item"] = [{"id": result["reward_item"], "count": reward}] if reward else []
    return body
