# How far each kind of achievement is, from the account's saved data. Each check is named after the game's condition.

from typing import Callable, NamedTuple

import clock
import state_store
from features.achievements import data
from features.wardrobe import outfits

# The limits some goals ask players to reach.
MAX_BUDDY_LV = 90     # the highest character level
MAX_WEAPON_LV = 90    # the highest weapon level
MAX_ADVANCE = 7       # the highest character potential
# Seconds a calculated character power is reused, because calculating it reads the whole character.
POWER_CACHE_SECONDS = 20
# The item that is stamina; its spending is counted as it happens, because no total is kept for it.
STAMINA_ITEM = 4
# Every building commission type, used when a goal counts them all (its type parameter is 0).
ALL_DISPATCH_TYPES = (1, 2, 3, 4)


# What checks need from the rest of the server.
class Lookups(NamedTuple):
    seer_level: Callable            # the player's Seer level
    character_catalog: dict         # character id -> its row in the game's character table
    weapon_catalog: dict            # weapon id -> its game data (quality)
    combat_power: Callable          # (character): its combat power
    dispatch_total: Callable        # (type): building commissions of that type ever sent
    newbie_condition: Callable      # (task dict): (progress, done), for goals shared with new-player tasks
    owned_pictures: Callable        # the hub pictures the account owns


# One account's data as the checks read it, each part loaded once per pass.
class Context:
    _power_cache: dict = {}    # shared by all passes: {(account, character): (when, power)}

    # `counters` are the account's saved achievement counts.
    def __init__(self, account_id: str, lookups: Lookups, counters: dict) -> None:
        self.account_id = account_id    # whose data it is
        self.lookups = lookups          # what comes from outside the store
        self.counters = counters        # counts kept as things happen
        self._buddies: dict = {}              # character id -> its saved progress, as loaded
        self._cache: dict = {}                # values loaded once, by name

    # A value loaded by `load()` the first time `key` is asked for.
    def _once(self, key: str, load: Callable):
        if key not in self._cache:
            self._cache[key] = load()
        return self._cache[key]

    # The characters the account owns.
    @property
    def owned(self) -> set:
        return self._once("owned", lambda: set(state_store.list_owned_buddy_ids(self.account_id)))

    # A character's saved progress.
    def buddy(self, character_id: int) -> dict:
        if character_id not in self._buddies:
            self._buddies[character_id] = state_store.get_buddy_progress(self.account_id, character_id)
        return self._buddies[character_id]

    # The chapter chests the account has opened.
    @property
    def opened_boxes(self) -> set:
        return self._once("boxes", lambda: set(state_store.get_opened_box_ids(self.account_id)))

    # The account's weapons.
    @property
    def weapons(self) -> list:
        return self._once("weapons", lambda: list(state_store.list_instances(self.account_id).values()))

    # The account's Ancient Marks.
    @property
    def marks(self) -> list:
        return self._once("marks", lambda: list(state_store.get_puzzles(self.account_id).values()))

    # Building id -> level.
    @property
    def building_levels(self) -> dict:
        return self._once("buildings", lambda: state_store.get_building_levels(self.account_id))

    # How many times Ancient Marks have been upgraded.
    @property
    def mark_upgrades(self) -> int:
        return self._once("mark_upgrades", lambda: state_store.get_puzzle_upgrade_count(self.account_id))

    # All Retrieval draws ever made.
    @property
    def draw_total(self) -> int:
        from features.retrieval import rules as retrieval
        return self._once("draws", lambda: retrieval.total_draws(retrieval.load(self.account_id)))

    # How many character outfits the account owns, each character's default one included.
    # It counted every outfit that exists for the owned characters, owned or not.
    @property
    def outfit_count(self) -> int:
        profile = state_store.load_profile(self.account_id)
        return self._once("outfits", lambda: sum(
            len(outfits.buddy_outfits(profile, self.lookups.character_catalog[character]))
            for character in self.owned if character in self.lookups.character_catalog))

    # The sum of a character's skill levels.
    def skill_total(self, character_id: int) -> int:
        skills = (self.lookups.character_catalog.get(character_id) or {}).get("skills") or []
        return sum(state_store.get_skill_progress(self.account_id, character_id, skill)["lv"] for skill in skills)

    # A character's affection level.
    def favor_level(self, character_id: int) -> int:
        return state_store.get_buddy_favor(self.account_id, character_id)["favor_lv"]

    # A weapon's quality, 0 if unknown.
    def weapon_quality(self, weapon_id: int) -> int:
        return (self.lookups.weapon_catalog.get(weapon_id) or {}).get("quality", 0)

    # A character's combat power, cached for a short while.
    def power(self, character_id: int) -> int:
        key = (self.account_id, character_id)
        cached = Context._power_cache.get(key)
        now = clock.time()
        if cached and now - cached[0] < POWER_CACHE_SECONDS:
            return cached[1]
        value = self.lookups.combat_power(character_id)
        Context._power_cache[key] = (now, value)
        return value


