# Builds the game modes. A mix-in of gated.Session.

from features.battle_pass import rules as battle_pass_rules
from core import event_tasks
from features.trial_of_prophecy.gate import TrialOfProphecy, TrialServices
from features.hard_mode.gate import HardMode, HardModeServices
from features.stage_flow import data as stage_flow_data
from features.story_data import routes as stage_routes
from features.tome_of_fate.light_dust import RunLightDust
from features.stamina import data as stamina_data
from core import star_conditions as star_rules
from features.brute_force import data as brute_data
from features.brute_force.gate import BruteForce, BruteForceServices
from features.head_librarian.gate import HeadLibrarian, LibrarianServices
from features.boss_challenge.gate import BossChallenge, BossServices
from features.character_tutorial.gate import CharacterTutorial
from features.material_stages.gate import MaterialServices, MaterialStages
from features.minesweeper.gate import MineServices, Minesweeper
from features.ancient_marks import board as mark_board
from features.tome_of_fate import course_data as tome_course_data
from features.tome_of_fate.rings_gate import RingServices, TomeRings
from features.tome_of_fate.run_gate import RunServices, TomeRun
from features.tome_of_fate.saves_gate import TomeSaves
from features.tome_of_fate.course_gate import CourseServices, TomeCourse
from features.stellar_resonance.gate import StellarResonance, StellarServices
from features.multiverse.gate import InfiniteMultiverse, MultiverseServices
from features.forsaken_eternity.gate import ForsakenEternity, ForsakenServices
from features.ponder_maze.gate import PonderMaze, PonderServices
from session_collection import EVENT_TASKS


