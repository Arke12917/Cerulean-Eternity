# The lists of players the friend screen shows: friends, blocked, requests, search results and suggestions.

from typing import Optional
import random

import account_store
from core import directory
from features.friends import cards, relations

# Suggested players per refresh (the game's system_commcfg).
SUGGESTION_COUNT = 10


# An account's saved data without creating it, or None.
def _profile(account_id: str):
    account = account_store.get_store().try_get(account_id)
    return account.profile if account is not None else None


# (account, profile) for each id that still belongs to a visible account.
def _known(uuids):
    for uuid in uuids:
        account = directory.account_by_uuid(uuid)
        profile = _profile(account) if account else None
        if profile is not None:
            yield account, profile


# (friend cards, blocked players' cards).
def friends_and_blocked(me: str) -> tuple[list, list]:
    mine = _profile(me) or {}
    friends = [cards.friend_card(mine, account, profile) for account, profile in _known(mine.get("friend_list") or {})]
    blocked = [cards.player_card(mine, account, profile) for account, profile in _known(mine.get("friend_blacklist") or [])]
    return friends, blocked


# The waiting requests, newest first.
# One whom this player also asked shows as "applied"; the game accepts those by itself at login.
def requests(me: str) -> list:
    mine = _profile(me) or {}
    result = []
    for uuid, asked_at in sorted((mine.get("friend_apply_in") or {}).items(), key=lambda item: -int(item[1])):
        for account, profile in _known([uuid]):
            card = cards.player_card(mine, account, profile, asked_at=asked_at)
            asked_them = int(uuid) in (mine.get("friend_apply_out") or [])
            card["friend_status"] = relations.APPLIED if asked_them else relations.APPLY
            result.append(card)
    return result


# Players with this id or exactly this nickname (either case), without the player and those who block them.
def search(me: str, uuid: int = 0, name: str = "") -> list:
    mine = _profile(me) or {}
    matches = []
    if uuid:
        account = directory.account_by_uuid(uuid)
        if account:
            matches.append(account)
    if name:
        wanted = str(name).lower()
        for account, entry in list(account_store.get_store().index["accounts"].items()):
            visible = not account.startswith(directory.HIDDEN_PREFIX)
            if entry.get("nickname_lc") == wanted and visible and account not in matches:
                matches.append(account)
    found = []
    for account in matches:
        if account == me:
            continue
        profile = _profile(account)
        if profile is None or relations.blocks(profile, directory.uuid_of(me)):
            continue
        found.append(cards.player_card(mine, account, profile))
    return found


# One player's card, or None if the id is unknown.
def card_of(me: str, their_uuid) -> Optional[dict]:
    for account, profile in _known([their_uuid]):
        return cards.player_card(_profile(me) or {}, account, profile)
    return None


# A random handful of players who are not friends, not blocked and not blocking.
def suggestions(me: str) -> list:
    mine = _profile(me) or {}
    skip = set(int(uuid) for uuid in (mine.get("friend_blacklist") or []))
    names = [account for account in directory.all_accounts()
             if account != me and directory.uuid_of(account) not in skip
             and str(directory.uuid_of(account)) not in (mine.get("friend_list") or {})]
    random.shuffle(names)
    result = []
    for account in names:
        profile = _profile(account)
        if profile is None or relations.blocks(profile, directory.uuid_of(me)):
            continue
        result.append(cards.player_card(mine, account, profile))
        if len(result) >= SUGGESTION_COUNT:
            break
    return result
