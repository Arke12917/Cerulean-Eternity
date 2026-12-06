# Builds the hub's features. A mix-in of gated.Session.

import account_registry
import state_store
from features.battle_pass import rules as battle_pass_rules
from features.clarity_privilege.gate import ClarityPrivilege, PrivilegeServices
from features.developer.gate import DeveloperCommands
from features.story_data import chapter1 as story_ch1, chapter3 as story_ch3
from features.story_data import routes as stage_routes
from features.connection_basics.gate import ConnectionBasics
from features.fight_link.gate import FightLink, FightLinkServices
from features.stage_results.gate import ResultServices, StageResults
from features.login.lists_gate import LoginLists
from features.reset_watch.gate import ResetWatch, WatchServices
from features.roster import data as roster_data
from features.boss_challenge import data as boss_data
from features.exchange import rules as exchange_rules
from features.exchange.gate import Exchange, ExchangeServices
from features.buildings.gate import Buildings, BuildingServices
from features.battle_pass.gate import BattlePass, BattlePassServices
from features.leaderboards.gate import Leaderboards, LeaderboardServices
from features.friends.gate import Friends, FriendsServices
from features.journey_events.gate import JourneyEvents, JourneyServices
from features.story_rewards.gate import StoryRewards
from features.level_rewards.gate import LevelRewards
from features.vulcans_grace.gate import VulcansGrace
from features.ponder_maze import rules as ponder_rules
from features.retrieval import rules as retrieval_rules
from features.stellar_resonance import data as stellar_data
from features.outfit_trial.gate import OutfitTrial
from features.retrieval.gate import Retrieval, RetrievalServices
from features.shop.gate import Shop, ShopServices
from features.daily.gate import Daily
from features.character_trial.gate import CharacterTrial
from features.barbecue_stall.gate import BarbecueStall, StallServices
from features.kitten_escape.gate import KittenEscape
from features.fishing.gate import Fishing
from features.shooting_game.gate import ShootingGame
from features.monkey_typewriter.gate import MonkeyTypewriter, TypewriterServices
from features.world_chat.gate import WorldChat