# Each check takes (context, the goal's parameters, its target) and returns how far the account is.

# Whether (1 or 0) the account owns a character with at least this potential.
def _buddy_advance(ctx: Context, params: list, _target: int) -> int:    # cond_buddy_advance_cnt (character, potential)
    character, potential = params[0], params[1]
    return 1 if character in ctx.owned and ctx.buddy(character)["advance"] >= potential else 0


# Whether the account owns a weapon at least this level.
def _weapon_level(ctx: Context, params: list, _target: int) -> int:    # cond_equip_lvup_cnt (weapon, level)
    return 1 if any(w["weapon_id"] == params[0] and w["lv"] >= params[1] for w in ctx.weapons) else 0


# Whether the account owns the weapon.
def _has_weapon(ctx: Context, params: list, _target: int) -> int:    # cond_have_item_cnt (weapon)
    return 1 if any(w["weapon_id"] == params[0] for w in ctx.weapons) else 0


# How much of an item has been spent. Stamina has its own count.
def _spent(ctx: Context, params: list, _target: int) -> int:    # cond_cost_item (item)
    if params[0] == STAMINA_ITEM:
        return ctx.counters.get("spent_4", 0)
    return state_store.get_res_spent(ctx.account_id, params[0])


# Battle pass quests completed, daily or weekly depending on which quest the goal names.
def _quests(ctx: Context, params: list, _target: int) -> int:    # cond_submit_task (battle pass task)
    from features.battle_pass import rules as battle_pass
    return ctx.counters.get("bp_" + (battle_pass.period_of(params[0]) or battle_pass.DAILY), 0)


# Characters with at least this breakthrough.
def _buddies_broken_through(ctx: Context, params: list, _target: int) -> int:    # cond_appoint_num_buddy_break_cnt (breakthrough)
    return sum(1 for character in ctx.owned if ctx.buddy(character)["break_lv"] >= params[0])


# Weapons with at least this breakthrough.
def _weapons_broken_through(ctx: Context, params: list, _target: int) -> int:    # cond_appoint_num_equip_break_cnt (breakthrough)
    return sum(1 for w in ctx.weapons if w["break_lv"] >= params[0])


# Weapons synchronized at least this many times; saved synchronization starts at 1.
def _weapons_synchronized(ctx: Context, params: list, _target: int) -> int:    # cond_appoint_num_equip_advance_cnt (times)
    return sum(1 for w in ctx.weapons if w["advance"] >= params[0] + 1)


# A character's total skill levels, if owned.
def _skill_levels(ctx: Context, params: list, _target: int) -> int:    # cond_buddy_skill_level_total (character)
    return ctx.skill_total(params[0]) if params[0] in ctx.owned else 0


# Whether the account owns a weapon with at least this synchronization.
def _weapon_synchronized(ctx: Context, params: list, _target: int) -> int:    # cond_buddy_weapon_id_advance_grade (weapon, level)
    return 1 if any(w["weapon_id"] == params[0] and w["advance"] >= params[1] for w in ctx.weapons) else 0


# A character's combat power, if owned.
def _power(ctx: Context, params: list, _target: int) -> int:    # cond_buddy_power (character)
    return ctx.power(params[0]) if params[0] in ctx.owned else 0


# A building's level.
def _building_level(ctx: Context, params: list, _target: int) -> int:    # cond_building_level (building)
    return ctx.building_levels.get(params[0], 0)


# Different weapons of one quality.
def _weapons_of_quality(ctx: Context, params: list, _target: int) -> int:    # cond_equip_quality_count (quality)
    return len({w["weapon_id"] for w in ctx.weapons if ctx.weapon_quality(w["weapon_id"]) == params[0]})


# Characters with at least this affection.
def _favored(ctx: Context, params: list, _target: int) -> int:    # cond_buddy_favor_level (affection)
    return sum(1 for character in ctx.owned if ctx.favor_level(character) >= params[0])


