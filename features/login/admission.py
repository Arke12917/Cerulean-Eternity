# Whether an account may log in, and opening it. Each check gives 0 to go on, or the login refusal.

import time
from typing import Callable, Iterable, Optional

import account_auth
import account_store
from core import address_limits
from core.results import OK
from features.login import data, rules, throttle


# The game's files must be of the patch set the server expects for its build, when it expects one.
# `body` is the login message and `stamps` the set each build must have.
def check_res_version(stamps: dict, body: dict, log: Callable) -> int:
    channel = rules.client_channel(body.get("client_version", ""), body.get("package_name", ""))
    error = rules.res_version_error(stamps, channel, body.get("res_version"))
    if error:
        log(f"[gate] REFUSED login: {channel} game files are {body.get('res_version')!r}, the server expects {stamps[channel]!r}")
    return error


# A new account needs a usable name and room for one more account.
def check_name(account_id: str, log: Callable) -> int:
    store = account_store.get_store()
    if store.exists(account_id):
        return OK
    if not account_store.valid_name(account_id):
        log(f"[gate] REFUSED login: invalid account name {account_id!r}")
        return rules.INVALID_NAME
    if store.count() >= store.max_accounts:
        log(f"[gate] REFUSED login for new account_id={account_id}: account limit {store.max_accounts} reached")
        return rules.ACCOUNT_LIMIT_REACHED
    return OK


# A name that belongs to no account is only made into one after the player confirmed it in the game ("Account not found, create a new one?").
# `body` is the login message; the game sets the confirmation field on the second attempt.
def check_new_account_confirmed(account_id: str, body: dict, log: Callable) -> int:
    if account_store.get_store().exists(account_id) or body.get("xign_cookie") == rules.CREATE_CONFIRMED:
        return OK
    log(f"[gate] login for unknown account_id={account_id}: asking the player to confirm a new account")
    return rules.ACCOUNT_NOT_FOUND


# The password hash must match the account's, or is saved for an account without one.
def check_password(account_id: str, token: Optional[str], log: Callable) -> int:
    log(f"[gate] login token shape for account_id={account_id}: {rules.password_shape(token)}")
    allowed, error, saved = account_auth.check_login(account_id, token)
    if not allowed:
        reason = "wrong password" if error == account_auth.ERR_BAD_PASSWORD else "no password sent"
        log(f"[gate] REFUSED login for account_id={account_id}: {reason}")
        return error
    if saved:
        log(f"[gate] password saved for new account_id={account_id}")
    return OK


# Too many players online refuses everyone else.
def check_room(account_id: str, online: int, log: Callable) -> int:
    if online >= account_store.MAX_ONLINE:
        log(f"[gate] REFUSED login for account_id={account_id}: {account_store.MAX_ONLINE} accounts already online")
        return rules.SERVER_BUSY
    return OK


# Creates the account if it is new, and takes it into use. Returns (refusal, account, whether it is new).
def open_account(account_id: str, log: Callable) -> tuple:
    store = account_store.get_store()
    new = False
    try:
        if not store.exists(account_id):
            try:
                store.create(account_id)
                new = True
                log(f"[gate] new account {account_id!r} -> uuid {store.uuid_of(account_id)}")
            except FileExistsError:
                pass    # created at the same moment by another login of the name
            except account_store.AccountLimitReached:
                log(f"[gate] REFUSED login for new account_id={account_id}: account limit reached")
                return rules.ACCOUNT_LIMIT_REACHED, None, False
        return OK, store.acquire(account_id), new
    except account_store.AccountMissing:
        log(f"[gate] REFUSED login for account_id={account_id}: account data missing on disk")
        return rules.ACCOUNT_DATA_MISSING, None, False


# The key under which wrong passwords of one account are counted.
def _account_lock_key(account_id: str) -> str:
    return "account:" + account_id


# The key under which wrong passwords from one address are counted.
def _address_lock_key(address: str) -> str:
    return "address:" + address_limits.address_key(address)


# Too many wrong passwords from the account or from the address locks the login for a while, before any password is checked.
# Checking first also keeps a guessing run from costing the server the slow password hash each time.
# An address in `unlimited` (see address_limits.is_exempt) is never locked, only its accounts are.
def check_lockout(account_id: str, address: str, unlimited: Iterable[str], log: Callable) -> int:
    now = time.monotonic()
    keys = [_account_lock_key(account_id)]
    if not address_limits.is_exempt(address, unlimited):
        keys.append(_address_lock_key(address))
    wait = max(throttle.LOCKS.remaining(key, now) for key in keys)
    if wait > 0:
        log(f"[gate] REFUSED login for account_id={account_id} from {address}: locked for another {int(wait)} s after wrong passwords")
        return rules.LOGIN_LOCKED
    return OK


# A new account from an address that already made its share of accounts is refused for good.
# An account that exists is not counted: this only limits making accounts.
def check_address_accounts(account_id: str, address: str, unlimited: Iterable[str], log: Callable) -> int:
    store = account_store.get_store()
    if store.exists(account_id) or address_limits.is_exempt(address, unlimited):
        return OK
    if not throttle.address_accounts(store.base).has_room(address_limits.address_key(address)):
        log(f"[gate] REFUSED login for new account_id={account_id}: {address} already made its {data.ACCOUNTS_PER_ADDRESS} accounts")
        return rules.ADDRESS_ACCOUNT_LIMIT
    return OK


# Notes the result of a login for the lock: a wrong password counts against the account and the address, a login that went through clears the account.
# `error` is what the checks gave, 0 for a login that was let in.
def note_login_result(account_id: str, address: str, unlimited: Iterable[str], error: int) -> None:
    now = time.monotonic()
    if error == account_auth.ERR_BAD_PASSWORD:
        throttle.LOCKS.record_failure(_account_lock_key(account_id), now)
        if not address_limits.is_exempt(address, unlimited):
            throttle.LOCKS.record_failure(_address_lock_key(address), now)
    elif error == OK:
        throttle.LOCKS.clear(_account_lock_key(account_id))


# Notes that `address` made the new account `account_id`, for the limit on accounts per address.
# An address in `unlimited` is not recorded.
def note_new_account(account_id: str, address: str, unlimited: Iterable[str]) -> None:
    if not address_limits.is_exempt(address, unlimited):
        throttle.address_accounts(account_store.get_store().base).record(address_limits.address_key(address), account_id)
