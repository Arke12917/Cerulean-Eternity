# The codec of the packed script arguments that scene calls carry.
# `pack` writes them for the client and `unpack` reads what the client sent.
# It is the "seri" format of the client's script runtime, whose rules were taken from real captured blobs.
# The netdisk blobs have the same format, which gate/netdisk_seri.py reads.
# A value is one tag byte, its type in the low 3 bits and a cookie in the high 5 bits, followed by what the type needs.

import struct

# The value types, as the low 3 bits of a tag byte; type 3 (a light userdata) never appears in the client's arguments.
TYPE_NIL = 0    # no value, which also ends a table's key and value pairs
TYPE_BOOLEAN = 1    # the cookie is the value
TYPE_NUMBER = 2    # the cookie says how many bytes the number takes
TYPE_SHORT_STRING = 4    # the cookie is the length, up to 31
TYPE_LONG_STRING = 5    # the cookie says how many bytes the length takes
TYPE_TABLE = 6    # the cookie is the length of the array part

# The cookies of a number: zero takes no bytes, the others name the width and the kind of the number that follows.
NUMBER_ZERO = 0    # the number zero, which needs nothing more
NUMBER_BYTE = 1    # an unsigned byte
NUMBER_WORD = 2    # an unsigned 16-bit number
NUMBER_DWORD = 4    # a signed 32-bit number, which is also where every negative number starts
NUMBER_QWORD = 6    # a signed 64-bit number
NUMBER_REAL = 8    # a double

# The cookies of a long string: the number of bytes its length takes.
LONG_STRING_WORD = 2    # a 16-bit length
LONG_STRING_DWORD = 4    # a 32-bit length

# The most that a cookie holds, being 5 bits; a short string and an array part cannot be longer.
COOKIE_MAX = 31
# The first length that a 16-bit length cannot hold; a text of this length or more takes a 32-bit length.
WORD_LIMIT = 0x10000

# The tiers an integer is tried against, smallest first: (cookie, struct format, lowest, highest).
# The byte and word tiers are unsigned, so a negative number goes straight to the signed dword tier.
_INT_TIERS = (
    (NUMBER_BYTE, ">B", 1, 0xFF),
    (NUMBER_WORD, ">H", 0x100, 0xFFFF),
    (NUMBER_DWORD, ">i", -2 ** 31, 2 ** 31 - 1),
    (NUMBER_QWORD, ">q", -2 ** 63, 2 ** 63 - 1),
)
# The struct format of each number cookie that has bytes after the tag; all are big-endian, as this build writes them.
_NUMBER_FORMATS = {NUMBER_BYTE: ">B", NUMBER_WORD: ">H", NUMBER_DWORD: ">i", NUMBER_QWORD: ">q", NUMBER_REAL: ">d"}


# The tag byte of a value of the type `kind` with the cookie `cookie`.
def _tag(kind: int, cookie: int = 0) -> bytes:
    return bytes([kind | (cookie << 3)])


# Appends the encoding of the integer `v` to the list of byte pieces `out`, in the smallest tier that holds it.
# A number beyond 64 bits is written as a double, which loses its low digits, as the old encoder did.
def _encode_int(v: int, out: list) -> None:
    if v == 0:
        out.append(_tag(TYPE_NUMBER, NUMBER_ZERO))
        return
    for cookie, fmt, lowest, highest in _INT_TIERS:
        if lowest <= v <= highest:
            out.append(_tag(TYPE_NUMBER, cookie))
            out.append(struct.pack(fmt, v))
            return
    out.append(_tag(TYPE_NUMBER, NUMBER_REAL))
    out.append(struct.pack(">d", float(v)))


# Appends the encoding of the bytes `data` to `out`: a short string, or a long one with a 16-bit or 32-bit length.
def _encode_bytes(data, out: list) -> None:
    if len(data) <= COOKIE_MAX:
        out.append(_tag(TYPE_SHORT_STRING, len(data)))
    elif len(data) < WORD_LIMIT:
        out.append(_tag(TYPE_LONG_STRING, LONG_STRING_WORD))
        out.append(struct.pack(">H", len(data)))
    else:
        out.append(_tag(TYPE_LONG_STRING, LONG_STRING_DWORD))
        out.append(struct.pack(">I", len(data)))
    out.append(data)


# Appends the encoding of the list or tuple `v` to `out`: its items as the array part, then a nil.
# The overflow form of an array of more than 31 items was never seen in real data, so such a list is refused.
def _encode_array(v, out) -> None:
    n = len(v)
    if n > COOKIE_MAX:
        raise NotImplementedError(
            f"seri.pack: array of {n} elements exceeds the verified "
            f"5-bit array-length cookie range (0-31); the overflow "
            f"sub-format was never observed in real captured data.")
    out.append(_tag(TYPE_TABLE, n))
    for item in v:
        _encode_value(item, out)
    out.append(_tag(TYPE_NIL))


# Appends the encoding of the dictionary `v` to `out`: no array part, its key and value pairs, then a nil.
def _encode_hash(v: dict, out: list) -> None:
    out.append(_tag(TYPE_TABLE, 0))
    for k, val in v.items():
        _encode_value(k, out)
        _encode_value(val, out)
    out.append(_tag(TYPE_NIL))


