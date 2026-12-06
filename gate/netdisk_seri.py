# Decoder for the settings blobs the client saves on the server.

import struct


# The saved settings blob cannot be decoded.
class SeriError(ValueError):
    pass


# The value stored in a settings blob that the game saved with its packer.
# Only the first value is read, and raises SeriError when the blob is damaged.
def unpack(data: dict):
    value, pos = _value(data, 0)
    return value


# Reads the number that follows a tag with the cookie `cookie` at `pos`, giving the number and the position after it.
# The cookie says how it is stored: 0 zero, 1 a byte, 2 a word, 4 a signed dword, 6 a signed qword and 8 a double.
# The game writes the numbers with the high byte first, and a double that is a whole number below 2^53 becomes an int.
def _number(data: dict, pos: int, cookie: int) -> tuple:
    if cookie == 0:
        return 0, pos
    sizes = {1: ("B", 1), 2: (">H", 2), 4: (">i", 4), 6: (">q", 8), 8: (">d", 8)}
    if cookie not in sizes:
        raise SeriError("bad number cookie %d at %d" % (cookie, pos))
    fmt, n = sizes[cookie]
    if pos + n > len(data):
        raise SeriError("truncated number at %d" % pos)
    v = struct.unpack(fmt, data[pos:pos + n])[0]
    if cookie == 8 and v == int(v):
        v = int(v) if abs(v) < 2 ** 53 else v
    return v, pos + n


# Reads the value that starts at `pos`, giving it and the position after it.
# The tag byte holds the type in its low 3 bits and the cookie in the high 5.
# The types are nil, boolean, number, short string, long string and table; a table is its array part, then key and value pairs.
# A table ends with a nil key, and the cookie 31 says that its array length follows as a number.
def _value(data: dict, pos: int) -> tuple:
    if pos >= len(data):
        raise SeriError("truncated at %d" % pos)
    tag = data[pos]
    pos += 1
    typ, cookie = tag & 7, tag >> 3
    if typ == 0:
        return None, pos
    if typ == 1:
        return bool(cookie), pos
    if typ == 2:
        return _number(data, pos, cookie)
    if typ == 4:
        end = pos + cookie
        if end > len(data):
            raise SeriError("truncated string at %d" % pos)
        return data[pos:end].decode("utf-8", "replace"), end
    if typ == 5:
        n = {2: 2, 4: 4}.get(cookie)
        if n is None or pos + n > len(data):
            raise SeriError("bad long string at %d" % pos)
        ln = int.from_bytes(data[pos:pos + n], "big")
        pos += n
        if pos + ln > len(data):
            raise SeriError("truncated long string at %d" % pos)
        return data[pos:pos + ln].decode("utf-8", "replace"), pos + ln
    if typ == 6:
        arr = cookie
        if arr == 31:
            arr, pos = _value(data, pos)
            arr = int(arr)
        out = {}
        for i in range(1, arr + 1):
            out[i], pos = _value(data, pos)
        while True:
            if pos >= len(data):
                raise SeriError("table not terminated")
            if data[pos] == 0:
                return out, pos + 1
            k, pos = _value(data, pos)
            v, pos = _value(data, pos)
            out[k] = v
    raise SeriError("unsupported type %d at %d" % (typ, pos - 1))
