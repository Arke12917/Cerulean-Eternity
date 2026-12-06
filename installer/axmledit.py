# Reads and edits an Android binary manifest (AXML) without any Android toolchain, for the installer's single-APK merge.
# The file is a header, a string pool, an optional resource-id map, then one chunk per XML node.
# Removing an attribute shrinks its element chunk and the file by one attribute record each.
# The string pool is left as it is, so no string index in any other node moves.
from typing import List, Optional, Set, Tuple
import struct

# Chunk type of the string pool in Android's binary XML format (RES_STRING_POOL_TYPE).
STRING_POOL = 0x0001
# Chunk type of an element's opening tag (RES_XML_START_ELEMENT_TYPE); the first one is the root <manifest>.
START_ELEMENT = 0x0102
# Flag bit of the string pool that says its strings are UTF-8 instead of UTF-16.
UTF8_FLAG = 0x100
# Bytes of the header every chunk starts with (type, header size, total size).
# The file header is one, and the string pool follows it.
FILE_HEADER_SIZE = 8
# Bytes of a string pool's header, after which its string offsets start.
POOL_HEADER_SIZE = 28
# Bytes of a node chunk's own header (type, header size, chunk size, line number, comment) before the element data.
NODE_HEADER_SIZE = 16
# Bytes of one attribute record (namespace, name, raw value, then an 8 byte typed value): the format fixes it.
ATTR_SIZE = 20
# Offsets, inside a start-element chunk, of attributeStart, attributeSize and attributeCount.
# The three special-attribute indexes follow.
ATTR_START_OFFSET = 24
# Offset, inside a start-element chunk, of the three u16 pointers to the id, class and style attributes.
ATTR_INDEXES_OFFSET = 30
# The chunk-size field sits at byte 4 of a chunk, and the attribute count at byte 28 of a start-element chunk.
CHUNK_SIZE_OFFSET = 4
# Offset, inside a start-element chunk, of the u16 attribute count.
ATTR_COUNT_OFFSET = 28
# Raw-value marker of an attribute whose value is typed data and not a string.
NO_STRING = 0xFFFFFFFF


# Length of a UTF-16 pool string: one u16, or two with the high bit set for long strings. Returns (length, bytes consumed).
def _read_len16(d: bytes, p: int) -> Tuple[int, int]:
    n = struct.unpack_from("<H", d, p)[0]
    if n & 0x8000:
        return ((n & 0x7FFF) << 16) | struct.unpack_from("<H", d, p + 2)[0], 4
    return n, 2


# Length of a UTF-8 pool string: one byte, or two with the high bit set. Returns (length, bytes consumed).
def _read_len8(d: bytes, p: int) -> Tuple[int, int]:
    n = d[p]
    if n & 0x80:
        return ((n & 0x7F) << 8) | d[p + 1], 2
    return n, 1


# The string pool as a list of str, and the offset where the pool chunk ends (the first node follows).
def strings(d: bytes) -> Tuple[List[str], int]:
    pos = FILE_HEADER_SIZE
    ctype, _hsize, size, count, _scount, flags, sstart, _ = struct.unpack_from("<HHIIIIII", d, pos)
    if ctype != STRING_POOL:
        raise ValueError("not an AXML file: no string pool after the header")
    offs = struct.unpack_from("<%dI" % count, d, pos + POOL_HEADER_SIZE)
    base = pos + sstart
    out: List[str] = []
    for o in offs:
        p = base + o
        if flags & UTF8_FLAG:
            _, a = _read_len8(d, p)
            blen, b = _read_len8(d, p + a)
            out.append(d[p + a + b:p + a + b + blen].decode("utf-8", "replace"))
        else:
            n, a = _read_len16(d, p)
            out.append(d[p + a:p + a + 2 * n].decode("utf-16-le", "replace"))
    return out, pos + size


# The string pool and the offset of the first start-element chunk, the root <manifest>.
# Chunks before it (namespaces) are skipped by size.
def _root(d: bytes) -> Tuple[List[str], int]:
    pool, pos = strings(d)
    while pos + FILE_HEADER_SIZE <= len(d):
        ctype, _hsize, size = struct.unpack_from("<HHI", d, pos)
        if ctype == START_ELEMENT:
            return pool, pos
        pos += size
    raise ValueError("no element in the manifest")


# (attributeStart, attributeCount) of the start-element chunk at `pos`: attribute i begins at pos + 16 + attributeStart + 20 * i.
# A different record size would mean a format this code was not written for, so it stops instead of guessing.
def _attrs(d: bytes, pos: int) -> Tuple[int, int]:
    start, asize, count = struct.unpack_from("<HHH", d, pos + ATTR_START_OFFSET)
    if asize != ATTR_SIZE:
        raise ValueError("unexpected attribute size %d" % asize)
    return start, count


# The string value of an attribute of the root <manifest> element, or None when it has no such attribute.
# A typed value (a number or flag) is returned as its number in text, because the callers only compare or print it.
def root_attr(d: bytes, name: str) -> Optional[str]:
    pool, pos = _root(d)
    start, count = _attrs(d, pos)
    for i in range(count):
        a = pos + NODE_HEADER_SIZE + start + ATTR_SIZE * i
        _ns, nm, raw, _tsize, _res0, _dtype, data = struct.unpack_from("<IIIHBBI", d, a)
        if pool[nm] == name:
            return pool[raw] if raw != NO_STRING else str(data)
    return None


# The 1-based attribute pointer `idx` (0 = none) after attributes at the 0-based rows `dropped` were removed from before it.
def _shift(idx: int, dropped: List[int]) -> int:
    return 0 if not idx else idx - sum(1 for i in dropped if i < idx - 1)


# The manifest `d` with the named attributes removed from the root <manifest> element; unchanged when it has none of them.
# Built to drop one attribute (requiredSplitTypes) that stops a merged APK from installing.
# No other byte of meaning is touched.
# A dropped attribute that the element's id / class / style pointers refer to would corrupt them.
# That case stops with an error.
def drop_root_attrs(d: bytes, names: Set[str]) -> bytes:
    pool, pos = _root(d)
    size = struct.unpack_from("<I", d, pos + CHUNK_SIZE_OFFSET)[0]
    start, count = _attrs(d, pos)
    id_i, class_i, style_i = struct.unpack_from("<HHH", d, pos + ATTR_INDEXES_OFFSET)
    keep: List[bytes] = []
    dropped: List[int] = []
    for i in range(count):
        a = pos + NODE_HEADER_SIZE + start + ATTR_SIZE * i
        nm = struct.unpack_from("<I", d, a + 4)[0]
        if pool[nm] in names:
            dropped.append(i)
        else:
            keep.append(d[a:a + ATTR_SIZE])
    if not dropped:
        return d
    for idx in (id_i, class_i, style_i):
        if idx and (idx - 1) in dropped:
            raise ValueError("a dropped attribute is the element's id / class / style attribute")
    head = bytearray(d[pos:pos + NODE_HEADER_SIZE + start])
    struct.pack_into("<I", head, CHUNK_SIZE_OFFSET, size - ATTR_SIZE * len(dropped))
    struct.pack_into("<H", head, ATTR_COUNT_OFFSET, len(keep))
    struct.pack_into("<HHH", head, ATTR_INDEXES_OFFSET, _shift(id_i, dropped), _shift(class_i, dropped), _shift(style_i, dropped))
    out = bytearray(d[:pos]) + head + b"".join(keep) + d[pos + size:]
    struct.pack_into("<I", out, CHUNK_SIZE_OFFSET, len(out))
    return bytes(out)
