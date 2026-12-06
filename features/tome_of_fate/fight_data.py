# The Tome of Fate tables the fight server uses: debuffs, events, ornaments, cards, shops, tasks and phrases.
# All come from the game's own tables, copied into gate/data. A file that cannot be read empties its tables.

import os
import re

import gamedata


# Reads the named data files, then builds `tables` from them.
# On any error, `fallback` is used instead, and the warning says what stops working.
def _load(files: tuple, tables, fallback, lost: str):
    try:
        return tables(*[gamedata.read_json(os.path.join(gamedata.DATA_DIR, name)) for name in files])
    except Exception as error:
        print(f"[fs] WARNING: could not load {', '.join(files)}: {error}; {lost}", flush=True)
        return fallback


# Keys of a JSON object as numbers, which JSON cannot hold.
def _numbered(rows: dict) -> dict:
    return {int(key): row for key, row in rows.items()}


# Lost Value is the run's curse meter. The most debuffs it can add at once, from the game's own run code.
DEBUFF_LIMIT = 4
# Debuffs (id -> row with its effect, group and weight) and the debuff groups with their limits.
DEBUFFS, DEBUFF_GROUPS = _load(
    ("curse_effect.json", "curse_group.json"),
    lambda effects, groups: ({int(row["Id"]): row for row in effects["effects"]}, groups["group"]),
    ({}, {"Group": [], "MaxValue": [5], "MaxLevelBuffId": None}), "runs get no debuffs")


# The event cards: their events, options and groups, plus the ids of events that can be drawn.
# Only groups the game shows ("Ifshow") are drawn from; the others are special or test groups.
def _events(raw: dict) -> tuple:
    groups = _numbered(raw["groups"])
    pool = [event for group in groups.values() if group.get("Ifshow") for event in group.get("EventId") or []]
    return _numbered(raw["events"]), _numbered(raw["options"]), groups, pool


EVENTS, EVENT_OPTIONS, EVENT_GROUPS, EVENT_POOL = _load(    # event card content
    ("curse_event_data.json",), _events, ({}, {}, {}, []), "event cards will be empty")
# What each event option does, and the battle buffs those effects give.
OPTION_EFFECTS, OPTION_BUFFS = _load(
    ("curse_option_effect.json",),
    lambda raw: (_numbered(raw["option_effect"]), _numbered(raw["battle_buff"])), ({}, {}),
    "event options will have no effects")
# Per phrase (the run's skills) and grade, the magic that carries the grade's effect.
PHRASE_UPGRADES = _load(("curse_ability_upgrade.json",), lambda raw: _numbered(raw["ability_upgrade"]), {},
                        "phrase grades will have no effect")
ORNAMENT_SLOTS = 20    # the game gives a run this many ornament slots
# Ornaments, their main buffs, the ornament pools that offer them and each card's pool.
ORNAMENTS, ORNAMENT_BUFFS, ORNAMENT_POOLS, CARD_ORNAMENTS = _load(
    ("curse_ornament_data.json", "curse_ornament_pool.json", "curse_card_ornament.json"),
    lambda data, pools, cards: (_numbered(data["ornaments"]), _numbered(data["main_buffs"]),
                                {int(key): row[0] for key, row in pools["ornament_pool"].items()},
                                {int(key): int(value) for key, value in cards["card_ornament"].items()}),
    ({}, {}, {}, {}), "ornaments will be missing")

# The game's kind numbers for event option effects: 3 changes Lost Value by the amount in the option's text.
OPTION_CHANGES_LOST_VALUE = 3
# The three ways an option's text states a Lost Value change. The amount sits in a different place in each.
LOST_VALUE_BY = re.compile(r"(Reduce|Increase) Lost Value by (\d+)", re.IGNORECASE)    # "Reduce ... by 2"
LOST_VALUE_GAIN = re.compile(r"Gain (\d+) Lost Value", re.IGNORECASE)                # "Gain 2 Lost Value"
LOST_VALUE_SIGNED = re.compile(r"Lost Value ([+-])(\d+)", re.IGNORECASE)              # "Lost Value +2"

# Rest ("Recuperation") cards: each option, and each card group's steps in order.
RECUPERATION_OPTIONS, RECUPERATION_GROUPS = _load(
    ("curse_recuperation_data.json",),
    lambda raw: (_numbered(raw["recuperation"]), _numbered(raw["groups"])), ({}, {}), "rest cards will be empty")
