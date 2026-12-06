# Account passwords: salted hashes of the hash the client sends.

from typing import Optional
import hashlib, hmac, json, os, re, secrets, threading, time
import gamedata

# The error code that the game shows as a wrong password.
ERR_BAD_PASSWORD = 90002
# The error code that the game shows when the login carries no usable password.
ERR_NO_PASSWORD = 90003
# The file with a salt and a hash for each account.
_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "account_auth_store.json")
# The rounds of the key derivation, which make a stolen file slow to guess against.
_ITER = 120_000
# What the game sends in place of the password: 32 hexadecimal characters of a hash.
_HASH_RE = re.compile(r"^[0-9a-fA-F]{32}$")
# Keeps two logins from reading and writing the file at once.
_lock = threading.Lock()


# Whether passwords are checked at all; setting BEACON_REQUIRE_PASSWORD to 0 turns the check off.
def _enabled() -> bool:
    return os.environ.get("BEACON_REQUIRE_PASSWORD", "1") != "0"


# The stored accounts, empty when the file does not exist; a read that fails is tried again a few times.
def _load() -> dict:
    for attempt in range(5):
        try:
            return gamedata.read_json(_PATH)
        except FileNotFoundError:
            return {}
        except OSError:
            time.sleep(0.02 * (attempt + 1))
    return {}


# Writes the accounts through a temporary file, so that a crash never leaves half a file.
def _save(data: dict) -> None:
    tmp = _PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    for attempt in range(5):
        try:
            os.replace(tmp, _PATH)
            return
        except OSError:
            time.sleep(0.02 * (attempt + 1))
    os.replace(tmp, _PATH)


# The hash that is stored for `client_hash` with the salt `salt_hex`, so the file holds nothing usable on the wire.
def _derive(client_hash: str, salt_hex: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", client_hash.lower().encode("ascii"), bytes.fromhex(salt_hex), _ITER).hex()


# Whether the account `account_id` may log in with the hash `token`, as (allowed, error code, whether it is new).
# An account with no record is new: the password it logs in with is saved.
# A login that carries no valid hash is refused, even for a new account.
def check_login(account_id: str, token: Optional[str]) -> tuple:
    if not _enabled():
        return True, 0, False
    if not isinstance(token, str) or not _HASH_RE.match(token):
        return False, ERR_NO_PASSWORD, False
    with _lock:
        data = _load()
        rec = data.get(account_id)
        if rec is None:
            salt = secrets.token_hex(16)
            data[account_id] = {"salt": salt, "hash": _derive(token, salt), "created": int(time.time())}
            _save(data)
            return True, 0, True
        if hmac.compare_digest(rec["hash"], _derive(token, rec["salt"])):
            return True, 0, False
        return False, ERR_BAD_PASSWORD, False


if __name__ == "__main__":
    import tempfile
    _PATH = os.path.join(tempfile.mkdtemp(), "t.json")
    h1, h2 = "A" * 32, "b" * 32
    assert check_login("x", None) == (False, ERR_NO_PASSWORD, False)
    assert check_login("x", "short") == (False, ERR_NO_PASSWORD, False)
    assert check_login("x", h1) == (True, 0, True)
    assert check_login("x", h1.lower()) == (True, 0, False)
    assert check_login("x", h2) == (False, ERR_BAD_PASSWORD, False)
    assert check_login("x", None) == (False, ERR_NO_PASSWORD, False)
    assert check_login("y", h2) == (True, 0, True)
    assert "A" * 32 not in open(_PATH).read() and "a" * 32 not in open(_PATH).read()
    print("account_auth self-test ok")
