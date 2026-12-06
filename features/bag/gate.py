# The bag on the game server: the combine and use messages.

from typing import Callable, NamedTuple

from core import item_ids
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from features.achievements import rules as achievement_rules
from features.bag import rules

# The "refused" answer. Only 0 is in the game's error table, so the game shows no message.
REFUSED = 1
# The achievement count of combines.
COMBINE_COUNTER = "merge"


# What the bag uses of other features.
class BagServices(NamedTuple):
    grant_items: Callable       # gives reward items and shows them
    push_items: Callable        # (item ids): sends their new amounts, and deletes the used up ones
    push_resource: Callable     # (currency id): sends a currency's new amount
    push_character: Callable    # (character): resends one character
    push_voices: Callable       # resends voice lines, which affection levels unlock
    count_combines: Callable    # (times): the battle pass combine tasks


# One player's bag.
class Bag:
    # `player` is the connection; `services` is what the bag uses of others.
    def __init__(self, player: Connection, services: BagServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # rewards and pushes

    # Tells `router` which messages are the bag's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_combine_items", self._on_combine)
        router.add("c2gs_use_items", self._on_use)

    # Combines materials by a recipe `num` times, crafting lower tiers it lacks first (the combine window sends only the top recipe).
    def _on_combine(self, request: Request) -> None:
        recipe_id = request.body.get("cid")
        times = int(request.body.get("num") or 1)
        error_number = OK
        if recipe_id not in rules.RECIPES or times <= 0:
            error_number = REFUSED
            self._player.log(f"[gate] {request.name}: unknown recipe {recipe_id}")
        elif self._player.account_id:
            error_number = self._combine(request.name, recipe_id, times)
        self._player.reply(request, {"errcode": error_number})

    # Does the crafts of a combine, or refuses it. Returns the error number.
    def _combine(self, name: str, recipe_id: int, times: int) -> int:
        steps = rules.plan_crafts(self._player.account_id, recipe_id, times)
        short = rules.shortfall(self._player.account_id, steps)
        if short:
            self._player.log(f"[gate] {name} REFUSED recipe={recipe_id} num={times} steps={steps}: need {short[1]}x item "
                             f"{short[0]}, has {short[2]}")
            return REFUSED
        gains, taken = rules.use_materials(self._player.account_id, steps)
        self._services.grant_items(gains)
        self._push_taken(taken)
        self._services.count_combines(times)
        achievement_rules.bump(self._player.account_id, COMBINE_COUNTER, times)
        self._player.log(f"[gate] {name} OK recipe={recipe_id} num={times} steps={steps} -> {gains}")
        return OK

    # Tells the game the new amounts of the materials a combine used: a bag item by an update (or its deletion), a currency by its own push.
    def _push_taken(self, taken: list) -> None:
        self._services.push_items([item for item in taken if item > item_ids.LAST_CURRENCY_ID])
        for item in taken:
            if item <= item_ids.LAST_CURRENCY_ID:
                self._services.push_resource(item)

    # Uses items: gifts raise a character's affection, crates give their awards, other items are simply used up.
    # A failure is only logged.
    def _on_use(self, request: Request) -> None:
        entries = ((request.body or {}).get("consume_list") or {}).get("item_list") or []
        error_number = OK
        try:
            gifts, character, others, crates = rules.split_items(self._player.account_id, entries)
            if others:
                error_number = self._use_up(others)
            if crates:
                error_number = self._open(crates, error_number)
            if gifts and character:    # gifts naming no character are ignored
                error_number = self._give(gifts, character, error_number)
            elif not others and not crates:
                self._player.log(f"[gate] {request.name}: no recognized item in {entries} (uuid not owned?) -- plain ack only")
        except Exception as error:
            self._player.log(f"[gate] c2gs_use_items failed: {error}")
        self._player.reply(request, {"errcode": error_number})

    # Opens crates and gives and shows what is in them. Returns the error number, `earlier` if they opened.
    def _open(self, crates: list, earlier: int) -> int:
        rewards = rules.open_crates(self._player.account_id, crates)
        if rewards is None:
            self._player.log(f"[gate] c2gs_use_items REFUSED: crates {crates} (not held, over the limit or an award not in the crate)")
            return REFUSED
        self._services.grant_items(rewards)
        self._services.push_items(list(dict.fromkeys(crate_id for crate_id, _count, _pick in crates)))
        self._player.log(f"[gate] c2gs_use_items: opened crates {crates} -> {rewards} for {self._player.account_id}")
        return earlier

    # Uses up items other than gifts. Returns the error number.
    def _use_up(self, items: dict) -> int:
        short = rules.use_up(self._player.account_id, items)
        if short:
            self._player.log(f"[gate] c2gs_use_items REFUSED: need {short[1]}x item {short[0]}, has {short[2]}")
            return REFUSED
        self._services.push_items(list(items))
        self._player.log(f"[gate] c2gs_use_items: generically consumed {items} for {self._player.account_id}")
        return OK

    # Gives gifts and sends the new affection. Returns the error number, `earlier` if they worked.
    def _give(self, gifts: dict, character, earlier: int) -> int:
        result = rules.give_gifts(self._player.account_id, character, gifts)
        if result is None:
            self._player.log(f"[gate] c2gs_use_items: gift consume failed (insufficient owned count) for {gifts}")
            return REFUSED
        added, old_level, level, experience = result
        self._services.push_items(list(gifts))
        self._services.push_character(character)
        if level > old_level:
            self._services.push_voices()
        self._player.log(f"[gate] c2gs_use_items: gave {gifts} to buddy {character} for {self._player.account_id} -- "
                         f"+{added} favor exp, lv {old_level}->{level} exp={experience}")
        return earlier
