# Writes the player's server address into the game's patched address bundle.
# That bundle is gameconfigs.prefab, file 6712a05740da999dbb9427c4fbb05d64.ab.
# That bundle is gameconfigs.prefab, file 6712a05740da999dbb9427c4fbb05d64.ab.
# The bundle's one big object holds the hotfix URL lists as serialized strings.
# An int32 length, the bytes, then zero padding to a multiple of 4.
# Our LAN-patched copies replace four of those fields (the primary and backup entry of both lists) by the server's URL.
# Every other string (the CDN lists that are not used, the telemetry hosts) stays as the game has it.
# Offsets are relative to the object's raw data; the file around it is rewritten by UnityPy in ops.apply_address.
from typing import List, Tuple
import re
import struct

# Address the dev LAN server had when the served bundles were built: the marker that finds the URL fields in a LAN-patched object.
LAN_PREFIX = b"https://192.168.0.115"
# Alignment of a serialized string field in Unity's format: its bytes are padded with zeros up to a multiple of this.
FIELD_ALIGN = 4


# The offset just after the serialized string field whose length word begins at `start`.
# The length word, the bytes, then the padding.
def _end(node: bytes, start: int) -> int:
    n = struct.unpack_from("<I", node, start)[0]
    return start + 4 + ((n + FIELD_ALIGN - 1) // FIELD_ALIGN) * FIELD_ALIGN


# `node` with the string fields whose length words are at `starts` (ascending offsets) replaced by `url`.
# The URL is the only input, so the same code serves every server address; the padding keeps the following fields aligned.
def apply(node: bytes, starts: List[int], url: str) -> bytes:
    u = url.encode("ascii")
    field = struct.pack("<I", len(u)) + u + b"\0" * ((-len(u)) % FIELD_ALIGN)
    out = bytearray()
    pos = 0
    for s in starts:
        out += node[pos:s] + field
        pos = _end(node, s)
    out += node[pos:]
    return bytes(out)


# The offsets of the string fields of a LAN-patched object whose value starts with `prefix`.
# Also the part after the host that they all share (":8444" and so on).
# Also the part after the host that they all share (":8444" and so on).
# Used when a payload is built.
# A mismatch (no field, or fields with different endings) means the object is not what the builder expects, so it stops.
def find_fields(patched: bytes, prefix: bytes = LAN_PREFIX) -> Tuple[List[int], str]:
    starts: List[int] = []
    suffixes = set()
    for m in re.finditer(re.escape(prefix), patched):
        s = m.start() - 4
        n = struct.unpack_from("<I", patched, s)[0] if s >= 0 else 0
        if n < len(prefix) or patched[m.start():m.start() + n][:len(prefix)] != prefix or m.start() + n > len(patched):
            continue
        suffixes.add(patched[m.start() + len(prefix):m.start() + n])
        starts.append(s)
    if not starts or len(suffixes) != 1:
        raise ValueError("the patched object has no (or inconsistent) server url fields: %r" % suffixes)
    return starts, suffixes.pop().decode("ascii")


# `https://<server><suffix>` for a bare host or IP.
# A value that already has a scheme (`https://host:port`) is taken as the whole URL.
# `suffix` is the port part the target's client expects (Global none, CN ":8444", hybrid iOS ":8443").
def server_url(server: str, suffix: str) -> str:
    server = server.strip().rstrip("/")
    return server if "://" in server else "https://" + server + suffix