# Ancient Marks of at least this quality.
def _marks_of_quality(ctx: Context, params: list, _target: int) -> int:    # cond_puzzle_quality_count (quality)
    return sum(1 for mark in ctx.marks if mark.get("quality", 0) >= params[0])


# Building commissions of one type ever sent; type 0 counts every type.
def _dispatches(ctx: Context, params: list, _target: int) -> int:    # cond_building_task_count (type)
    kinds = [params[0]] if params[0] else ALL_DISPATCH_TYPES
    return sum(ctx.lookups.dispatch_total(kind) for kind in kinds)


# Whether the Core Area fixed stage has at least this many stars.
def _core_stage_stars(ctx: Context, params: list, _target: int) -> int:    # cond_week_acty_perpare_epi_star (stage, stars)
    from features.multiverse import rules as multiverse
    return 1 if len(multiverse.fixed_stars(multiverse.load(ctx.account_id), params[0])) >= params[1] else 0


# The most stars earned in one Core Area rotation.
def _core_rotation_stars(ctx: Context, _params: list, _target: int) -> int:    # cond_week_acty_pvp_fraction
    from features.multiverse import rules as multiverse
    return multiverse.best_cycle_stars(multiverse.load(ctx.account_id)["pvp"])


# Whether any support character is set.
def _support_set(ctx: Context, _params: list, _target: int) -> int:    # cond_set_assist_buddy_num
    return 1 if any(state_store.load_profile(ctx.account_id).get("assist_buddy_list") or []) else 0


# Tome of Fate compendium entries of one kind found.
def _compendium(ctx: Context, params: list, _target: int) -> int:    # cond_activity_curse_illustrated_count (kind)
    return len(state_store.get_curse_illustrated(ctx.account_id).get(int(params[0]), []))


# Resource stage clears of the listed material kinds.
def _material_clears(ctx: Context, params: list, _target: int) -> int:    # cond_material_page (kinds...)
    return sum(ctx.counters.get("mat_%d" % kind, 0) for kind in params if kind)


# Hub pictures owned.
def _pictures(ctx: Context, _params: list, _target: int) -> int:    # cond_chartlet_count
    return len(ctx.lookups.owned_pictures())


# Chests opened in one chapter episode.
def _chapter_chests(ctx: Context, params: list, _target: int) -> int:    # cond_episode_box (episode)
    return len(data.chapter_box_ids(params[0]) & ctx.opened_boxes)


# Building clues received; clue ids count up from 1.
def _clues(ctx: Context, _params: list, _target: int) -> int:    # cond_building_clue_count
    building = state_store.load_profile(ctx.account_id).get("building") or {}
    return max(0, int(building.get("clue_next_uuid", 1)) - 1)


# A check that reads one saved count, whose name may use the goal's parameters.
def _counter(name: str, *param_places: int) -> Callable:
    # The check for this count.
    def check(ctx: Context, params: list, _target: int) -> int:
        return ctx.counters.get(name % tuple(params[place] for place in param_places) if param_places else name, 0)
    return check


# A check shared with the new-player tasks, which already work out stage and score goals.
def _newbie(condition_type: int) -> Callable:
    # Asks the new-player task checker about this condition type.
    def check(ctx: Context, params: list, target: int) -> int:
        task = {"trackable": True, "type": condition_type, "value": target, "params": list(params)}
        return ctx.lookups.newbie_condition(task)[0]
    return check


# The Tome of Fate goals the fight server counts when a run is cleared.
# Each maps a condition type to a run statistic and how the goal's first parameter is compared with it.
TOME_CLEAR = {1157: ("dust", "ge"),          # cond_curse_get_coin_count: collected at least that much
              1159: ("groups", "in"),        # cond_curse_effect_count_win: won with that effect group
              1160: ("rare", "ge"),          # cond_curse_ornament_count_win: won with that many rare ornaments
              1161: ("maxfrag", "run")}      # cond_curse_equation_count_win: won runs with a completed fragment
# The count all "completed fragment" runs share.
MAX_FRAGMENT_RUNS = "tome_maxfrag_runs"


# Friends the account has: the length of its saved friend list.
def _friend_count(ctx: Context, _params: list, _target: int) -> int:    # cond_friend_count
    return len(state_store.load_profile(ctx.account_id).get("friend_list") or {})