# The hub: shops, buildings, friends, events and what the fight server asks for.
class HubSetup:
    # What Vulcan's Grace's tasks read about this account.
    # It reads the level, draws, story nodes, Stellar Resonance coins, fishing stars, stall score and Time and Thoughts stages.
    # Each is the same figure the feature itself keeps.
    def _vulcan_facts(self) -> dict:
        account_id = self.account_id
        fish = state_store.get_fish_game_episodes(account_id)
        ponder = ponder_rules.load(account_id)
        return {
            "level": self.seer_level.level(),
            "draws": retrieval_rules.total_draws(retrieval_rules.load(account_id)),
            "nodes": set(state_store.get_finished_node_ids(account_id)),
            "item_history": {stellar_data.COIN_ITEM: state_store.get_version_episode_state(account_id)["lifetime_coin_earned"]},
            "fish_stars": {stage: len(row.get("star_map") or []) for stage, row in fish.items()},
            "score": state_store.get_barbecue_state(account_id)["lifetime_score"],
            "passed": {int(point) for point in ponder["points"] if ponder_rules.is_passed(ponder, int(point))},
        }

    # Counts a completed building commission towards the season pass and the Anchirp! Strike! event's tasks.
    def _count_commission(self) -> None:
        self.battle_pass.count(battle_pass_rules.COND_BUILDING_TASK, 1)
        self.shooting.count_commission()

    # Shops, social features, events, results and the login screens.
    def _build_hub(self) -> None:
        self.exchange = Exchange(self, ExchangeServices(    # currency exchanges and exchange shops
            weapon_catalog=roster_data.WEAPONS,
            grant_items=self.inventory.grant,
            grant_marks=self.marks.grant,
            push_bag=self.inventory.push_bag,
            push_resources=self.inventory.push_currencies,
            push_resource=self.inventory.push_currency,
            push_outfits=self.wardrobe.push_new_outfits,
            over_key_cap=self.tome_rings.over_key_limit,
        ))
        self.exchange.register(self.router)
        self.buildings = Buildings(self, BuildingServices(    # the hub buildings
            seer_level=self.seer_level.level,
            grant_items=self.inventory.grant,
            push_resources=self.inventory.push_currencies,
            push_resource=self.inventory.push_currency,
            push_items=self.inventory.push_changes,
            push_experience_task=self.experience_tasks.push_task,
            push_chest_list=self.chapter_lists.push_opened_boxes,
            push_achievement_progress=self.achievements.push_progress,
            count_commission=self._count_commission,
            still_connected=lambda: not self._conn_closed and self.logged_in,
        ))
        self.buildings.register(self.router)
        self.battle_pass = BattlePass(self, BattlePassServices(    # the season pass
            grant_items=self.inventory.grant,
            push_task=self.tasks.push_task,
            refresh_achievements=self.achievements.resync,
            push_resources=self.inventory.push_currencies,
            push_resource=self.inventory.push_currency,
        ))
        self.battle_pass.register(self.router)
        self.leaderboards = Leaderboards(self, LeaderboardServices(    # the score boards
            my_uuid=lambda: self.uuid,
            boss_points=boss_data.STAGES,
            live_squad=lambda: self.roster.battle_squad(
                self.run_state.last_team or self.run_state.team),
        ))
        self.leaderboards.register(self.router)
        self.friends = Friends(self, FriendsServices(    # the friend screen
            character_catalog=roster_data.CATALOG,
            build_character=self.roster.card_of,
            grant_items=self.inventory.grant,
            push_achievement_progress=self.achievements.push_progress,
        ))
        self.friends.register(self.router)
        self.journey_events = JourneyEvents(self, JourneyServices(    # the hub cutscenes
            grant_node_rewards=self.story_nodes.grant_rewards,
            push_node_unlock=self.story_nodes.push_unlock,
            next_main_node=lambda node: story_ch3.STORY.next_main.get(node) or story_ch1.NEXT_MAIN_NODE_ID.get(node),
        ))
        self.journey_events.register(self.router)
        self.story_rewards = StoryRewards(self, self.roster.push_weapons, self.inventory.push_bag)    # Memory of Babel Tower
        self.story_rewards.register(self.router)
        self.level_rewards = LevelRewards(self, self.seer_level.level, self.inventory.push_bag, self.inventory.push_currencies)    # Vision Expansion
        self.level_rewards.register(self.router)
        self.vulcans_grace = VulcansGrace(self, roster_data.WEAPONS, self._vulcan_facts, self.roster.push_weapons)    # Vulcan's Grace
        self.vulcans_grace.register(self.router)
        self.outfit_trial = OutfitTrial(self, self.wardrobe.push_new_outfits, self.inventory.push_bag, self.inventory.push_currencies)    # Outfit Trial
        self.outfit_trial.register(self.router)
        self.character_trial = CharacterTrial(self, self.inventory.grant)    # Character Trial
        self.character_trial.register(self.router)
        self.shooting = ShootingGame(self, self.inventory.push_bag, self.inventory.push_currencies, self.tasks.push_task)    # the Anchirp! Strike! event
        self.shooting.register(self.router)
        self.fishing = Fishing(self, self.tasks.push_list, self.tasks.push_task)    # the Fishing Under the Stars event
        self.fishing.register(self.router)
        self.typewriter = MonkeyTypewriter(self, TypewriterServices(    # the Monkey Typewriter event
            self.tasks.push_list, self.inventory.push_currencies, self.inventory.push_changes, self.inventory.push_currency))
        self.typewriter.register(self.router)
        self.kitten_escape = KittenEscape(self, self.tasks.push_list)    # Enki's Great Escape
        self.kitten_escape.register(self.router)
        self.barbecue = BarbecueStall(self, StallServices(    # the Summer Feast Stall event
            self.tasks.push_list, self.tasks.push_task, self.inventory.push_bag, self.inventory.push_currencies, self.inventory.push_currency,
            self.inventory.push_changes))
        self.barbecue.register(self.router)
        self.retrieval = Retrieval(self, RetrievalServices(    # this player's draws, with what they touch elsewhere
            roster_data.WEAPONS, roster_data.STARTER_WEAPONS, self.achievements.group_unlocked, self.achievements.push_progress,
            lambda count: self.battle_pass.count(battle_pass_rules.COND_DRAW, count), self.tasks.push_list, self.inventory.push_bag,
            self.inventory.push_currencies, self.inventory.push_currency, self.roster.push_characters, self.wardrobe.push_character_outfits,
            self.roster.push_weapons, self.inventory.push_avatars))
        self.retrieval.register(self.router)
        self.shop = Shop(self, ShopServices(    # this player's shop, with what it uses of other features
            self.inventory.grant, self.marks.grant, self.inventory.push_currencies, self.inventory.push_currency, self.seer_level.level,
            self.wardrobe.all_owned, exchange_rules.period_key))
        self.shop.register(self.router)
        self.daily = Daily(self, self.inventory.push_bag, self.inventory.push_currencies)    # sign-ins and notices
        self.daily.register(self.router)
        self.world_chat = WorldChat(self, account_registry.REGISTRY.count_gate_online)    # this player's World chat
        self.world_chat.register(self.router)
        self.privilege = ClarityPrivilege(self, PrivilegeServices(    # the daily Clarity of new players
            add_clarity=self.inventory.add_clarity_bonus,
            push_currencies=self.inventory.push_currencies,
            load_claims=lambda: state_store.get_privilege_claims(self.account_id),
            save_claims=lambda claims: state_store.set_privilege_claims(self.account_id, claims),
        ))
        self.privilege.register(self.router)
        self.developer = DeveloperCommands(self, self.battle_pass.buy_by_key, lambda: self.intro.skip())    # developer commands
        self.developer.register(self.router)
        self.fight_link = FightLink(self, FightLinkServices(    # messages sent for the fight server
            fight_session=self._fight_session,
            grant_items=self.inventory.grant,
        ))
        self.stage_results = StageResults(self, self.run_state, ResultServices(    # single stage results
            tryout_stages=stage_routes.BUDDY_TRYOUT,
            own_stages=stage_routes.INDEPENDENT,
            push_progress=self.progress.push,
            outfit_trial=lambda stage: self.outfit_trial.stage_passed(stage),
            character_trial=lambda stage: self.character_trial.stage_passed(stage),
            forsaken=lambda *args: self.forsaken.stage_cleared(*args),
            hard_mode=lambda *args: self.hard_mode.stage_cleared(*args),
            ponder=lambda *args: self.ponder.battle_won(*args),
            minesweeper=lambda *args: self.minesweeper.battle_result(*args),
            record_experience=lambda stage: self.experience_tasks.record_pass(stage),
            push_experience_task=lambda task: self.experience_tasks.push_task(task),
        ))
        self.basics = ConnectionBasics(self)    # the heartbeat and other small answers
        self.basics.register(self.router)
        self.login_lists = LoginLists(self, self._login_steps)    # the screens filled at login
        self.login_lists.register(self.router)
        self.reset_watch = ResetWatch(self, WatchServices(    # screens refreshed after a reset
            connected=lambda: not self._conn_closed and self.logged_in,
            new_day=self._on_new_day,
            new_period=lambda: self.multiverse.push_all(),
        ))
