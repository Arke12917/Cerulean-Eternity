# A binary delta of one byte string against another (a chunk of the player's original game pack -> the patched chunk).
# It is pure Python, so the same code runs on a desktop and in the Android app.
# A delta holds the SHA-1 of the base and of the result.
# So a wrong base, or a wrong result, is caught and never silently accepted.
# Only bytes the base cannot supply are stored: nothing of the base itself is in a delta, only references into it.
# Format (after zlib): magic, base sha1 (20 bytes), target sha1 (20 bytes), then operations until the end.
# An operation is a varint tag.
# With bit 0 set it is a copy: offset = next varint, length = tag >> 1.
# Otherwise it is an insert: length = tag >> 1, then that many literal bytes.
# A varint is little-endian base-128.
from typing import Dict, List, Tuple
import hashlib
import zlib

# First bytes of every delta, to tell a delta from other data.
MAGIC = b"CD1"
# Bytes hashed to find candidate matches in the base: a short key keeps the index small and still finds most real matches.
WINDOW = 8
# A match shorter than this costs more than its literals would, so it is not used.
MIN_COPY = 12
# Base positions tried per window: a limit that keeps worst cases fast.
# It is not a rule, and the result is the same on every machine.
MAX_CANDIDATES = 64
# Bytes of a SHA-1 digest, and the offset where the operations start (the magic and the two digests).
DIGEST_SIZE = 20
# The offset in a delta where the operations start: after the magic and the two digests.
OPS_START = len(MAGIC) + 2 * DIGEST_SIZE
# zlib level of the finished delta: the highest, because deltas are stored in a downloaded payload.
COMPRESS_LEVEL = 9
# A varint stores 7 bits per byte; the top bit says another byte follows.
VARINT_BITS = 7
# The top bit of a varint byte: set when another byte follows.
VARINT_MORE = 0x80
# The low seven bits of a varint byte, which carry the number.
VARINT_MASK = 0x7F


# Raised when a delta does not fit its base, is not a delta, or builds the wrong result.
class DeltaError(Exception):
    pass


# Appends the number `n` to the bytearray `out` as a varint.
def _put(out: bytearray, n: int) -> None:
    while n >= VARINT_MORE:
        out.append((n & VARINT_MASK) | VARINT_MORE)
        n >>= VARINT_BITS
    out.append(n)


# The varint at `pos` of `buf` and the position after it.
def _get(buf: bytes, pos: int) -> Tuple[int, int]:
    n = shift = 0
    while True:
        b = buf[pos]
        pos += 1
        n |= (b & VARINT_MASK) << shift
        if b < VARINT_MORE:
            return n, pos
        shift += VARINT_BITS


# For every WINDOW-byte string of `base`, the first MAX_CANDIDATES positions it starts at.
def _index_base(base: bytes) -> Dict[bytes, List[int]]:
    index: Dict[bytes, List[int]] = {}
    for i in range(len(base) - WINDOW + 1):
        bucket = index.setdefault(base[i:i + WINDOW], [])
        if len(bucket) < MAX_CANDIDATES:
            bucket.append(i)
    return index


# (length, offset) of the longest match of `target` at `i` among the base positions `candidates`; (0, 0) when none.
def _best_match(base: bytes, target: bytes, i: int, candidates: List[int]) -> Tuple[int, int]:
    best_len = best_off = 0
    n = len(target)
    for j in candidates:
        k = WINDOW
        while i + k < n and j + k < len(base) and target[i + k] == base[j + k]:
            k += 1
        if k > best_len:
            best_len, best_off = k, j
    return best_len, best_off


# The delta bytes that turn `base` into `target`.
def make(base: bytes, target: bytes) -> bytes:
    index = _index_base(base)
    ops = bytearray()
    lit_start = i = 0
    n = len(target)
    while i < n:
        best_len, best_off = _best_match(base, target, i, index.get(target[i:i + WINDOW], []))
        if best_len >= MIN_COPY:
            if i > lit_start:
                _put(ops, (i - lit_start) << 1)
                ops.extend(target[lit_start:i])
            _put(ops, (best_len << 1) | 1)
            _put(ops, best_off)
            i += best_len
            lit_start = i
        else:
            i += 1
    if n > lit_start:
        _put(ops, (n - lit_start) << 1)
        ops.extend(target[lit_start:n])
    head = MAGIC + hashlib.sha1(base).digest() + hashlib.sha1(target).digest()
    return zlib.compress(head + bytes(ops), COMPRESS_LEVEL)


# The target bytes that `delta` builds from `base`; raises DeltaError for a wrong base, a damaged delta or a wrong result.
def apply(base: bytes, delta: bytes) -> bytes:
    raw = zlib.decompress(delta)
    if raw[:len(MAGIC)] != MAGIC:
        raise DeltaError("not a chunk delta")
    if raw[len(MAGIC):len(MAGIC) + DIGEST_SIZE] != hashlib.sha1(base).digest():
        raise DeltaError("the original chunk is not the one this delta was made for")
    out = bytearray()
    pos = OPS_START
    while pos < len(raw):
        tag, pos = _get(raw, pos)
        if tag & 1:
            off, pos = _get(raw, pos)
            out += base[off:off + (tag >> 1)]
        else:
            out += raw[pos:pos + (tag >> 1)]
            pos += tag >> 1
    if hashlib.sha1(out).digest() != raw[len(MAGIC) + DIGEST_SIZE:OPS_START]:
        raise DeltaError("the rebuilt chunk is wrong")
    return bytes(out)
