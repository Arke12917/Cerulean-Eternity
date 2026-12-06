# Builds the features of the player's collection. A mix-in of gated.Session.

import state_store
from features.roster import skill_levels
from features.battle_pass import rules as battle_pass_rules
from features.achievements import rules as achievement_rules
from features.multiverse import rules as multiverse_rules
from core import event_tasks
from features.roster import data as roster_data
from features.head_librarian import data as librarian_data
from features.character_tutorial import data as tutorial_data
from features.material_stages import data as material_data
from features.ancient_marks.gate import AncientMarks, MarkServices
from features.new_player_tasks import rules as new_player_rules
from features.new_player_tasks.gate import NewPlayerTasks
from features.tasks import chapter as chapter_tasks
from features.tasks.gate import OwnClaims, RewardClaims, Tasks, TaskServices
from features.assist import rules as assist_rules
from features.assist.gate import AssistServices, SupportCharacters
from features.client_data.gate import ClientData
from features.squads.gate import Squads
from features.wardrobe.gate import Wardrobe
from features.bag.gate import Bag, BagServices
from features.progression.gate import Progression, ProgressionServices
from features.achievements.gate import Achievements, AchievementServices
from features.archive.gate import Archive
from features.forsaken_eternity import rules as forsaken_rules
from features.ponder_maze import rules as ponder_rules
from features.player_card.gate import PlayerCard


# Events that keep their own task progress: their tasks are listed, refreshed and claimed together.
EVENT_TASKS = (forsaken_rules, ponder_rules)


