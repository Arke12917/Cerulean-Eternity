# Builds the features a stage goes through. A mix-in of gated.Session.

from features.new_player_intro.gate import NewPlayerIntro
from features.revive.gate import Revive, ReviveServices
from features.chapter_lists import rules as chapter_list_rules
from features.story_run.history import RunHistory
from features.story_run.moves import StageMoves
from features.story_run.progress import ProgressScreen, ProgressServices
from features.story_run.resume import ChapterRoute, ResumeServices, RunResume
from features.story_run.tower_screens import TowerScreens, TowerServices
from features.chapter_lists.gate import ChapterLists, ChapterTables
from features.stage_flow.exits_gate import ExitServices, StageExits
from features.stage_flow.gate import StageMessageServices, StageMessages
from features.stage_flow.picks_gate import PickServices, StagePicks
from features.story_data import chapter1 as story_ch1, chapter2 as story_ch2, chapter3 as story_ch3
from features.story_data import routes as stage_routes
from features.stage_flow.room_gate import RoomEntry, RoomServices
from features.stamina.gate import StaminaServices, StaminaUse
from features.stage_flow.story_nodes_gate import StoryNodes, StoryNodeServices


# Playing a stage: the chapter map, picking, entering, towers, progress and leaving.
class StageSetup:
    # Everything between the chapter map and leaving a stage.
    def _build_stage_flow(self) -> None:
        self.history = RunHistory(self, self.run_state, self._history_tables())    # chapter 1-3 run history
        self.progress = ProgressScreen(self, self.run_state, self.history, self._chapter_numbers(),
                                       ProgressServices(    # the stage progress and result screen
            stage_tables=self._progress_tables,
            battle_squad=lambda: self.roster.battle_squad(),
            revives=lambda: int(getattr(self._fight_session(), "_revive_cnt", 0) or 0),
            material_awards=lambda: self.materials.result_awards,
            stellar_awards=lambda stage: self.stellar.award_list(stage),
            trial_awards=lambda: self.trial_of_prophecy.last_awards,
            hard_mode_awards=lambda: self.hard_mode.last_awards,
            joint_awards=lambda: self.bosses.joint_awards,
            tome_run=lambda: self.tome_run.state,
            endless=lambda: (self.brute_force.shown_floor(), self.brute_force.progress_summary()),
        ))
        self.towers = TowerScreens(self, self.run_state, self.history, TowerServices(    # tower layouts
            routes=self._tower_routes,
            retry_room=self._ch2_retry_room,
        ))
        chapter_routes = {    # each chapter's tower, trial characters stage and always fresh stages
            "ch1": ChapterRoute(story_ch1.TOWER_ID, story_ch1.EPISODE_ID, set()),
            "ch2": ChapterRoute(story_ch2.STORY.fight_id, story_ch2.STORY.point_id, set()),
            "ch3": ChapterRoute(story_ch3.STORY.fight_id, story_ch3.STORY.point_id, story_ch3.ALWAYS_FRESH_NODES),
        }
        self.resume = RunResume(self, self.run_state, self.history, chapter_routes,    # resume at login
                                next_main=story_ch1.NEXT_MAIN_NODE_ID, services=ResumeServices(
                                    stage_tables=self._resume_tables, push_progress=self.progress.push))
        self.moves = StageMoves(self, self.run_state, self.history, chapter_routes,    # moves during a fight
                                self.progress.push)
        self.picks = StagePicks(    # picking a stage
            self, self.run_state, self.history, chapter_routes, story_ch1.FIRST_STAGE, PickServices(
                count_borrow=lambda squad: self.support.count_borrow(squad),
                count_stamina=lambda stage: self.stamina.count_stage(stage),
                count_story_stamina=lambda stage: self.stamina.count_story_stage(stage),
                kinds=self._pick_kinds,
                forget_minesweeper=lambda: self.minesweeper.forget_battle(),
            ))
        self.picks.register(self.router)
        self.rooms = RoomEntry(self, self.run_state, self.history, story_ch1.FIRST_STAGE, RoomServices(    # room entry
            stage_rooms=self._stage_rooms,
            retry_room=lambda stage: story_ch2.RETRY_ROOMS.get(stage),
            team_body=self._battle_team_body,
            fight_address=lambda: self.fs_addr,
        ))
        self.rooms.register(self.router)
        chapter_tables = ChapterTables(    # which story stages follow which
            ex_stages=stage_routes.EX,
            next_main=story_ch1.NEXT_MAIN_NODE_ID,
            gap_after=story_ch1.STORY_LINE_GAP_NODE_AFTER,
            second=chapter_list_rules.StoryStages(story_ch2.STORY.nodes, story_ch2.STORY.next_main, story_ch2.STORY.gap_after,
                                                  chapter_list_rules.MAIN_CHAPTERS[0].ex_stage),    # chapter 2 opens with chapter 1's EX stage
            third=chapter_list_rules.StoryStages(story_ch3.STORY.nodes, story_ch3.STORY.next_main, story_ch3.STORY.gap_after,
                                                 chapter_list_rules.MAIN_CHAPTERS[1].ex_stage),    # chapter 3 opens with chapter 2's EX stage
        )
        self.chapter_lists = ChapterLists(self, chapter_tables)    # the chapter map lists
        self.story_nodes = StoryNodes(self, self.run_state, chapter_tables, StoryNodeServices(    # story stages
            grant_items=self.inventory.grant,
            refresh_tasks=lambda stage: self.tasks.refresh_stage(stage),
            push_achievements=lambda conditions: self.achievements.push_progress(conditions),
            push_progress=self.progress.push,
            open_systems=lambda stage: self.seer_level.open_after_node(stage),
            refresh_events=lambda: self.journey_events.refresh(),
            owned_pictures=lambda: self.wardrobe.owned_pictures(),
        ))
        self.story_nodes.register(self.router)
        self.stamina = StaminaUse(self, StaminaServices(    # counting stamina spent on stages
            count_pass_task=lambda condition, amount, item=None: self.battle_pass.count(condition, amount, item=item),
            push_achievements=lambda conditions: self.achievements.push_progress(conditions),
            count_event=lambda amount: self.shooting.count_clarity(amount),
        ))
        self.exits = StageExits(self, self.run_state, self.history, ExitServices(    # leaving a stage
            leave_progress=self.progress.leave,
            push_cleared=self.progress.push_cleared,
            settle_minesweeper=lambda settled, again: self.minesweeper.settle_battle(settled, again),
            settle_tome=lambda stage: self.tome_rings.settle_run(stage),
        ))
        self.exits.register(self.router)
        self.stage_messages = StageMessages(    # tower layouts, continuing and doors
            self, self.run_state, self.history, story_ch1.TOWER_ID, story_ch3.ALWAYS_FRESH_NODES,
            StageMessageServices(build_tower=self.towers.build, push_progress=self.progress.push,
                                 fight=self._fight_session))
        self.stage_messages.register(self.router)
        self.revive = Revive(self, ReviveServices(    # reviving heroes in a fight
            fight=self._fight_session,
            stage=lambda: self.run_state.point_id,
            last_tower=lambda: self.stage_messages.last_tower,
            push_progress=self.progress.push,
            push_currency=self.inventory.push_currency,
        ))
        self.revive.register(self.router)
        self.intro = NewPlayerIntro(self, self.run_state)    # the new player intro
        self.intro.register(self.router)
