# The tables of the kinds of stage: each kind's layout, rooms and picking. A mix-in of gated.Session.

from typing import Optional, TYPE_CHECKING
from features.coop import war as coop_war
from features.story_run import progress_rules
from features.story_run.tables import Chapter, HistoryTables, main_line_order
from features.stage_flow import room_rules
from features.story_data import chapter1 as story_ch1, chapter2 as story_ch2, chapter3 as story_ch3
from features.story_data import routes as stage_routes
from features.brute_force import data as brute_data
from features.head_librarian import data as librarian_data
from features.boss_challenge import data as boss_data
from features.character_tutorial import data as tutorial_data
from features.material_stages import data as material_data
from features.tome_of_fate import data as tome_data
from features.stellar_resonance import data as stellar_data
from features.battle_team import heroes as squad

if TYPE_CHECKING:
    from features.stage_flow.room_rules import StartRoom
    from features.story_run.progress_rules import ChapterNumbers


# What each kind of stage needs from the features that run it.
class StageKinds:
    # The chapter 1 to 3 tables the run history is read with.
    @classmethod
    def _history_tables(cls) -> HistoryTables:
        return HistoryTables(
            ch1=Chapter(story_ch1.NODE_TO_FLOOR, "floor_id", story_ch1.MAP_CONNECT, story_ch1.FLOOR_ORDER,
                        story_ch1.ROOMS_WITH_CONTINUE_EVENT),
            ch2=Chapter(story_ch2.STORY.node_floors, "scene_map", story_ch2.STORY.map_connect, story_ch2.STORY.floor_order,
                        story_ch2.ROOMS_WITH_CONTINUE_EVENT),
            ch3=Chapter(story_ch3.STORY.node_floors, "scene_map", story_ch3.STORY.map_connect, story_ch3.STORY.floor_order, set()),
            ch1_order=main_line_order(story_ch1.FIRST_STAGE, story_ch1.NEXT_MAIN_NODE_ID),
            early_finish_rooms=story_ch2.PREMATURE_FINISH_ROOMS,
            shared_floors=story_ch3.MORPH_FLOORS,
            room_owner=story_ch3.room_owner,
        )

    # How each kind of stage outside chapters 1 to 3 lays out its tower, in the order the kinds are tried.
    def _tower_routes(self) -> list:
        return [
            (tutorial_data.STAGES, lambda stage, tower, row: self.tutorial.tower_info(stage, tower)),
            (boss_data.STAGES, None),
            (stellar_data.STAGES, None),
            (librarian_data.STAGES, None),
            (stage_routes.INDEPENDENT, self.towers.side_or_single),
            (stage_routes.TRIAL, None),
            (stage_routes.WEEKLY, None),
            (stage_routes.EX, None),
            (material_data.STAGES, None),
            (brute_data.STAGES, lambda stage, tower, row: self.brute_force.tower_info(tower)),
            (stage_routes.BUDDY_TRYOUT, None),
            (tome_data.STAGES, lambda stage, tower, row: self.tome_run.tower_info(tower)),
        ]

    # The room a retry of a chapter 2 stage starts in, if this is a retry and the stage has one.
    def _ch2_retry_room(self, stage: int):
        return story_ch2.RETRY_ROOMS.get(stage) if self.run_state.ch2_retry_stage == stage else None

    # The stage tables a saved run outside chapters 1 to 3 is looked up in, in order.
    def _resume_tables(self) -> list:
        return [stage_routes.EX, material_data.STAGES, boss_data.STAGES, librarian_data.STAGES,
                stage_routes.WEEKLY, stage_routes.TRIAL, stage_routes.INDEPENDENT,
                tutorial_data.STAGES, stage_routes.BUDDY_TRYOUT, stellar_data.STAGES, tome_data.STAGES]

    # Each kind of stage and its table, in the order a stage's star goals are looked up.
    def _progress_tables(self) -> list:
        return [(progress_rules.EX, stage_routes.EX),
                (progress_rules.MATERIAL, material_data.STAGES),
                (progress_rules.ENDLESS, brute_data.STAGES),
                (progress_rules.TUTORIAL, tutorial_data.STAGES),
                (progress_rules.BOSS, boss_data.STAGES),
                (progress_rules.LIBRARIAN, librarian_data.STAGES),
                (progress_rules.WEEKLY, stage_routes.WEEKLY),
                (progress_rules.TRIAL, stage_routes.TRIAL),
                (progress_rules.INDEPENDENT, stage_routes.INDEPENDENT),
                (progress_rules.TRYOUT, stage_routes.BUDDY_TRYOUT),
                (progress_rules.STELLAR, stellar_data.STAGES),
                (progress_rules.TOME, tome_data.STAGES)]

    # The episode and chapter numbers the progress screen names for chapters 1 to 3.
    @classmethod
    def _chapter_numbers(cls) -> "ChapterNumbers":
        return progress_rules.ChapterNumbers(
            episodes={"ch1": story_ch1.EPISODE_ID, "ch2": story_ch2.STORY.point_id, "ch3": story_ch3.STORY.point_id},
            chapters={"ch1": story_ch1.CHAPTER_ID, "ch2": story_ch2.CHAPTER_ID, "ch3": story_ch3.CHAPTER_ID})

    # Each kind of stage outside chapters 1 to 3 and what picking it sets up, in the order they are tried.
    def _pick_kinds(self) -> list:
        return [
            (boss_data.STAGES, self._pick_boss),
            (tome_data.STAGES, self._pick_tome),
            (stellar_data.STAGES, self._pick_stellar),
            (librarian_data.STAGES, None),
            (stage_routes.INDEPENDENT, self.picks.start_independent),
            (stage_routes.TRIAL, None),
            (stage_routes.WEEKLY,
             lambda stage, row, body: self.multiverse.stage_started(row, body.get("param"))),
            (stage_routes.BUDDY_TRYOUT, None),
            (tutorial_data.STAGES, lambda stage, row, body: self.tutorial.start(stage, body.get("param"))),
            (stage_routes.EX, None),
            (material_data.STAGES, self._pick_material),
            (brute_data.STAGES, lambda stage, row, body: self.brute_force.start()),
        ]

    # A co-op boss pick joins the co-op room, which may refuse it with an error code.
    def _pick_boss(self, stage: int, row: dict, body: dict) -> Optional[int]:
        if not row.get("joint"):
            return None
        try:
            return coop_war.on_challenge(self)
        except Exception as error:
            self.log(f"[coop] on_challenge failed: {error}")
            return None

    # Picking a Tome of Fate stage starts its run with the chosen school; a quick clear may refuse it.
    def _pick_tome(self, stage: int, row: dict, body: dict) -> Optional[int]:
        self.tome_run.start(body.get("param"))
        if row["config_id"] not in tome_data.QUICK_RING_IDS:
            return None
        return self.tome_run.start_quick(stage, row, body)

    # Picking a Stellar Resonance stage keeps how many times its rewards were asked for.
    def _pick_stellar(self, stage: int, row: dict, body: dict) -> None:
        self.stellar.multiple = max(1, int(body.get("challenge_multiple") or 1))

    # Picking a resource stage keeps the chosen drop.
    def _pick_material(self, stage: int, row: dict, body: dict) -> None:
        self.materials.drop_id = body.get("param")

    # Where each kind of stage outside chapters 1 to 3 starts, in the order the kinds are tried.
    # None: the one room of the stage's row.
    def _stage_rooms(self) -> list:
        return [
            (stage_routes.EX, None),
            (material_data.STAGES, None),
            (brute_data.STAGES, self._endless_start),
            (tutorial_data.STAGES, self._tutorial_start),
            (boss_data.STAGES, None),
            (stellar_data.STAGES, None),
            (librarian_data.STAGES, None),
            (stage_routes.INDEPENDENT, None),
            (stage_routes.TRIAL, None),
            (stage_routes.WEEKLY, None),
            (stage_routes.BUDDY_TRYOUT, None),
            (tome_data.STAGES, self._tome_start),
        ]

    # An endless run starts on its floor, with the time it has taken so far.
    def _endless_start(self, stage: int, row: dict) -> "StartRoom":
        floor, map_id = room_rules.floor_of(row, self.brute_force.floor)
        return room_rules.StartRoom(map_id, row["room_num"], endless_floor=floor,
                                    endless_time=int(self.brute_force.fight_time or 0))

    # A character tutorial starts on its floor.
    def _tutorial_start(self, stage: int, row: dict) -> "StartRoom":
        floor, map_id = room_rules.floor_of(row, self.tutorial.floor)
        return room_rules.StartRoom(map_id, row["room_num"], tutorial_floor=floor)

    # A Tome of Fate run starts on its floor.
    def _tome_start(self, stage: int, row: dict) -> "StartRoom":
        floor, map_id = room_rules.floor_of(row, self.tome_run.state.floor)
        return room_rules.StartRoom(map_id, row["room_num"], tome_floor=floor)

    # The battle squad message for the squad being played, the same the fight server builds.
    # `hero` is the account's hero number.
    def _battle_team_body(self, hero: int) -> dict:
        return squad.squad_body(
            fight_team=self.run_state.team, account_id=self.account_id, hero_uuid=hero,
            point_id=self.run_state.point_id, story_point_id=self.run_state.trial_point_id,
            story_floor_num=self.run_state.trial_floor, buddy_teach_floor_idx=self.tutorial.floor, log=self.log)
