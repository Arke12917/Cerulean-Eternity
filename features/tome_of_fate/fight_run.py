# One fight's Tome of Fate run, which is the sum of its cards, loadout, Light Dust and saved state.

from typing import TYPE_CHECKING
from features.tome_of_fate import fight_data as tome_fight

from features.tome_of_fate.fight_cards import TomeCards
from features.tome_of_fate.fight_ornaments import TomeOrnaments
from features.tome_of_fate.fight_phrases import TomePhrases
from features.tome_of_fate.fight_dust import TomeDust
from features.tome_of_fate.fight_save import TomeSave
from core.router import Router

if TYPE_CHECKING:
    from fighted import Session as FightSession


# The Tome of Fate run of one fight connection.
class TomeFight(TomeCards, TomeOrnaments, TomePhrases, TomeDust, TomeSave):
    # `fight` is the fight session whose run this is.
    # Each group of state is declared by its own method, so the constructor reads as the list of what a run holds.
    def __init__(self, fight: "FightSession") -> None:
        self._fight = fight    # the fight session this belongs to
        self._init_run()
        self._init_cards()
        self._init_drops()
        self._init_ornaments()
        self._init_restore()

    # The totals of the run: its floor, Lost Value, debuffs, rounds and what it gained.
    def _init_run(self) -> None:
        self._curse_ring_floor_idx = 1    # the floor of the stage the run is on, from 1; a stage starts on its first floor
        self._curse_ring_value = 0    # the run's Lost Value, which turns into debuffs as it grows; a run starts with none
        self._curse_ring_debuffs = []    # the ids of the debuffs the run holds, the newest last; a run starts with none
        self._curse_ring_remodel_used = 0    # how many phrases the run has reforged, against the stage's limit; none at the start
        self._curse_ring_live_cards = None    # the ids of the cards still on the board; None until the first board of a floor is made
        self._curse_ring_live_cards_floor = None    # the floor the live cards belong to, so a new floor is noticed; None until the first board
        self._curse_ring_fight_round = 0    # how many card fights the run has won, which the game shows as rounds and the gift picks use as a seed; none at the start
        self._curse_ring_run_settled = False    # whether the run's result was already saved, so it is saved once only; not before the final leader falls
        self._curse_run_stats = {"dust": 0, "ornaments": 0}    # what the run gained, for the clear achievements: the Light Dust and the ornaments; nothing at the start
        self._curse_ring_last_gain = 0    # how many debuffs the last settling gained, which a picked gift ornament may still be owed; none at the start
        self._curse_ring_next_drop_uuid = 1    # the uuid the next drop gets; they start at 1 and rise so no two drops share one
        self._curse_ring_dead_heroes = set()    # the uuids of the heroes that died in the run, which a revive or a restore needs; none at the start

    # The cards of the floor's board and what each holds: events, offers, rests, shops and tasks.
    def _init_cards(self) -> None:
        self._curse_ring_card_events = {}    # the event each event card shows, by card id; drawn when a floor's board is made
        self._curse_ring_used_events: set = set()    # the events already shown in this run, so the draw prefers new ones; none at the start
        self._curse_ring_card_offers: dict = {}    # the phrase offer each card holds, by card id; none until a card offers one
        self._curse_ring_offer_card = None    # the card whose phrase offer is open now; None when no offer is open
        self._curse_ring_card_recup = {}    # the state of each rest card (group, step and options with their uses), by card id; made with the floor's board
        self._curse_ring_card_shop = {}    # the state of each shop card (goods and refreshes used), by card id; made with the floor's board
        self._curse_ring_card_tasks = {}    # the tasks each task card offers, by card id; picked with the floor's board
        self._curse_ring_accepted_tasks: dict = {}    # the tasks the player accepted, with their state and the count they started from, by task id; none at the start
        self._curse_ring_task_counts: dict = {}    # how much of each task goal the run has counted so far, by goal key; none at the start
        self._curse_ring_fight_damaged = False    # whether the player was hit in the current card fight, which a no-damage task needs; reset when a card is opened
        self._curse_ring_enemy_uuids = set()    # the uuids of the enemies of the current card fight, so their defeats are counted; none before a fight
        self._curse_ring_break_rolled: set = set()    # the cards whose ornament damage was rolled, so each card rolls once; none at the start
        self._curse_ring_pending_removal = None    # a card that is cleared but still waits for its pick before leaving the board; None when none waits

    # The drops and offers that are open: phrases, ornaments, inlays and the buffs shown with them.
    def _init_drops(self) -> None:
        self._curse_ring_pending_pickups: dict = {}    # the Light Dust drops sent but not yet picked up, by drop uuid; their amount is credited when sent
        self._curse_ring_push_debuffs = None    # the debuffs the game keeps showing until the card leaves the board; None to show the real ones
        self._curse_ring_value_pending = False    # whether a Lost Value change waits to be sent when the card leaves the board; not at the start
        self._curse_ring_tome_applied = None    # the (magic, stacks) of the Tome stacks effect cast now; None when none is
        self._curse_ring_offer_buffs: dict = {}    # the buff row shown with each open phrase drop, by drop uuid; none at the start
        self._curse_ring_card_ornaments: dict = {}    # the ornament offer each card holds, by card id; none until a card offers one
        self._curse_ring_ornament_card = None    # the card whose ornament offer is open now; None when no offer is open
        self._curse_ring_owned_abilities: dict = {}    # the phrases the run holds with their grades, by phrase id; none at the start
        self._curse_ring_sect_order: list = []    # the schools the run has met in order, which the game lists them in; none at the start
        self._curse_ring_pending_drops: dict = {}    # the open phrase drops, by drop uuid; none at the start
        self._curse_ring_pending_ornament_drops: dict = {}    # the open ornament drops with their offered ornaments, by drop uuid; none at the start
        self._curse_ring_pending_inlay: dict = {}    # the ornaments found with every slot full, waiting for the slot to replace, by drop uuid; none at the start

    # The ornament slots, the effects they cast now and the stage skill the run holds.
    def _init_ornaments(self) -> None:
        self._ld_law_applied = None    # the Law ornament effect applied now, as (slot, buff, magic, level); None when none is
        self._ld_backup_applied = None    # the Backup Supplies effect applied now, as (magic, level); None when none is
        self._curse_ring_ornament_slots = [None] * tome_fight.ORNAMENT_SLOTS    # the ornament in each slot, None for an empty one; every slot is empty at the start, and the stage has this many
        self._curse_ring_broken_slots: set = set()    # the slots (from 1) whose ornament is broken and so gives no effect; none at the start
        self._curse_ring_uses_left: dict = {}    # the uses left of each limited-use ornament, by slot, as [ornament, uses]; none at the start
        self._stat_magics_applied = {}    # the stat ornament magics cast now, by magic id with the level; none at the start
        self._curse_ring_magic_on = {}    # the magic cast for each ornament slot, by slot, so it can be aborted; none at the start
        self._curse_ring_stage_skill = None    # the skill the stage gives the player; None until the stage grants it
        self._curse_ring_stage_school = None    # the school of the stage skill, shown as the main school; None until the stage grants it
        self._curse_ring_stage_level = 1    # the level of the stage skill, raised as leaders are cleared; the skill starts at level 1
        self._curse_ring_leaders_cleared: set = set()    # the floors whose leader is cleared, so the stage skill is upgraded once for each; none at the start

    # The state of restoring a saved run and of the timed casts that follow a restore.
    def _init_restore(self) -> None:
        self._curse_restore_done = False    # whether the restore of a saved run was tried, so it is tried once only; not at the start
        self._curse_restored = False    # whether a saved run was restored, which lets the run be saved again; not at the start
        self._curse_quick_seeded = False    # whether a quick stage was started from the player's saved build; not at the start
        self._curse_before_fight_synced = False    # whether the Lost Value of a restored run was sent at the first card; not at the start
        self._curse_quick_fight_start = None    # when a quick fight began, for its clear time; None before it begins
        self._curse_quick_light_dust = None    # the Light Dust a quick stage starts with, kept in its saved build; None when the save holds none
        self._curse_recast_due_at = None    # when the run's magics are cast again after a restore; None when none is due
        self._curse_recast_pending = False    # whether the run's magics must be cast again once the scene is ready; not at the start
        self._curse_hp_pushed_early = False    # whether the saved hero HP was sent before the scene loaded, so it is sent once; not at the start
        self._curse_combo_restore_pending = False    # whether the saved combo meter still has to be cast back; not at the start
        self._ult_refresh_pending = set()    # the heroes whose ultimate was pushed short and needs a refresh cast; none at the start
        self._ult_refresh_due_at = None    # when the ultimate refresh is due; None when none is
        self._curse_link_restore = None    # the saved combo link state to restore, as the snapshot keeps it; None when none was saved

    # Tells `router` which messages this feature answers.
    def register(self, router: Router) -> None:
        router.add("c2gs_curse_select_equation", self._on_curse_select_equation)
        router.add("c2gs_curse_refresh_equation", self._on_curse_select_equation)
        router.add("c2gs_curse_select_branch", self._on_curse_select_equation)
        router.add("c2gs_curse_try_select_card", self._on_curse_try_select_card)
        router.add("c2gs_request_remove_card", self._on_request_remove_card)
        router.add("c2gs_report_fight_add_curse", self._on_report_fight_add_curse)
        router.add("c2gs_curse_skip_card", self._on_curse_skip_card)
        router.add("c2gs_select_event_option", self._on_select_event_option)
        router.add("c2gs_mosaic_ability_by_drop", self._on_mosaic_ability_by_drop)
        router.add("c2gs_battle_curse_repeat_ability", self._on_battle_curse_repeat_ability)
        router.add("c2gs_refresh_ability_drop_list", self._on_refresh_ability_drop_list)
        router.add("c2gs_pick_up_drop", self._on_pick_up_drop)
        router.add("c2gs_remove_buff", self._on_remove_buff)
        router.add("c2gs_flush_buff_ability_drop", self._on_flush_buff_ability_drop)
        router.add("c2gs_mosaic_ornamens_by_drop", self._on_mosaic_ornamens_by_drop)
        router.add("c2gs_select_buff_ornament", self._on_select_buff_ornament)
        router.add("c2gs_inlaid_ornaments", self._on_inlaid_ornaments)
        router.add("c2gs_use_recuperation_func", self._on_use_recuperation_func)
        router.add("c2gs_curse_recuperation_next_step", self._on_curse_recuperation_next_step)
        router.add("c2gs_curse_buy_shop_good", self._on_curse_buy_shop_good)
        router.add("c2gs_curse_refresh_shop_good", self._on_curse_refresh_shop_good)
        router.add("c2gs_accept_curse_task", self._on_accept_curse_task)
        router.add("c2gs_get_task_reward", self._on_get_task_reward)
        router.add("c2gs_select_buff_ability", self._on_select_buff_ability)
        router.add("c2gs_curse_enter_door", self._on_curse_enter_door)