# Appends the encoding of the Python value `v` to the list of byte pieces `out`.
# A boolean is tested before an integer because it is one, and a text is written as its UTF-8 bytes.
def _encode_value(v, out) -> None:
    if v is None:
        out.append(_tag(TYPE_NIL))
    elif isinstance(v, bool):
        out.append(_tag(TYPE_BOOLEAN, 1 if v else 0))
    elif isinstance(v, int):
        _encode_int(v, out)
    elif isinstance(v, float):
        out.append(_tag(TYPE_NUMBER, NUMBER_REAL))
        out.append(struct.pack(">d", v))
    elif isinstance(v, (bytes, bytearray)):
        _encode_bytes(bytes(v), out)
    elif isinstance(v, str):
        _encode_bytes(v.encode("utf-8"), out)
    elif isinstance(v, (list, tuple)):
        _encode_array(v, out)
    elif isinstance(v, dict):
        _encode_hash(v, out)
    else:
        raise TypeError(f"seri.pack: unsupported Python type {type(v)!r} for value {v!r}")


# The packed bytes of the values `args`, one after the other, for a scene call's `pack_args`.
def pack(*args) -> bytes:
    out: list = []
    for a in args:
        _encode_value(a, out)
    return b"".join(out)


# The read position in an encoded blob.
class _Cursor:
    __slots__ = ("data", "pos")    # the two fields, declared so the cursor has no per-instance dictionary

    # `data` is the blob; reading starts at its first byte.
    def __init__(self, data: dict) -> None:
        self.data = data    # the bytes being read
        self.pos = 0    # the offset of the next byte to read

    # The next `n` bytes, moving on; a blob that ends sooner is refused, naming where.
    def read(self, n: int) -> bytes:
        chunk = self.data[self.pos:self.pos + n]
        if len(chunk) != n:
            raise ValueError(f"seri.unpack: truncated data, wanted {n} bytes at "
                             f"offset {self.pos}, only {len(chunk)} available")
        self.pos += n
        return chunk

    # Whether every byte has been read.
    def eof(self) -> bool:
        return self.pos >= len(self.data)


# The text of the bytes `raw`, or the bytes themselves when they are not UTF-8, which some binary arguments are.
def _text(raw) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw


# Reads the number that the cookie `cookie` describes from `cur`; a cookie the client never wrote is refused.
def _decode_number(cur: _Cursor, cookie: int) -> float:
    if cookie == NUMBER_ZERO:
        return 0
    if cookie not in _NUMBER_FORMATS:
        raise NotImplementedError(f"seri.unpack: unrecognized TYPE_NUMBER cookie {cookie}")
    fmt = _NUMBER_FORMATS[cookie]
    return struct.unpack(fmt, cur.read(struct.calcsize(fmt)))[0]


# Reads the long string from `cur` whose length takes the number of bytes that `cookie` names; any other cookie is refused.
def _decode_long_string(cur: _Cursor, cookie: int) -> str:
    if cookie == LONG_STRING_WORD:
        n = struct.unpack(">H", cur.read(2))[0]
    elif cookie == LONG_STRING_DWORD:
        n = struct.unpack(">I", cur.read(4))[0]
    else:
        raise NotImplementedError(
            f"seri.unpack: TYPE_LONG_STRING unexpected cookie {cookie} "
            f"(only the 2- and 4-byte big-endian length prefixes have "
            f"been observed)")
    return _text(cur.read(n))


# Reads the table from `cur` whose array part has `cookie` items, as a dictionary.
# The array items take the keys 1 and up, and the key and value pairs that follow end at the first nil key.
def _decode_table(cur: _Cursor, cookie: int) -> dict:
    result = {}
    arr = []
    for _ in range(cookie):
        arr.append(_decode_value(cur))
    if arr:
        for i, item in enumerate(arr, start=1):
            result[i] = item
    while True:
        key = _decode_value(cur)
        if key is None:
            break
        val = _decode_value(cur)
        result[key] = val
    return result


# Reads one value from `cur` by its tag byte; a type the client never writes is refused.
def _decode_value(cur: _Cursor):
    tag = cur.read(1)[0]
    typ = tag & 0x7
    cookie = tag >> 3
    if typ == TYPE_NIL:
        return None
    if typ == TYPE_BOOLEAN:
        return bool(cookie)
    if typ == TYPE_NUMBER:
        return _decode_number(cur, cookie)
    if typ == TYPE_SHORT_STRING:
        return _text(cur.read(cookie))
    if typ == TYPE_LONG_STRING:
        return _decode_long_string(cur, cookie)
    if typ == TYPE_TABLE:
        return _decode_table(cur, cookie)
    raise NotImplementedError(f"seri.unpack: unrecognized type tag {typ} (tag byte {typ | (cookie << 3)})")


# Every value of the packed blob `data`, in order, as a tuple.
# A text blob is read as the bytes of the same characters, as the client's text frames carry them, else as UTF-8.
def unpack(data) -> tuple:
    if isinstance(data, str):
        try:
            data = data.encode("latin-1")
        except UnicodeEncodeError:
            data = data.encode("utf-8")
    cur = _Cursor(data)
    values = []
    while not cur.eof():
        values.append(_decode_value(cur))
    return tuple(values)
