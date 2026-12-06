# What one network address may hold open at the same time, shared by the game listeners and the update server.

import ipaddress
import threading
import time
from typing import Dict, Iterable, Set


# The most connections one address may hold on one listener (gate, fight), the server owner's choice of 2026-12-05.
# A player holds one gate and one fight connection and each listener counts on its own, so 4 players can share an address.
CONNECTIONS_PER_ADDRESS = 4

# The same limit for the update server: the game asks for the descriptor and the manifest, a few at a time.
# It is 16 because the game may open several requests at once and each lasts a moment; this is this project's own estimate.
UPDATE_CONNECTIONS_PER_ADDRESS = 16

# Seconds a connection may stay silent before it has logged in, so a socket that never says anything frees its thread quickly.
# It is 15 because the game sends its login straight after connecting; it is this project's own choice.
PRE_LOGIN_TIMEOUT = 15

# Seconds a logged in connection may stay silent; the game's heartbeat keeps a live one far below this.
LOGGED_IN_TIMEOUT = 120

# Seconds between two log lines about refused connections of the same address, so a flood does not flood the log.
REFUSAL_LOG_INTERVAL = 60.0

# The most addresses whose refusal times are remembered; past it the list is cleared, which only repeats a log line.
MAX_LOGGED_ADDRESSES = 10000

# The bits of an IPv6 address that name one home or device: everything after the first 64 belongs to that one network.
IPV6_NETWORK_BITS = 64


# The key under which an address is counted: an IPv4 address as it is, an IPv6 address as its /64 network.
# An IPv4 address written as IPv6 (::ffff:a.b.c.d) counts as the IPv4 address.
# Text that is not an address is its own key.
def address_key(host: str) -> str:
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network("%s/%d" % (ip, IPV6_NETWORK_BITS), strict=False).network_address)
    return str(ip)


# Whether an address is never limited: this computer, a private network (a LAN test), or one the owner listed in `extra`.
# `extra` holds address keys (see address_key).
def is_exempt(host: str, extra: Iterable[str] = ()) -> bool:
    key = address_key(host)
    if key in extra:
        return True
    try:
        ip = ipaddress.ip_address(key)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private


# Counts the connections each address holds open and refuses one more once the limit is reached.
class ConnectionCap:
    # `limit` is the most connections per address; `exempt` the address keys that are never limited.
    def __init__(self, limit: int, exempt: Iterable[str] = ()) -> None:
        self.limit = limit    # the most connections one address may hold at the same time
        self._exempt: Set[str] = set(exempt)    # address keys that are never limited
        self._lock = threading.Lock()    # the accept loop and the connection threads count at the same time
        self._open: Dict[str, int] = {}    # address key -> connections it holds now
        self._logged_at: Dict[str, float] = {}    # address key -> when a refusal of it was last logged

    # Takes up one connection of `host`; False when it already holds the limit and must be refused.
    def enter(self, host: str) -> bool:
        if is_exempt(host, self._exempt):
            return True
        key = address_key(host)
        with self._lock:
            if self._open.get(key, 0) >= self.limit:
                return False
            self._open[key] = self._open.get(key, 0) + 1
            return True

    # Gives back the connection that `enter` took up, once the connection has ended.
    def leave(self, host: str) -> None:
        if is_exempt(host, self._exempt):
            return
        key = address_key(host)
        with self._lock:
            left = self._open.get(key, 0) - 1
            if left > 0:
                self._open[key] = left
            else:
                self._open.pop(key, None)

    # Whether a refusal of `host` is worth a log line now: the first one, then one per REFUSAL_LOG_INTERVAL.
    def should_log_refusal(self, host: str) -> bool:
        key = address_key(host)
        now = time.monotonic()
        with self._lock:
            if len(self._logged_at) > MAX_LOGGED_ADDRESSES:
                self._logged_at.clear()
            if now - self._logged_at.get(key, -REFUSAL_LOG_INTERVAL) < REFUSAL_LOG_INTERVAL:
                return False
            self._logged_at[key] = now
            return True
