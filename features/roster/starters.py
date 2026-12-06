# The characters accounts start with, and those test accounts are given.

import gamedata
import state_store
from features.roster import data

STARTING_CHARACTERS = (1001001, 1001015)    # the two characters a new account starts with
# Extra weapons given to test accounts that own a backported character: character -> weapon items.
BACKPORT_WEAPONS = gamedata.table("cn_backport_extra_weapons")


# Gives a character with their blue weapon, if they have one.
def _give(account_id: str, character: int) -> bool:
    weapon = data.STARTER_WEAPONS.get(character)
    if weapon:
        state_store.unlock_buddy_with_starter_weapon(account_id, character, weapon)
    return bool(weapon)


# A new account's starting characters; accounts that own any character are left alone.
def give_starters(account_id: str) -> None:
    if state_store.list_owned_buddy_ids(account_id):
        return
    for character in STARTING_CHARACTERS:
        _give(account_id, character)


# Gives a test account every character, marking it so later additions reach it too.
# Not called by the server (on the list of unused things).
def give_full_roster(account_id: str) -> None:
    for row in data.CHARACTERS:
        _give(account_id, row["id"])
    state_store.update_profile(account_id, gm_roster=True)
    give_backported(account_id, force=True)


# Gives a test account (or any, with `force`) the backported characters it lacks, and their extra weapons.
def give_backported(account_id: str, force: bool = False) -> None:
    if not force and not state_store.load_profile(account_id).get("gm_roster"):
        return
    for character in data.BACKPORTED:
        if state_store.is_buddy_owned(account_id, character):
            continue
        if _give(account_id, character):
            print(f"[gate] granted CN-backport buddy {character} to account {account_id}", flush=True)
        else:
            print(f"[gate] WARNING: no blue weapon for backport buddy {character}; not granted", flush=True)
    _give_backport_weapons(account_id)


# The extra weapons of each owned backported character.
def _give_backport_weapons(account_id: str) -> None:
    for character, weapons in BACKPORT_WEAPONS.items():
        if not state_store.is_buddy_owned(account_id, character):
            continue
        owned = {instance["weapon_id"] for instance in state_store.list_instances(account_id).values()}
        for weapon in weapons:
            if weapon not in owned:
                number = state_store.add_instance(account_id, weapon, character)
                print(f"[gate] granted CN-backport weapon {weapon} (buddy {character}) instance {number} to "
                      f"account {account_id}", flush=True)
