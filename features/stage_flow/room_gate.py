# Entering a stage's room on the game server: the start room, the battle squad and the pass to the fight server.

import json
from typing import Callable, NamedTuple

import account_store
import clock
from features.new_player_intro import prologue
from features.story_data import storychap
from core.connection import Connection
from core.router import Request, Router
from core.results import OK
from features.stage_flow import room_rules
from features.story_run.history import RunHistory
from features.story_run.state import CurrentRun


# What entering a room needs from the rest of the server.
# Stage rooms are (stage table, start) pairs for stages outside the chapters, tried in order.
# A start takes (stage, row) and gives the StartRoom; None means the row's one room.
class RoomServices(NamedTuple):
    stage_rooms: Callable     # () -> the (stage table, start) pairs
    retry_room: Callable      # (chapter 2 stage) -> a retry's special starting room, or None
    team_body: Callable       # (hero) -> the battle squad message for the squad being played
    fight_address: Callable   # () -> the fight server's address the game connects to


# One player's room entries.
class RoomEntry:
    # `player` is the connection, `run` what it is playing and `history` the chapter runs and story tables.
    # `ch1_first` is the chapter 1 stage used if none is being played.
    def __init__(self, player: Connection, run: CurrentRun, history: RunHistory, ch1_first: int,
                 services: RoomServices) -> None:
        self._player = player          # the connection these belong to
        self._run = run                # the run being played
        self._history = history        # the chapter runs and story tables
        self._ch1_first = ch1_first    # chapter 1's first stage
        self._services = services      # the rest of the server

    # Tells `router` which message enters a room.
    def register(self, router: Router) -> None:
        router.add("c2gs_enter_room", self._on_enter)

    # Where the run being played starts. `floor_number` and `room_num` are the game's own.
    def _start_room(self, floor_number, room_num) -> room_rules.StartRoom:
        run = self._run
        if run.point_id == prologue.POINT_ID:
            return room_rules.StartRoom(*prologue.start_room(run.trial_floor or 1))
        if run.side_active and run.node_id in storychap.NODES:
            node = storychap.NODES[run.node_id]
            return room_rules.StartRoom(storychap.floor_of_node(node)["map_id"], storychap.first_room_num(node))
        for table, start in self._services.stage_rooms():
            if run.point_id in table:
                row = table[run.point_id]
                return start(run.point_id, row) if start else room_rules.single(row)
        return self._chapter_room(floor_number, room_num)

    # Where a chapter run starts.
    def _chapter_room(self, floor_number, room_num) -> room_rules.StartRoom:
        run, tables = self._run, self._history.tables
        if run.ch2_active:
            retry = None
            if run.ch2_retry_stage == run.node_id:
                retry = self._services.retry_room(run.node_id)
                run.ch2_retry_stage = None
            return room_rules.chapter2(tables.ch2, run.node_id, room_num, retry,
                                       lambda: self._history.last_position("ch2"))
        if run.ch3_active:
            return room_rules.chapter3(tables.ch3, run.node_id, room_num)
        row = tables.ch1.nodes.get(run.node_id) or tables.ch1.nodes[self._ch1_first]
        return room_rules.chapter1(tables.ch1, row, floor_number, room_num)

    # Sends the battle squad before the game loads the room, so it is there in time.
    # Without a squad, or if it fails, the fight server sends it. Returns whether it was sent.
    def _push_team(self, hero: int) -> bool:
        if not (self._run.team and self._run.team.get("buddys")):
            self._player.log("[gate] c2gs_enter_room: no fight_team on session -- leaving gs2c_create_battle_team "
                             "to the fight server")
            return False
        try:
            body = self._services.team_body(hero)
            self._player.push("gs2c_create_battle_team", body)
            self._player.log(f"[gate] pushed gs2c_create_battle_team pre-preload ({len(body['hero_list'])} "
                             f"hero(es), main_pos={body['main_pos']})")
            return True
        except Exception as error:
            self._player.log(f"[gate] pre-preload create_battle_team push failed: {error} -- fight server will "
                             "push it (race window remains)")
            return False

    # What the fight server needs to know about the run, read from the pass.
    def _pass_state(self, start: room_rules.StartRoom, team_pushed: bool) -> dict:
        run = self._run
        return {"map_id": start.map_id, "room_num": start.room_num, "point_id": run.point_id,
                "infinite_floor_idx": start.endless_floor, "infinite_cum_time": start.endless_time,
                "buddy_teach_floor_idx": start.tutorial_floor, "curse_ring_floor_idx": start.tome_floor,
                "story_point_id": run.trial_point_id, "story_floor_num": run.trial_floor, "team_pushed": team_pushed,
                "ch2_node_id": run.node_id if run.ch2_active else None,
                "ch3_node_id": run.node_id if run.ch3_active else None,
                "sc_node_id": run.node_id if run.side_active else None, "is_continue": run.continuing,
                "redirect_hazard_room_id": self._history.skipped_room}

    # The squad as the pass holds it, or nothing if there is none or it cannot be written.
    def _squad_text(self) -> str:
        if not self._run.team:
            return ""
        try:
            return room_rules.encoded(json.dumps(self._run.team))
        except Exception as error:
            self._player.log(f"[gate] couldn't encode fight_team into fs_token: {error}")
            return ""

    # Answers a room entry with the pass to the fight server. The continue and skipped room notes are used once.
    def _on_enter(self, request: Request) -> None:
        body, account_id = request.body, self._player.account_id
        hero = account_store.get_store().get(account_id).hero_entity_id()
        seed = room_rules.random_seed(account_id, body.get("room_num"))
        start = self._start_room(body.get("floor_idx"), body.get("room_num"))
        state = self._pass_state(start, self._push_team(hero))
        self._run.continuing = False
        self._history.skipped_room = None
        squad = self._squad_text()
        token = room_rules.token(hero, account_id, squad, state, clock.time())
        address = self._services.fight_address()
        self._player.log(f"[gate] c2gs_enter_room tower_id={body.get('tower_id')} floor_idx={body.get('floor_idx')} "
                         f"room_num={body.get('room_num')} -> fs_addr={address} hero_uuid={hero} "
                         f"fight_team={'yes' if squad else 'no (fallback default)'} start_map_id={start.map_id} "
                         f"start_room_num={start.room_num}")
        self._player.reply(request, {"errcode": OK, "hero_uuid": hero, "random_seed": seed, "fs_addr": address,
                                     "fs_token": token})
