# How a room of a fight is finished: the declared finish conditions and what finishing does.

from typing import TYPE_CHECKING
from features.fight_rooms import data as fight_rooms
from features.chapter_nodes import data as chapter_nodes
import state_store
from features.battle_pass import rules as battle_pass_rules

if TYPE_CHECKING:
    from features.chapter_nodes.data import ChapterExits


# The room finish behaviour of the scene state.
class RoomFinish:
    # The finish conditions of the current room and whether each is met, built again when the room changes.
    # A room already cleared, or one with none declared, has no conditions.
    def _get_room_finish_conditions(self) -> dict:
        room_key = (self._fight.current_floor_id, self._fight.current_room_num)
        if room_key != self._finish_cond_room_key:
            self._finish_cond_room_key = room_key
            room_data = fight_rooms.MAP_CONNECT.get(self._fight.current_floor_id, {}).get(self._fight.current_room_num)
            room_logic_num = room_data["logic_num"] if room_data else None
            already_passed = room_key in self._fight._cleared_rooms
            if room_logic_num is not None and not already_passed:
                declared = fight_rooms.FINISH_CONDITIONS.get(room_logic_num, {})
                self._room_finish_conditions = {
                    int(cond_type): {"parameter": parameter, "state": False}
                    for cond_type, parameter in declared.items()
                }
            else:
                self._room_finish_conditions = {}
        return self._room_finish_conditions

    # Counts the room's monsters toward the kill tasks of the battle pass, when the room's wave is cleared.
    def _credit_room_monsters(self) -> None:
        room_data = fight_rooms.MAP_CONNECT.get(self._fight.current_floor_id, {}).get(self._fight.current_room_num)
        total = fight_rooms.MONSTER_TOTALS.get(room_data["logic_num"]) if room_data else None
        gs = self._fight._gate_session()
        if total and gs is not None:
            try:
                gs.battle_pass.count(battle_pass_rules.COND_KILL_MONSTER, total)
                self._fight.log(f"[fs] room {self._fight.current_room_num} cleared: {total} monsters counted toward the pass kill tasks")
            except Exception as e:
                self._fight.log(f"[fs] kill credit failed: {e}")

    # Records that a finish event happened (`condition_type`, with `val` when it has one) and finishes the room when all are met.
    def _finish_event(self, condition_type: int, val=None) -> None:
        conditions = self._get_room_finish_conditions()
        cond = conditions.get(condition_type)
        if not cond or cond["state"]:
            return
        matched = False
        if condition_type == fight_rooms.FINISH_GAIN_ITEM:
            matched = val is not None and val == cond["parameter"].get("ItemId")
        elif condition_type == fight_rooms.FINISH_KILL_ALL:
            matched = True
        elif condition_type == fight_rooms.FINISH_TIME_OUT:
            matched = True
        elif condition_type == fight_rooms.FINISH_USE_NPC:
            matched = val is not None and val == cond["parameter"].get("NpcId")
        elif condition_type == fight_rooms.FINISH_STORY_END:
            matched = val is not None and val == cond["parameter"].get("StoryId")
        elif condition_type == fight_rooms.FINISH_ENTER_ROOM:
            matched = True
        elif condition_type == fight_rooms.FINISH_TIMELINE_END:
            parameter = cond["parameter"]
            matched = val is not None and (val == parameter.get("TimeLineId")
                                            or val == parameter.get("TimelineName"))
        elif condition_type == fight_rooms.FINISH_STORY_BEGIN:
            matched = val is not None and val == cond["parameter"].get("StoryId")
        if matched:
            cond["state"] = True
        if cond["state"] and self._check_finish_condition(conditions):
            self._on_derived_room_finished()

    # Whether `conditions` is not empty and every condition in it is met.
    @staticmethod
    def _check_finish_condition(conditions) -> bool:
        if not conditions:
            return False
        return all(c["state"] for c in conditions.values())

    # Handles the room whose declared finish conditions are all met: a chapter 2 or 3 node is settled, any other room is cleared.
    # A node that exits through a door is not settled here, the door crossing settles it.
    def _on_derived_room_finished(self) -> None:
        room_data = fight_rooms.MAP_CONNECT.get(self._fight.current_floor_id, {}).get(self._fight.current_room_num)
        room_logic_num = room_data["logic_num"] if room_data else None
        if self._fight._ch2_node_id:
            self._settle_derived_chapter_exit("ch2", chapter_nodes.CHAPTER2, self._fight.node_exits._handle_ch2_node_exit, room_logic_num)
            return
        if self._fight._ch3_node_id:
            self._settle_derived_chapter_exit("ch3", chapter_nodes.CHAPTER3, self._fight.node_exits._handle_ch3_node_exit, room_logic_num)
            return
        self._finish_derived_plain_room(room_logic_num)

    # Settles the node of a chapter 2 or 3 run that ends in the finished room, unless it exits through a door.
    # `chapter` is "ch2" or "ch3", `chapter_data` its node tables and `handler` the chapter's node exit handling.
    # `room_logic_num` is the finished room.
    def _settle_derived_chapter_exit(self, chapter, chapter_data: "ChapterExits", handler, room_logic_num) -> None:
        match = chapter_data.last_room_to_node.get(room_logic_num)
        self._fight.log(f"[fs] DERIVED tracker ({chapter.upper()}): room (floor={self._fight.current_floor_id}, "
                 f"room_num={self._fight.current_room_num}, logic_num={room_logic_num}) "
                 f"satisfied all declared conditions. {chapter} exit match={match}")
        if match and self._fight.account_id:
            node_id, tag = match
            if node_id in chapter_nodes.NODE_SETTLE_ON_TP_NODE_IDS:
                self._fight.log(f"[fs] DERIVED tracker ({chapter.upper()}): node {node_id} ({tag}) "
                         f"has a real TpDir -- NOT settling here")
                return
            try:
                handler({"node_id": node_id, "tag": tag})
            except Exception as e:
                self._fight.log(f"[fs] DERIVED-tracker {chapter} node-exit failed for "
                         f"node {node_id} ({tag}): {e}")

    # Clears the finished room of a run with no chapter 2 or 3 node and settles the chapter 1 node that ends in it.
    # The log says whether the node match agrees with the older exit tables. A node that exits through a door waits for the door.
    def _finish_derived_plain_room(self, room_logic_num) -> None:
        node_match = chapter_nodes.LAST_ROOM_ID_TO_NODE.get(room_logic_num)
        fight_end_entry = chapter_nodes.NODE_EXIT_ON_FIGHT_END.get((self._fight.current_floor_id, self._fight.current_room_num))
        by_room_entries = [
            v for (fid, rnum, _src_dir), v in chapter_nodes.NODE_EXIT_BY_ROOM.items()
            if fid == self._fight.current_floor_id and rnum == self._fight.current_room_num
        ]
        hardcoded_entry = fight_end_entry or (by_room_entries[0] if by_room_entries else None)
        self._fight.log(f"[fs] DERIVED room-finish-condition tracker: room "
                 f"(floor={self._fight.current_floor_id}, room_num={self._fight.current_room_num}, "
                 f"logic_num={room_logic_num}) satisfied all declared conditions. "
                 f"LAST_ROOM_ID_TO_NODE match={node_match}, existing hardcoded entry "
                 f"(either table)={hardcoded_entry} "
                 f"({'AGREE' if bool(node_match) == bool(hardcoded_entry) else 'MISMATCH -- investigate'})")
        if self._fight.current_floor_id is not None and self._fight.current_room_num is not None and self._fight.account_id:
            self._fight._cleared_rooms.add((self._fight.current_floor_id, self._fight.current_room_num))
            state_store.mark_room_cleared(
                self._fight.account_id, self._fight.current_floor_id, self._fight.current_room_num)
            self._fight.run_audit._audit("room_cleared")
        if node_match and self._fight.account_id:
            node_id, tag = node_match
            if node_id in chapter_nodes.NODE_SETTLE_ON_TP_NODE_IDS:
                self._fight.log(f"[fs] DERIVED tracker: room finish satisfied for "
                         f"node {node_id} ({tag}), but it exits via a TpDir "
                         f"walk -- NOT settling here; the judge_tp crossing "
                         f"out of its LastRoom will")
                return
            try:
                self._fight.node_exits._handle_node_exit_bookkeeping(
                    {"node_id": node_id, "tag": tag, "via": "derived-tracker"})
            except Exception as e:
                self._fight.log(f"[fs] DERIVED-tracker-driven node-exit bookkeeping "
                         f"failed for node {node_id} ({tag}) (harmless if the "
                         f"old hardcoded path still covers this room): {e}")
