# Retrieval on the game server: runs draws, gives what they drop, and sends the banners.

from typing import Callable, NamedTuple, Optional

import clock
import state_store
from core import daily_reset, item_ids
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from features.retrieval import rules
from features.achievements import rules as achievements

# "Refused". Not in the game's error table, so the game only sees a failure.
REFUSED = 1
# "Not enough keys". Also not in the game's error table.
NOT_ENOUGH_KEYS = 2
# The achievement checked after every draw.
DRAW_ACHIEVEMENT = 1063
# A ten-draw with at least this many of one item earns a hidden achievement.
SAME_ITEM_COUNT = 5
# The achievement counters for that and for a lucky first draw of the day.
TEN_SAME_COUNTER = "ten_same"
LUCKY_FIRST_DRAW_COUNTER = "first5"    # the achievement rules know both counters by these names
# How many draws make a ten-draw.
TEN_DRAWS = 10


# What Retrieval uses of other features.
class RetrievalServices(NamedTuple):
    weapon_catalog: dict                 # weapon item id -> its game data (quality, wielder)
    starter_weapons: dict                # character id -> the weapon a new character arrives with
    new_character_rewards: Callable      # (character id): achievements that a first copy unlocks
    update_achievements: Callable        # re-checks the given achievements
    battle_pass_draws: Callable          # (count): counts draws for the battle pass tasks
    push_tasks: Callable                 # resends the task list, which has "draw N times" tasks
    push_bag: Callable                   # resends the bag
    push_resources: Callable             # resends currency amounts
    push_resource: Callable              # resends one currency by item id
    push_characters: Callable            # resends the character list
    push_outfits: Callable               # resends owned outfits
    push_weapons: Callable               # resends owned weapons
    push_avatars: Callable               # resends the avatars, which owning a character unlocks