# The game modes outside the main story.
class ModeSetup:
    # The challenge modes, the Tome of Fate and the event stages.
    def _build_modes(self) -> None:
        self.brute_force = BruteForce(self, BruteForceServices(    # the endless mode
            current_stage=lambda: self.run_state.point_id,
            team=lambda: self.roster.battle_squad(),
            team_leader=lambda: (self.run_state.team or {}).get("main_pos", 1),
            tower_uuid=lambda: self.uuid,
            push_progress=self.progress.push,
            push_task_list=lambda: self.tasks.push_list(),
            resume_stage=self._resume_endless,
        ))
        self.brute_force.register(self.router)
        self.librarian = HeadLibrarian(self, LibrarianServices(    # the Head Librarian's Authority
            meets_star=star_rules.met,
            push_progress=self.progress.push,
        ))
        self.librarian.register(self.router)
        self.bosses = BossChallenge(self, BossServices(    # Echoes of the Past and Joint Operations
            push_progress=self.progress.push,
            team=lambda: self.roster.battle_squad(),
            push_resources=self.inventory.push_currencies,
            push_resource=self.inventory.push_currency,
        ))
        self.bosses.register(self.router)
        self.tutorial = CharacterTutorial(self, self.progress.push,    # the character tutorials
                                          lambda: self.uuid)
        self.tutorial.register(self.router)
        self.materials = MaterialStages(self, MaterialServices(    # the resource stages
            current_stage=lambda: self.run_state.point_id,
            fight_costs=stamina_data.COSTS,
            exp_per_stamina=stage_flow_data.EXP_PER_STAMINA,
            grant_exp=self.story_nodes.grant_stage_exp,
            grant_items=self.inventory.grant,
            push_progress=self.progress.push,
            meets_star=star_rules.met,
            count_stamina=self.stamina.count_stage,
            count_clears=lambda entry, times: self.achievements.material_cleared(entry, times),
            current_team=lambda: self.run_state.team or self.run_state.last_team,
            team_view=self.roster.battle_squad,
        ))
        self.materials.register(self.router)
        self.minesweeper = Minesweeper(self, MineServices(    # the Petteia's Deduction minesweeper event
            seer_level=self.seer_level.level,
            grant_items=self.inventory.grant,
            battle_args=lambda: self.run_state.battle_args,
            team=lambda: [int(b.get("buddy_id") or 0) for b in ((self.run_state.team or {}).get("buddys") or [])
                          if b.get("buddy_id")],
            push_progress=self.progress.push,
        ))
        self.minesweeper.register(self.router)
        self.tome_saves = TomeSaves(self)    # Tome of Fate save slots and quick clears
        self.tome_saves.register(self.router)
        self.tome_rings = TomeRings(self, RingServices(    # Tome of Fate rings, chests, blessings and shop
            grant_items=self.inventory.grant,
            grant_marks=self.marks.grant,
            known_marks=mark_board.MARKS,
            push_resources=self.inventory.push_currencies,
            push_resource=self.inventory.push_currency,
            count_week=self._count_chests_opened,
        ))
        self.tome_rings.register(self.router)
        self.tome_run = TomeRun(self, RunServices(    # the Tome of Fate run being played
            current_stage=lambda: self.run_state.point_id,
            team=lambda: self.roster.battle_squad(),
            team_leader=lambda: (self.run_state.team or {}).get("main_pos", 1),
            tower_uuid=lambda: self.uuid,
            push_progress=self.progress.push,
            push_resources=self.inventory.push_currencies,
            push_resource=self.inventory.push_currency,
            grant_items=self.inventory.grant,
            push_achievements=lambda conditions: self.achievements.push_progress(conditions),
            unlock_album=lambda section, entry: self.tome_course.unlock_album_entry(section, entry),
            rings=self.tome_rings,
            saves=self.tome_saves,
        ))
        self.tome_course = TomeCourse(self, CourseServices(    # the Tome of Fate Course, weekly tasks and album
            seer_level=self.seer_level.level,
            push_task_list=lambda: self.tasks.push_list(),
            push_task=lambda task: self.tasks.push_task(task),
            push_achievements=lambda conditions: self.achievements.push_progress(conditions),
        ))
        self.light_dust = RunLightDust(self)    # the Light Dust of the Tome of Fate run
        self.stellar = StellarResonance(self, StellarServices(    # the Stellar Resonance event
            push_progress=self.progress.push,
            push_resources=self.inventory.push_currencies,
            push_resource=self.inventory.push_currency,
            push_task_list=self.tasks.push_list,
            push_task=self.tasks.push_task,
        ))
        self.stellar.register(self.router)
        self.multiverse = InfiniteMultiverse(self, MultiverseServices(    # Infinite Multiverse
            stage_routes=stage_routes.WEEKLY,
            eval_star_condition=star_rules.met,
            push_tower_progress=self.progress.push,
            push_achievement_progress=self.achievements.push_progress,
            count_core_stars=lambda stars: self.battle_pass.raise_to(battle_pass_rules.COND_PVP_STARS, stars),
            push_task_list=self.tasks.push_list,
            push_task=self.tasks.push_task,
            grant_items=self.inventory.grant,
            leaderboard=lambda name: self.leaderboards.answer(name),
        ))
        self.multiverse.register(self.router)
        refresh_event_tasks = lambda: event_tasks.show_claimable(EVENT_TASKS, self.tasks.push_list, self.tasks.push_task, self.log)
        self.forsaken = ForsakenEternity(self, ForsakenServices(    # the Forsaken Eternity event
            refresh_event_tasks, self.progress.push, star_rules.met))
        self.forsaken.register(self.router)
        self.ponder = PonderMaze(self, PonderServices(    # the Time and Thoughts maze
            refresh_event_tasks, self.progress.push, lambda: list(self.run_state.battle_args or [])))
        self.ponder.register(self.router)
        self.trial_of_prophecy = TrialOfProphecy(self, TrialServices(    # the Trial of Prophecy
            episode_passed=lambda stage: bool(self.chapter_lists.ex_star_count(stage)),
            grant_items=self.inventory.grant,
            push_progress=self.progress.push,
            push_journeys=lambda: self.journey_events.push_list(),
        ))
        self.trial_of_prophecy.register(self.router)
        self.hard_mode = HardMode(self, HardModeServices(    # hard mode stage clears
            grant_items=self.inventory.grant,
            push_achievements=self.achievements.push_progress,
            push_progress=self.progress.push,
            push_chapter_list=self.chapter_lists.refresh,
        ))

    # Counts `chests` opened Chests of Fate towards the Tome of Fate's weekly tasks and the battle pass's chest task.
    # The battle pass task (condition 1136) was never counted before, so it could not be completed.
    def _count_chests_opened(self, chests: int) -> None:
        self.tome_course.count_week(tome_course_data.CHEST_OPENED, chests)
        self.battle_pass.count(battle_pass_rules.COND_OPEN_FATE_CHEST, chests)

    # Makes a resumed endless run the connection's current stage, with the last squad if none is chosen.
    def _resume_endless(self, stage: int) -> None:
        self.run_state.enter_point(stage)
        self.run_state.challenge_type = brute_data.RESUME_CHALLENGE_TYPE
        if not self.run_state.team and self.run_state.last_team:
            self.run_state.team = self.run_state.last_team
            self.log(f"[gate] infinite resume: restored fight_team from last_fight_team "
                     f"({len((self.run_state.team or {}).get('buddys') or [])} buddies)")
