# Looking up other players' accounts: their ids, names and whether they are online.

from typing import Optional

import account_registry
import account_store
import clock
import state_store

# The avatar (item id) shown for an account that has not picked one.
DEFAULT_AVATAR = 700051
# Accounts whose names start with this are the server's own and are never shown to players.
HIDDEN_PREFIX = "__"
# What the game calls the player id of an unknown account: none.
NO_UUID = 0
# "Last logout" sent for an offline account with no recorded logout; not 0, because 0 means online.
LONG_AGO = 1


# The player id (the number the game shows and sends) of `account_id`, or NO_UUID.
def uuid_of(account_id: str) -> int:
    uuid = account_store.get_store().uuid_of(account_id)
    return uuid if uuid is not None else NO_UUID


# Whether players may see this account.
def _visible(account_id: str) -> bool:
    return not str(account_id).startswith(HIDDEN_PREFIX)


# The names of all accounts players may see.
def all_accounts() -> list:
    return [name for name in account_store.get_store().names() if _visible(name)]


# The account with this player id, or None. `uuid` may be any value a message sent.
def account_by_uuid(uuid: int) -> Optional[str]:
    try:
        uuid = int(uuid)
    except (TypeError, ValueError):
        return None
    name = account_store.get_store().name_of(uuid)
    return name if name is not None and _visible(name) else None


# The name other players see: the chosen nickname, or the account name.
# Without a `profile` it uses the loaded account, then the account index, so that no file has to be read.
def display_name(account_id: str, profile: Optional[dict] = None) -> str:
    if profile is not None:
        return str(profile.get("nickname") or account_id)
    store = account_store.get_store()
    loaded = store.loaded.get(str(account_id))
    if loaded is not None:
        return str(loaded.profile.get("nickname") or account_id)
    summary = store.summary(account_id)
    return summary["display_name"] if summary else str(account_id)


# The account's game server connection, or None when it is offline.
def online_gate(account_id: str):
    entry = account_registry.REGISTRY.get(account_id)
    return entry.gate_session if entry is not None else None


# The last-online value the game expects: 0 for online now, otherwise the time of the last logout.
def offline_time(account_id: str, profile: dict) -> int:
    if online_gate(account_id) is not None:
        return 0
    return int(profile.get("last_logout_time") or LONG_AGO)


# Saves that the account logged out now.
def mark_logout(account_id: str) -> None:
    state_store.update_profile(account_id, last_logout_time=int(clock.time()))