# One player's Retrieval screen.
class Retrieval:
    # `player` is the connection; `services` is what draws need from inventory, characters, achievements and tasks.
    def __init__(self, player: Connection, services: RetrievalServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # the parts of other features a draw touches

    # Tells `router` which messages are Retrieval's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_draw", self._on_draw)
        router.add("c2gs_set_choose_pool_draw_id", self._on_set_choice)
        router.add("c2gs_select_draw_buddy", self._on_pick_reward)

    # Sends every banner and the used timed free draws, at login. An error is only logged.
    def push_banners(self) -> None:
        if not self._player.account_id:
            return
        try:
            self._player.push("gs2c_draw_group_list", rules.group_list_body(self._player.account_id))
            self._push_free_draws()
            self._player.log("[gate] pushed gs2c_draw_group_list + gs2c_free_draw_data")
        except Exception as error:
            self._player.log(f"[gate] retrieval push failed: {error}")

    # Client messages

    # Draws on one banner: checks the keys, gives every drop, then updates the game. The answer comes last, after the pushes.
    def _on_draw(self, request: Request) -> None:
        pool_id = request.body.get("draw_pool_id")
        size_index = request.body.get("cnt_index") or 1
        state = rules.load(self._player.account_id)
        refusal, rolled = rules.draw(state, pool_id, size_index)
        if refusal:
            self._player.log(f"[gate] c2gs_draw refused pool={pool_id} idx={size_index}: {refusal}")
            self._player.reply(request, {"errcode": REFUSED})
            return
        key, price = rolled["cost"]
        if price and state_store.get_res_amounts(self._player.account_id).get(key, 0) < price:
            self._player.log(f"[gate] c2gs_draw refused pool={pool_id}: need {price} of item {key}")
            self._player.reply(request, {"errcode": NOT_ENOUGH_KEYS})
            return
        if price:
            state_store.add_res_amount(self._player.account_id, key, -price)
        results, duplicates, new_characters, got_weapons = self._give_drops(rolled["leaves"])
        update = rules.finish(state, pool_id, results, free=rolled["free"])
        rules.save(self._player.account_id, state)
        self._send_draw_changes(key, rolled["free"])
        self._count_achievements(rolled, results)
        self._services.update_achievements({DRAW_ACHIEVEMENT})
        self._services.battle_pass_draws(len(results))
        self._services.push_tasks()
        if got_weapons or new_characters:
            self._services.push_weapons()
        if new_characters:
            self.push_new_characters()
        self._player.reply(request, {"errcode": OK, "draw_result": results, "extra_item_list": duplicates, **update})
        self._player.log(f"[gate] c2gs_draw pool={pool_id} idx={size_index} cost={key}x{price} free={rolled['free']} "
                         f"results={[result['id'] for result in results]} extras={duplicates}")

    # Saves the target chosen on a choose banner.
    def _on_set_choice(self, request: Request) -> None:
        state = rules.load(self._player.account_id)
        pool_id = request.body.get("draw_pool_id")
        choice = request.body.get("draw_popl_choose_id") or rules.NO_CHOICE    # "popl" is the game's own spelling
        refusal = rules.set_choose(state, pool_id, choice)
        if not refusal:
            rules.save(self._player.account_id, state)
        self._player.reply(request, {"errcode": REFUSED if refusal else OK})
        self._player.log(f"[gate] {request.name} pool={pool_id} choose={choice} err={refusal}")

    # Takes a "pick a character" reward. The character is given before the answer, as the server always has.
    def _on_pick_reward(self, request: Request) -> None:
        state = rules.load(self._player.account_id)
        reward_id, buddy_id = request.body.get("id"), request.body.get("select_buddy_id")
        refusal = rules.select_reward_check(state, reward_id, buddy_id)
        if not refusal:
            state["selected"].append(reward_id)
            rules.save(self._player.account_id, state)
            is_new, _duplicate = self._give_character(buddy_id)
            self._services.push_bag()
            self._services.push_resources()
            if is_new:
                self.push_new_characters()
                self._services.push_weapons()
        self._player.reply(request, {"errcode": REFUSED if refusal else OK})
        self._player.log(f"[gate] {request.name} reward={reward_id} buddy={buddy_id} err={refusal}")

    # Giving drops

    # Gives every drop. Returns (results for the game, what duplicates turned into, any new character, any weapon).
    def _give_drops(self, leaves: list) -> tuple[list, list, bool, bool]:
        owned_weapons = {weapon["weapon_id"] for weapon in state_store.list_instances(self._player.account_id).values()}
        seen_weapons: set = set()
        results, duplicates = [], []
        new_characters = got_weapons = False
        for index, (item_id, count) in enumerate(leaves, 1):
            is_new = False
            if rules.is_buddy(item_id):
                is_new, duplicate = self._give_character(item_id)
                new_characters = new_characters or is_new
                if duplicate:
                    duplicates.append(self._duplicate_entry(duplicate, index))
            elif item_id in self._services.weapon_catalog:
                self._give_weapon(item_id)
                is_new = item_id not in owned_weapons and item_id not in seen_weapons
                seen_weapons.add(item_id)
                got_weapons = True
            elif item_id <= item_ids.LAST_CURRENCY_ID:    # no banner drops these today (on the list of unused things)
                state_store.add_res_amount(self._player.account_id, item_id, count)
            else:
                state_store.add_bag_item(self._player.account_id, item_id, count)
            results.append({"id": item_id, "cnt": count, "new": is_new})
        return results, duplicates, new_characters, got_weapons

    # Gives `item_id` if it is a character, from any reward. Returns None for other items, else what `_give_character` does.
    def give_if_character(self, item_id: int) -> Optional[tuple]:
        return self._give_character(item_id) if rules.is_buddy(item_id) else None

    # Sends what a new character changes: the character list, their outfits and the avatars they unlock.
    def push_new_characters(self) -> None:
        self._services.push_characters()
        self._services.push_outfits()
        self._services.push_avatars()

    # A new character, with their starter weapon, or the duplicate rewards. Returns (is new, (form, forms, marks) or None).
    def _give_character(self, buddy_id: int) -> tuple[bool, Optional[tuple]]:
        account_id = self._player.account_id
        if not state_store.is_buddy_owned(account_id, buddy_id):
            starter = self._services.starter_weapons.get(buddy_id)
            if starter:
                state_store.unlock_buddy_with_starter_weapon(account_id, buddy_id, starter)
            else:
                state_store.update_buddy_progress(account_id, buddy_id)
            self._services.new_character_rewards(buddy_id)
            return True, None
        owned_forms = (state_store.get_bag_items(account_id).get(rules.form_item(buddy_id)) or {}).get("count", 0)
        form, forms, marks = rules.duplicate_rewards(buddy_id, owned_forms)
        if forms:
            state_store.add_bag_item(account_id, form, forms)
        state_store.add_res_amount(account_id, rules.MARKS_ITEM, marks)
        return False, (form, forms, marks)

    # How a duplicate is shown beside draw number `index`: the form item, or the marks when the form is maxed.
    @staticmethod
    def _duplicate_entry(duplicate: tuple, index: int) -> dict:
        form, forms, marks = duplicate
        if forms:
            return {"id": form, "count": forms, "index": index}
        return {"id": rules.MARKS_ITEM, "count": marks, "index": index}

    # Gives a weapon, plus the currency its quality pays.
    def _give_weapon(self, item_id: int) -> None:
        data = self._services.weapon_catalog[item_id]
        state_store.add_instance(self._player.account_id, item_id, data["buddy_id"])
        payment = rules.WEAPON_SEALS.get(data["quality"])
        if payment:
            state_store.add_res_amount(self._player.account_id, payment[0], payment[1])

    # Helpers

    # Sends the used timed free draws.
    def _push_free_draws(self) -> None:
        self._player.push("gs2c_free_draw_data", {"free_draw": rules.free_body(rules.load(self._player.account_id))})

    # Resends what a draw changed: timed free draws (if used), the bag and the currencies it spends or pays.
    def _send_draw_changes(self, key: int, free: Optional[tuple]) -> None:
        if free and free[0] == "limited":
            self._push_free_draws()
        self._services.push_bag()
        self._services.push_resources()
        for currency in {key, rules.MARKS_ITEM, rules.SEALS_ITEM}:
            self._services.push_resource(currency)

    # The two draw achievements: many copies of one item in a ten-draw, and a lucky first draw of the day.
    # Lucky means a top-quality character that no guarantee forced.
    def _count_achievements(self, rolled: dict, results: list) -> None:
        account_id = self._player.account_id
        if len(results) >= TEN_DRAWS:
            counts: dict[int, int] = {}
            for result in results:
                counts[result["id"]] = counts.get(result["id"], 0) + 1
            if max(counts.values()) >= SAME_ITEM_COUNT:
                achievements.bump(account_id, TEN_SAME_COUNTER)
        if achievements.note_first_draw(account_id, daily_reset.day_index(int(clock.time()))):
            for (item_id, _count), forced in zip(rolled["leaves"], rolled["forced"]):
                stars = rules.BUDDY_QUALITY.get(item_id, rules.DEFAULT_BUDDY_QUALITY)
                if rules.is_buddy(item_id) and stars >= rules.TOP_QUALITY and not forced:
                    achievements.bump(account_id, LUCKY_FIRST_DRAW_COUNTER)
                    break
