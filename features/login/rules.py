# What the login message tells the server, and the answer that refuses it.

from typing import Optional
from core import daily_reset

LOGIN_PROTO_ID = 100    # the login message's number, answered before encryption starts
# The login refusals the game shows a message for.
ACCOUNT_LIMIT_REACHED = 90004    # no room for another account
ACCOUNT_DATA_MISSING = 90005     # the account is listed but its files are gone
INVALID_NAME = 90006             # the name cannot be used
SERVER_BUSY = 90007              # too many players online
FILES_OUT_OF_DATE = 90008        # the game's files are of another patch set than the server expects
LOGIN_LOCKED = 90009             # too many wrong passwords from the account or the address: locked for a while (data.LOCKOUT_SECONDS)
ACCOUNT_NOT_FOUND = 90012       # the name belongs to no account: the player must confirm making a new one first (90010 is the address limit, 90011 is gate/net_recovery.py's
                                # reconnect refusal; the client asks "create a new account?" for this number alone, so it must not be shared)
# Sent in the login field `xign_cookie` (unused here) once the player agreed to make a new account.
CREATE_CONFIRMED = "create-account-confirmed"
ADDRESS_ACCOUNT_LIMIT = 90010    # this address already made its share of accounts (data.ACCOUNTS_PER_ADDRESS)
PASSWORD_HASH_LENGTH = 32        # the game sends a password as a 32 character hash


# Which build of the game is logging in, from its version text and package name.
# "ios" is the hybrid build, "cn" Chinese Android and "global" Global Android; otherwise "unknown".
def client_channel(client_version: str, package_name: str) -> str:
    if "CNiOS" in client_version or "GLiOS" in client_version:
        return "ios"
    if "CNAndroid" in client_version or "blackbeacon.cn" in package_name:
        return "cn"
    return "global" if "GLAndroid" in client_version else "unknown"


# Whether a game build that reports the patch set `reported` may log in, given the set each build must have in `stamps`.
# It gives the refusal, or 0. A build `stamps` does not name is not checked, so an empty `stamps` checks nothing.
def res_version_error(stamps: dict, channel: str, reported: Optional[str]) -> int:
    expected = stamps.get(channel)
    if expected is None or reported == expected:
        return 0
    return FILES_OUT_OF_DATE


# What the log may say about the password sent: never the whole hash.
def password_shape(token: Optional[str]) -> str:
    if isinstance(token, str) and len(token) == PASSWORD_HASH_LENGTH:
        return f"{token[:4]}... len={len(token)} (a hash, not the password)"
    return f"len={len(token) if isinstance(token, str) else None} (no password hash)"


# The answer refusing a login with `error`. `address` is the game's own address.
def refusal(error: int, address: str) -> dict:
    return {"errcode": error, "uuid": 0, "server_dh_key": "", "recover_session": 0, "is_new_role": False,
            "ip": address, "daily_reset_hour": daily_reset.RESET_HOUR}