# The game's option types on rest cards.
REST_GET_ORNAMENTS = 3         # "Explore": pick one of the ornaments offered from the pool in its argument
REST_UPGRADE_RANDOM = 4        # "Study": pick one of a few listed phrases to upgrade
REST_UPGRADE_CHOSEN = 5        # "Final Preparation": upgrade any owned phrase, for Light Dust
REST_LOWER_LOST_VALUE = 6      # "Concentrate": lower Lost Value by the amount in its argument
REST_REVIVE_HERO = 8           # revive a fallen hero, for Light Dust
REST_HEAL_HERO = 9             # heal a living hero, for Light Dust


# The shops: each shop's refresh rules and slots, and the blessing each slot needs (0 for always open).
def _shops(raw: dict) -> tuple:
    shops = {int(key): {"RefreshCnt": shop.get("RefreshCnt", 0), "RefreshCost": shop.get("RefreshCost", 0),
                        "RefreshItem": shop.get("RefreshItem", 0), "slots": _numbered(shop["slots"])}
             for key, shop in raw["shop"].items()}
    return shops, {int(key): int(slot.get("BlessId") or 0) for key, slot in raw["slot"].items()}


# The shop cards' shops, and the blessing each of their slots needs.
SHOPS, SHOP_SLOT_BLESSINGS = _load(("curse_new_shop.json",), _shops, ({}, {}), "shop cards will be empty")
# The game's numbers for what a shop slot sells and what it costs.
SHOP_SELLS_PHRASE = 1      # a phrase, from a phrase drop pool
SHOP_SELLS_ORNAMENT = 2    # an ornament, from an ornament pool
SHOP_COSTS_ITEM = 1        # paid with an item, such as Light Dust
SHOP_COSTS_LOST_VALUE = 2  # paid by gaining Lost Value

# Task cards: the tasks and the groups they are offered from.
TASK_CARDS, TASK_GROUPS = _load(
    ("curse_task_card.json",), lambda raw: (_numbered(raw["task_card"]), _numbered(raw["task_card_group"])),
    ({}, {}), "task cards will be empty")
TASK_CONDITIONS = _load(    # what each task counts
    ("curse_task_conditions.json",), lambda raw: _numbered(raw["conditions"]), {}, "tasks will never complete")
TASK_BUFFS = _load(    # the battle buffs some task rewards give
    ("curse_task_reward_buffs.json",), lambda raw: _numbered(raw["buffs"]), {}, "task buffs will be missing")
TASK_BUFF_DROPS_PHRASE = 47    # the battle buff type that drops a phrase from the pool in its argument
# Task 9 says "Consume 500 Light Dust" but its game condition counts Light Dust gained.
# The task's text was chosen over the condition, so it counts Light Dust spent. (On the hardcoded tables list.)
TASK_COUNTER_OVERRIDES = {9: "spent_item:500001"}
# The game's task reward types this server handles.
REWARD_LOWER_LOST_VALUE = 3
REWARD_AWARD = 5           # an item; with no count, that many of Echo of Blessings
REWARD_ORNAMENT_POOL = 6   # a pick from an ornament pool
REWARD_BUFF = 7            # a battle buff
ECHO_OF_BLESSINGS_ITEM = 29    # the item an award with no count pays

# The phrase drop pools and the phrases.
PHRASE_DROPS, PHRASES = _load(
    ("curse_ability_data.json",), lambda raw: (_numbered(raw["ability_drop"]), _numbered(raw["ability"])),
    ({}, {}), "phrases will not drop")
MAIN_SCHOOL = 1            # the game's sect type for the run's first school
SUB_SCHOOL = 2             # and for its other schools
PHRASES_ADDED = 1          # the "update_reason" the game expects when phrases are added
# How much more often the starting school's phrases are drawn. The game only says the odds go up, so this number is a guess.
# (On the hardcoded tables list.)
SCHOOL_BOOST = 2
# Light Dust given for clearing a card, by card type: battle 1, elite 2, boss 4. (On the hardcoded tables list.)
CLEAR_LIGHT_DUST = {1: 120, 2: 160, 4: 200}
# Ornaments that count as harmful for Darius's Scepter besides ornament group 1: "Repayment Notice".
SCEPTER_EXTRA_HARMFUL = {666065}