# The player's collection: characters, items, upgrades, tasks and achievements.
class CollectionSetup:
    # Tasks, borrowed characters, squads, outfits, upgrades and the Archive.
    def _build_collection(self) -> None:
        self.tasks = Tasks(self, self._task_services())    # the task list and claiming task rewards
        self.tasks.register(self.router)
        self.new_player = NewPlayerTasks(self, new_player_rules.StageRecords(    # the new player tasks
            hard_stage_stars=self.chapter_lists.ex_star_count,
            tutorial_floors=tutorial_data.FLOOR_COUNTS,
            linear_stages=librarian_data.STAGES,
            material_stages=material_data.ID_BY_STAGE,
            log=self.log,
        ), self.inventory.push_bag, self.inventory.push_currencies)
        self.new_player.register(self.router)
        self.support = SupportCharacters(self, AssistServices(    # borrowing friends' characters
            lookups=assist_rules.RowLookups(
                build_character=self.roster.card_of,
                catalog=roster_data.CATALOG,
                skill_max=roster_data.SKILL_MAX_LEVELS,
                advance_bonus=skill_levels.virtual_level_for_advance,
                seer_level=self.seer_level.level,
                log=self.log,
            ),
            grant_items=self.inventory.grant,
        ))
        self.support.register(self.router)
        self.squads = Squads(self, self._use_team)    # saved formations and mode teams
        self.squads.register(self.router)
        self.client_data = ClientData(self, self.roster.push_character)    # saved settings and login pop-ups
        self.client_data.register(self.router)
        self.wardrobe = Wardrobe(self, roster_data.CATALOG, roster_data.CHARACTERS)    # outfits, pictures and the hub screen
        self.wardrobe.register(self.router)
        self.achievements = Achievements(self, AchievementServices(    # the achievement screen and its progress
            lookups=achievement_rules.Lookups(
                seer_level=self.seer_level.level,
                character_catalog=roster_data.CATALOG,
                weapon_catalog=roster_data.WEAPONS,
                combat_power=self.roster.combat_power,
                dispatch_total=lambda commission_type: self.buildings.finished_commissions(commission_type),
                newbie_condition=self.new_player.progress,
                owned_pictures=self.wardrobe.owned_pictures,
            ),
            material_kinds={stage["id"]: stage["material_type"] for stage in material_data.CATALOG},
            grant_items=self.inventory.grant,
            push_task=self.tasks.push_task,
            push_business_cards=lambda: self.player_card.push_business_cards(),
        ))
        self.achievements.register(self.router)
        self.marks = AncientMarks(self, MarkServices(    # Ancient Marks and their boards
            push_character=self.roster.push_character,
            push_resources=self.inventory.push_currencies,
            push_resource=self.inventory.push_currency,
            grant_items=self.inventory.grant,
        ))
        self.marks.register(self.router)
        self.bag = Bag(self, BagServices(    # combining and using items
            grant_items=self.inventory.grant,
            push_items=self.inventory.push_changes,
            push_resource=self.inventory.push_currency,
            push_character=self.roster.push_character,
            push_voices=lambda: self.archive.push_voices(),
            count_combines=lambda times: self.battle_pass.count(battle_pass_rules.COND_CONFLATE, times),
        ))
        self.bag.register(self.router)
        self.progression = Progression(self, ProgressionServices(    # character and weapon upgrades
            weapon_catalog=roster_data.WEAPONS,
            single_push=roster_data.SINGLE_PUSH,
            push_character=self.roster.push_character,
            push_character_update=self.roster.push_character_update,
            push_characters=self.roster.push_characters,
            push_weapon=self.roster.push_weapon,
            push_weapon_update=self.roster.push_weapon_update,
            push_weapons=self.roster.push_weapons,
            push_bag=self.inventory.push_bag,
            push_items=self.inventory.push_changes,
            push_resources=self.inventory.push_currencies,
            push_resource=self.inventory.push_currency,
            grant_items=self.inventory.grant,
            sync_achievements=self.achievements.sync,
        ))
        self.progression.register(self.router)
        self.archive = Archive(self, [buddy["id"] for buddy in roster_data.CHARACTERS], self._fight_session)    # the Archive menu
        self.archive.register(self.router)
        self.player_card = PlayerCard(self, self.achievements.push_progress, self.mail.announce_birthday_today,
                                      self.inventory.owns_avatar)    # this player's card
        self.player_card.register(self.router)

    # Every system with tasks, for the task feature. The systems are looked up when used, as most are built later.
    # The order of the lists is the order the old server sent and paid in, which decides new bag entries' ids.
    def _task_services(self) -> TaskServices:
        return TaskServices(
            entry_lists=(
                lambda: chapter_tasks.entries(self.account_id),
                lambda: self.brute_force.task_entries(),
                lambda: self.new_player.task_entries(),
                lambda: self.shooting.task_entries(),
                lambda: self.kitten_escape.task_entries(),
                lambda: self.typewriter.task_entries(),
                lambda: self.fishing.task_entries(),
                lambda: self.stellar.task_entries(),
                lambda: self.barbecue.task_entries(),
                lambda: event_tasks.entries(self.account_id, EVENT_TASKS) if self.account_id else [],
                lambda: self.buildings.task_entries(),
                lambda: self.tome_course.course_task_entries(),
                lambda: self.tome_course.weekly_task_entries(),
                lambda: self.tome_course.album_task_entries(),
                lambda: self.battle_pass.task_entries(),
                lambda: self.achievements.task_entries(),
                lambda: self.multiverse.task_entries(),
                lambda: self.vulcans_grace.task_entries(),
            ),
            own_claims=(
                OwnClaims(achievement_rules.is_task, lambda ids: self.achievements.claim_tasks(ids)),
                OwnClaims(lambda task: task in multiverse_rules.TASKS, lambda ids: self.multiverse.claim_tasks(ids)),
                OwnClaims(battle_pass_rules.is_task, lambda ids: self.battle_pass.claim_tasks(ids)),
            ),
            reward_claims=(
                RewardClaims("endless", lambda ids: self.brute_force.claim_score_tasks(ids)),
                RewardClaims("newbie", lambda ids: self.new_player.claim_tasks(ids)),
                RewardClaims("chapter", lambda ids: chapter_tasks.claim(self.account_id, ids)),
                RewardClaims("shooting", lambda ids: self.shooting.claim_tasks(ids)),
                RewardClaims("enki", lambda ids: self.kitten_escape.claim_tasks(ids)),
                RewardClaims("monkey", lambda ids: self.typewriter.claim_tasks(ids)),
                RewardClaims("fish_game", lambda ids: self.fishing.claim_tasks(ids)),
                RewardClaims("version_episode", lambda ids: self.stellar.claim_tasks(ids)),
                RewardClaims("barbecue", lambda ids: self.barbecue.claim_tasks(ids)),
                RewardClaims("forsaken", self._claim_event_tasks, shown_last=True),
                RewardClaims("building", lambda ids: self.buildings.claim_tasks(ids)),
                RewardClaims("curse_course", lambda ids: self.tome_course.claim_nodes(ids)),
                RewardClaims("curse_week", lambda ids: self.tome_course.claim_weekly_and_album(ids)),
            ),
            push_bag=lambda: self.inventory.push_bag(),
            push_resources=lambda: self.inventory.push_currencies(),
            push_items=lambda items: self.inventory.push_changes(items),
            push_resource=lambda item: self.inventory.push_currency(item),
            after_list=(lambda: self.vulcans_grace.push_info(),),    # its weapon count follows the same tasks
        )

    # Claims the tasks of events that keep their own progress. Returns ({item: count}, claimed ids).
    def _claim_event_tasks(self, task_ids: list) -> tuple:
        if not self.account_id:
            return {}, []
        return event_tasks.claim(
            self.account_id, EVENT_TASKS, task_ids,
            lambda item, count: event_tasks.add_to_account(state_store, self.account_id, item, count))

    # Makes `team` the one this connection fights with, now and after a resume.
    def _use_team(self, team: dict) -> None:
        self.run_state.use_team(team)
