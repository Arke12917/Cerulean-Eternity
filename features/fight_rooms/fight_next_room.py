# The room change request of a fight: the game asks to go to another room and the fight follows.

import hashlib

from features.story_data import chapter1 as story_ch1, chapter2 as story_ch2, chapter3 as story_ch3
from features.fight_rooms import data as fight_rooms
from features.tome_of_fate import data as tome_data
from features.character_tutorial import data as tutorial_data
from features.tome_of_fate import cards as tome_cards
from core.router import Request


# The room change behaviour of the door calls.
class NextRoom:
    # Answers the game's request to go to another room, by a door or by the map panel: updates the room the fight tracks.
    # The answer carries the hero and a seed of the room and direction, so a repeat gives the same rooms.
    def _on_tp_next_room(self, request: Request) -> None:
        proto_name = request.name
        body = request.body
        by_map = proto_name.endswith("_by_map")
        random_seed = self._room_seed(body)
        self._fight.log(f"[fs] {proto_name} tower_id={body.get('tower_id')} "
                 f"floor_idx={body.get('floor_idx')} room_num={body.get('room_num')} "
                 f"tp_dir={body.get('tp_dir')} tp_type={body.get('tp_type')}"
                 + (" (map-panel warp)" if by_map else ""))
        machine = self._fight.stage_machine._ss_machine()
        if machine is not None:
            machine.on_tp_next_room(body, by_map=by_map)
        elif by_map:
            self._follow_map_warp(proto_name, body)
        elif self._fight.current_point_id in tutorial_data.STAGES:
            self._follow_tutorial_floor(body)
        elif self._fight.current_point_id in tome_data.STAGES:
            self._follow_curse_ring_card(body)
        elif self._fight.current_point_id is None:
            self._follow_main_story_floor(body)
            self._fight.squad._adopt_repicked_team(body, proto_name)
        if machine is not None and not by_map:
            self._fight.squad._adopt_repicked_team(body, proto_name)
        if request.session_id is not None:
            self._fight.send_reply(proto_name, request.session_id, {
                                "errcode": 0,
                                "hero_uuid": self._fight.hero_uuid or 1,
                                "random_seed": random_seed,
                            }, request.proto_id)

    # The seed the answer carries: made from the account, the room and the direction, so asking again gives the same rooms.
    # `body` is the request.
    def _room_seed(self, body: dict) -> int:
        return int(hashlib.md5(
            f"{self._fight.account_id}:{body.get('room_num')}:{body.get('tp_dir')}".encode()
        ).hexdigest()[:8], 16) & 0x7FFFFFFF

    # The floors of the chapter being played in order: the node's chapter 3 or 2 floors, else the chapter 1 floors.
    def _floor_order(self) -> list:
        return (story_ch3.STORY.floor_order if self._fight._ch3_node_id
                else story_ch2.STORY.floor_order if self._fight._ch2_node_id
                else story_ch1.FLOOR_ORDER)

    # Starts tracking a room: the floor and room, nothing created or revealed, no wave killed, the fight ended if cleared.
    def _track_room(self, floor_id: int, room_num: int) -> None:
        self._fight.current_floor_id = floor_id
        self._fight.current_room_num = room_num
        self._fight._tp_points_created = set()
        self._fight._tp_points_to_reveal = []
        self._fight.wave_kill_count = 0
        self._fight.fight_end_seen = (
            (floor_id, room_num) in self._fight._cleared_rooms)

    # Follows a warp from the map panel: the floor by its place in the chapter order, else the floor the hero is on, and the room.
    # `proto_name` names the request for the log and `body` is the request.
    def _follow_map_warp(self, proto_name: str, body: dict) -> None:
        floor_idx = body.get("floor_idx")
        room_num = body.get("room_num")
        floor_order = self._floor_order()
        if isinstance(floor_idx, int) and 1 <= floor_idx <= len(floor_order):
            target_floor = floor_order[floor_idx - 1]
        else:
            target_floor = self._fight.current_floor_id
        if target_floor is not None and room_num is not None:
            row = fight_rooms.MAP_CONNECT.get(target_floor, {}).get(room_num)
            self._track_room(target_floor, room_num)
            self._fight.log(f"[fs] {proto_name} -- map-panel warp to floor "
                     f"{target_floor} room_num={room_num} (room_id="
                     f"{row['logic_num'] if row else '?'}, "
                     f"fight_end_seen={self._fight.fight_end_seen}) -- tracking updated")

    # Follows the character tutorial to the floor the game asks for, at its first room; a floor out of range is not followed.
    # `body` is the request.
    def _follow_tutorial_floor(self, body: dict) -> None:
        tutorial = tutorial_data.STAGES[self._fight.current_point_id]
        floor_idx = body.get("floor_idx")
        if isinstance(floor_idx, int) and 1 <= floor_idx <= len(tutorial["floors"]):
            self._fight._buddy_teach_floor_idx = floor_idx
            self._fight.current_floor_id = tutorial["floors"][floor_idx - 1]
            self._fight.current_room_num = 1
            self._fight.fight_end_seen = False
            self._fight._tp_points_created = set()
            self._fight._tp_points_to_reveal = []
            self._fight.log(f"[fs] BUDDY_TEACH within-session floor advance -> "
                     f"floor {floor_idx} (map {self._fight.current_floor_id})")

    # Follows the choice of a card in the Tome of Fate: the card becomes the room, and its floor the one the room is on.
    # A room number of None or 0 stays as it is. `body` is the request.
    def _follow_curse_ring_card(self, body: dict) -> None:
        card_id = body.get("room_num")
        if card_id not in (None, 0):
            card_id = self._fight.tome._curse_ring_card_id(card_id)
        if card_id is not None:
            self._fight.current_room_num = card_id
            self._fight.wave_kill_count = 0
            self._fight.fight_end_seen = False
            info = tome_data.STAGES[self._fight.current_point_id]
            floor_idx = max(1, min(int(self._fight.tome._curse_ring_floor_idx or 1), len(info["floors"])))
            floor_room = info["floors"][floor_idx - 1]
            card = next((c for c in info["floor_cards"][floor_idx - 1]
                         if c["id"] == card_id), None)
            if card is not None:
                self._fight.current_floor_id = tome_cards.room_id(
                    self._fight.current_point_id, floor_idx, card, floor_room)
            self._fight.log(f"[fs] CURSE_RING card select -> room_num={card_id} "
                     f"(floor_idx={floor_idx}, room_id={self._fight.current_floor_id})")

    # Follows the main story to another floor when the game asks for one that is known and not the one the hero is on.
    # `body` is the request.
    def _follow_main_story_floor(self, body: dict) -> None:
        floor_idx = body.get("floor_idx")
        room_num = body.get("room_num")
        floor_order = self._floor_order()
        if isinstance(floor_idx, int) and 1 <= floor_idx <= len(floor_order):
            target_floor = floor_order[floor_idx - 1]
            known_floor = (target_floor in fight_rooms.MAP_CONNECT
                           or target_floor in story_ch1.NODE_TO_FLOOR
                           or target_floor in story_ch2.STORY.node_floors)
            if target_floor != self._fight.current_floor_id and known_floor:
                self._enter_other_floor(target_floor, floor_idx, room_num)

    # Moves to a room of another floor of the main story and shows that floor's task, which a failing push does not stop.
    # `floor_idx` is the floor's place in the chapter order, for the log.
    def _enter_other_floor(self, target_floor, floor_idx, room_num) -> None:
        row = fight_rooms.MAP_CONNECT.get(target_floor, {}).get(room_num)
        self._track_room(target_floor, room_num)
        self._fight.log(f"[fs] c2gs_tp_next_room -- main-story cross-floor "
                 f"advance to floor {target_floor} "
                 f"(floor_idx={floor_idx}, {'ch2' if self._fight._ch2_node_id else 'ch1'}) "
                 f"room_num={room_num} (room_id="
                 f"{row['logic_num'] if row else '?'}) -- session "
                 f"tracking updated")
        self._fight.battle_task_pending = False
        self._fight.battle_task_pending_since = None
        self._fight._battle_task_pending_guide_ids = set()
        try:
            self._fight.task_banner._push_battle_task()
        except Exception as e:
            self._fight.log(f"[fs] cross-floor battle_task push failed "
                     f"(advance still proceeds): {e}")