# Condition type -> its check.
CHECKS = {
    1008: lambda ctx, p, v: ctx.lookups.seer_level(),                     # cond_player_lv_reach
    1016: _buddy_advance,
    1024: _newbie(1024),                                                  # cond_episode_had_pass
    1026: _weapon_level,
    1027: _spent,
    1028: _has_weapon,
    1032: _buddies_broken_through,
    1035: _weapons_broken_through,
    1036: _weapons_synchronized,
    1051: lambda ctx, p, v: len(ctx.owned),                               # cond_have_buddy_num
    1062: _quests,
    1063: _counter("first5"),                                             # cond_first_draw: a lucky first draw of a day
    1064: _counter("ten_same"),                                           # cond_ten_in_row_draw
    1067: _friend_count,
    1068: lambda ctx, p, v: 1 if any(ctx.buddy(b)["lv"] >= MAX_BUDDY_LV for b in ctx.owned) else 0,       # cond_max_buddy_count
    1069: lambda ctx, p, v: 1 if any(w["lv"] >= MAX_WEAPON_LV for w in ctx.weapons) else 0,              # cond_max_equip_count
    1070: lambda ctx, p, v: 1 if any(ctx.buddy(b)["advance"] >= MAX_ADVANCE for b in ctx.owned) else 0,  # cond_max_advance_count
    1074: _skill_levels,
    1075: _counter("hero_deaths"),                                        # cond_hero_dead
    1076: _counter("unscathed_%d", 0),                                    # cond_kill_monster_no_harm (enemy)
    1078: _counter("kills_by_kind_%d", 1),                                # cond_obj_kill_obj (_, object kind)
    1083: _newbie(1083),                                                  # cond_chapter_node_finish
    1086: _core_stage_stars,
    1087: _counter("unscathed_room_%d", 2),                               # cond_injure_pass_room (_, _, room)
    1088: _weapon_synchronized,
    1089: _counter("assist_borrowed"),                                    # cond_was_assist_buddy
    1090: _support_set,
    1102: _newbie(1102),                                                  # cond_infinite_episode_score
    1118: _compendium,
    1124: _power,
    1126: _core_rotation_stars,
    1127: _counter("merge"),                                              # cond_item_conflate_count
    1132: _building_level,
    1134: lambda ctx, p, v: ctx.mark_upgrades,                            # cond_puzzle_up_level
    1140: lambda ctx, p, v: ctx.draw_total,                               # cond_draw_count_history
    1142: _weapons_of_quality,
    1143: _chapter_chests,
    1144: _material_clears,
    1145: _favored,
    1146: _pictures,
    1147: lambda ctx, p, v: ctx.outfit_count,                             # cond_fashion_count
    1148: _marks_of_quality,
    1149: _counter("gift_sent"),                                          # cond_friend_present_reward
    1150: _dispatches,
    1151: _clues,
    1152: _counter("factory_%d", 0),                                      # cond_building_factory_output (material)
    1153: _newbie(1153),                                                  # cond_pass_boss_fight
    1154: _counter("tome_frag_activate"),                                 # cond_curse_bless_tree_count
    1155: _counter("tome_seg_upgrade"),                                   # cond_curse_upgrade_ability_count
    1156: _counter("tome_lost"),                                          # cond_curse_add_debuff_count
    1157: _counter("tomeclear_1157_%d", 0),                               # cond_curse_get_coin_count
    1158: _counter("tome_task_lv_%d", 0),                                 # cond_curse_mingame_star_count
    1159: _counter("tomeclear_1159_%d", 0),                               # cond_curse_effect_count_win
    1160: _counter("tomeclear_1160_%d", 0),                               # cond_curse_ornament_count_win
    1161: lambda ctx, p, v: 1 if ctx.counters.get(MAX_FRAGMENT_RUNS, 0) >= p[0] else 0,    # cond_curse_equation_count_win
    1162: _counter("unhit_%d_%d", 1, 0),                                  # cond_kill_monster_no_magic_id (attack, enemy)
}
# Condition types some achievement uses but no check covers; their progress stays 0.
UNTRACKED = sorted({achievement["type"] for achievement in data.ACHS.values()} - set(CHECKS))


# How far an achievement is. A condition without a check, or a check that fails, counts as 0.
def progress_of(ctx: Context, achievement: dict) -> int:
    check = CHECKS.get(achievement["type"])
    if check is None:
        return 0
    try:
        return int(check(ctx, achievement["params"], achievement["value"]) or 0)
    except Exception:
        return 0
