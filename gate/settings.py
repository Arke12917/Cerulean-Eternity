# Settings of this installation: defaults, overridden by an optional settings.json beside server.py.

import json
import os

from core import address_limits

# The optional file beside server.py where one installation changes the defaults.
_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "settings.json")
# Every setting there is, with the value used when settings.json does not give one.
_DEFAULTS = {
    # Address the game is told to connect to. 127.0.0.1 reaches only this computer; for a phone, set its network address.
    "public_host": "127.0.0.1",
    # Port for login and menus. The game is told the port, so any free one works; 8888 is this project's choice.
    "gate_port": 8888,
    # Port for battles, also told to the game: this project's choice, the number after gate_port.
    "fight_port": 8889,
    # The patch set each game build must have, as {"global": "stamp", "cn": "stamp", "ios": "stamp"}.
    # A game build that reports another set is refused at login with error 90008, so it is told to run the installer.
    # Empty (the default) checks nothing.
    "res_version_stamps": {},
    # Addresses that the limits never apply to (connections per address, accounts per address, the lock after wrong passwords).
    # Private networks and this computer are never limited anyway; list the owner's own public address here to make test accounts freely.
    "unlimited_addresses": [],
}


# The defaults, overridden by settings.json if there is one.
# An unknown name stops the server, so a misspelled setting is not silently ignored.
def _load() -> dict:
    try:
        with open(_PATH, encoding="utf-8-sig") as handle:
            chosen = json.load(handle)
    except FileNotFoundError:
        return dict(_DEFAULTS)
    unknown = sorted(set(chosen) - set(_DEFAULTS))
    if unknown:
        raise ValueError("unknown setting(s) in settings.json: %s" % ", ".join(unknown))
    return {**_DEFAULTS, **chosen}


_VALUES = _load()                             # the settings in effect, read once at start
PUBLIC_HOST = _VALUES["public_host"]          # see "public_host" above
GATE_PORT = _VALUES["gate_port"]              # see "gate_port" above
FIGHT_PORT = _VALUES["fight_port"]            # see "fight_port" above
RES_VERSION_STAMPS = _VALUES["res_version_stamps"]    # see "res_version_stamps" above
FIGHT_ADDRESS = "%s:%d" % (PUBLIC_HOST, FIGHT_PORT)    # "address:port", the form the game receives for battles
# The addresses the limits never apply to, as the keys the limits count under (see "unlimited_addresses" above).
UNLIMITED_ADDRESSES = frozenset(address_limits.address_key(a) for a in _VALUES["unlimited_addresses"])
