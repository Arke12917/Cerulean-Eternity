# The tower screens on the game server: the tower layout of whatever the player is playing.

from typing import Callable, NamedTuple, Optional

from features.story_data import sidestory
import state_store
from core.connection import Connection
from features.story_run import towers
from features.story_run.history import RunHistory
from features.story_run.state import CurrentRun


# What the tower screens need from the rest of the server.
# Routes are (stage table, builder) pairs for stages outside chapters 1 to 3, tried in order.
# A builder takes (stage, tower, the stage's row); None builds a single room from the row.
class TowerServices(NamedTuple):
    routes: Callable[[], list]    # () -> the routes
    retry_room: Callable    # (chapter 2 stage) -> the room a retry of it starts in, or None


# One player's tower screens.
class TowerScreens:
    # `player` is the connection, `run` what it is playing and `history` its saved chapter runs.
    def __init__(self, player: Connection, run: CurrentRun, history: RunHistory, services: TowerServices) -> None:
        self._player = player        # the connection this belongs to
        self._run = run              # the run being played
        self._history = history      # the saved chapter runs, and the story tables
        self._services = services    # the other kinds of stages

    # The tower layout of the stage being played, for the tower `tower_id`. Chapter 1 is the fallback.
    def build(self, tower_id: int) -> dict:
        if self._run.ch2_active:
            return self.chapter2(tower_id)
        if self._run.ch3_active:
            return self.chapter3(tower_id)
        stage = self._run.point_id
        for table, builder in self._services.routes():
            if stage in table:
                return builder(stage, tower_id, table[stage]) if builder else self.single(stage, tower_id,
                                                                                         table[stage])
        return self.chapter1(tower_id)

    # A single room stage's tower.
    def single(self, stage: int, tower_id: int, route: dict) -> dict:
        return towers.single_room(tower_id, route, self._player.uuid)

    # A side stage's own tower, or a single room for other stages that are not part of a chapter.
    def side_or_single(self, stage: int, tower_id: int, route: dict) -> dict:
        if route.get("sidestory"):
            return sidestory.tower_info(stage, tower_id, self._player.uuid or 1)
        return self.single(stage, tower_id, route)

    # The rooms cleared in a chapter: by the run's history, or else the saved rooms.
    def _cleared(self, scope: str) -> set:
        account_id = self._player.account_id
        found = self._history.cleared_rooms(scope) if account_id else None
        if found is not None:
            return found
        return state_store.get_cleared_room_keys(account_id) if account_id else set()

    # Chapter 1's door changes: by the run's history, or else the saved ones.
    def _door_changes(self) -> dict:
        account_id = self._player.account_id
        found = self._history.route_status("ch1") if account_id else None
        if found is not None:
            return found
        return state_store.get_route_status(account_id) if account_id else {}

    # The chapter 1 stage being played, or its first stage if none is.
    def _ch1_stage(self) -> int:
        nodes = self._history.tables.ch1.nodes
        return self._run.node_id if self._run.node_id in nodes else next(iter(self._history.tables.ch1_order))

    # Where the player stands: the history's resume position, if it is on the stage's floor or later.
    def _position(self, scope: str, start: tuple, resume: Optional[tuple]) -> tuple:
        floors = self._history.tables.chapter(scope).floors
        position = towers.resumed_position(floors, start, resume)
        if position != start:
            self._player.log(f"[gate] tower position ({scope}): resuming at floor {position[0]} room {position[1]} "
                             f"instead of floor {start[0]} room {start[1]} (stage {self._run.node_id})")
        return position

    # Chapter 1's tower.
    def chapter1(self, tower_id: int) -> dict:
        tables = self._history.tables
        stage = self._ch1_stage()
        row = tables.ch1.nodes[stage]
        changes = self._door_changes()
        unlocked = towers.has_unlock(tables, stage, changes)
        entrance, cut_off = towers.ch1_entrance_locks(tables.ch1, stage)
        if cut_off:
            self._player.log(f"[gate] entrance locks for stage {stage} would cut off room(s) {sorted(cut_off)} -- "
                             "locking none of them")
        cleared = self._cleared("ch1")

        # Whether a door is locked now.
        def locked(map_id: int, number: int, connection: dict) -> bool:
            return towers.ch1_door_locked(map_id, number, connection, entrance, changes, unlocked)

        floors = towers.ch1_floors(tables.ch1, cleared, locked)
        start = (tables.ch1.floors.index(row["floor_id"]) + 1,
                 towers.room_number(tables.ch1, row["floor_id"], row["first_room_id"]) or 0)
        position = self._position("ch1", start, self._history.last_position("ch1"))
        return towers.tower(tower_id, floors, position, self._player.uuid, stage)

    # Chapter 2's tower. The resume position may be shown in another room.
    def chapter2(self, tower_id: int) -> dict:
        chapter = self._history.tables.ch2
        stage = self._run.node_id
        row = chapter.nodes.get(stage, {})
        cleared = self._cleared("ch2")
        floors = towers.ch2_floors(chapter, cleared, stage if stage in chapter.nodes else None)
        start_room = row.get("first_room_num") or 0
        retry_room = self._services.retry_room(stage)
        start = (row.get("floor_idx", 1), start_room if retry_room is None else retry_room)
        resume = self._history.last_position("ch2")
        if resume is not None:
            resume = (resume[0], towers.ch2_shown_position(stage, *resume))
        position = self._position("ch2", start, resume)
        return towers.tower(tower_id, floors, position, self._player.uuid, stage or 0)

    # Chapter 3's tower. On a floor its stages share, the player starts at the stage's first room.
    def chapter3(self, tower_id: int) -> dict:
        tables = self._history.tables
        stage = self._run.node_id
        row = tables.ch3.nodes.get(stage, {})
        floors = towers.ch3_floors(tables.ch3, self._cleared("ch3"))
        start = (row.get("floor_idx", 1), row.get("first_room_num") or 0)
        resume = self._history.last_position("ch3")
        if (tables.ch3.nodes.get(stage) or {}).get("scene_map") in tables.shared_floors:
            self._player.log(f"[gate] tower position (ch3): stage {stage} is on a shared floor -- starting at its "
                             f"first room, not {resume}")
            resume = None
        position = self._position("ch3", start, resume)
        return towers.tower(tower_id, floors, position, self._player.uuid, stage or 0)

    # Whether a chapter 1 door is locked right now, as the fight server asks before a door is used.
    def ch1_door_locked_now(self, map_id: int, number: int, target: int) -> bool:
        tables = self._history.tables
        connection = next((c for c in towers.connections(tables.ch1, map_id, number)
                           if c.get("target_room_num") == target), None)
        if connection is None:
            return False
        changes = self._door_changes()
        unlocked = towers.has_unlock(tables, self._ch1_stage(), changes)
        return towers.ch1_door_locked(map_id, number, connection, set(), changes, unlocked)

    # Whether a chapter 2 door is locked right now.
    def ch2_door_locked_now(self, map_id: int, number: int, target: int) -> bool:
        chapter = self._history.tables.ch2
        if self._run.node_id in chapter.nodes and towers.closed_behind(self._run.node_id, map_id, number, target):
            return True
        connection = next((c for c in towers.connections(chapter, map_id, number)
                           if c.get("target_room_num") == target), None)
        return False if connection is None else connection.get("locked", False)
