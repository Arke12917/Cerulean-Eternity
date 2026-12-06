# Reads and writes the PLAIN UnityFS container that our served bundles use, in pure Python.
# The container is version 8 with archive flags 0x40 and one block that is neither compressed nor encrypted.
# Every bundle we patch is rebuilt this way, because UnityPy cannot encrypt with the UnityCN cipher again.
# See docs/assetbundle-patching.md.
# So the container is a pure function of (version, Unity version strings, [(node path, node flags, node bytes)]).
# An installer can therefore rebuild a served file byte for byte, which the client needs because it checks the manifest md5.
# It reads the base nodes (with UnityPy when the base is compressed or encrypted) and applies the shipped per-node deltas.
# Then it calls write_plain().
from typing import Any, Dict, List, Tuple
import struct

# One node of a bundle: (path inside the bundle, node flags, content).
Node = Tuple[str, int, bytes]

# Name every UnityFS file starts with, followed by a zero byte.
SIGNATURE = "UnityFS"
# Archive flags of our containers.
# Bit 0x40 means the block table and the node table are stored together in one info block (low 6 bits 0 = no compression).
ARCHIVE_FLAGS = 0x40
# The low 6 bits of a storage block's flags hold its compression type; 0 is stored uncompressed.
COMPRESSION_MASK = 0x3F
# From container version 7 on, the header is padded to a multiple of 16 bytes before the info block.
ALIGN_FROM_VERSION = 7
# The alignment of the header in bytes.
HEADER_ALIGN = 16
# Bytes of the info block's data hash at its start: written as zeros, because the loader does not check it.
DATA_HASH_SIZE = 16
# Bytes of one storage block record (compressed size u32, uncompressed size u32, flags u16).
# Also the bytes of one node record (offset i64, size i64, flags u32, then the path).
BLOCK_RECORD_SIZE = 10
# Bytes of one node record: offset (i64), size (i64) and flags (u32); the path follows.
NODE_RECORD_SIZE = 20
# Bytes of the header fields after the Unity version strings.
# Total size (i64), compressed and uncompressed info size (u32 each), archive flags (u32).
HEADER_TAIL_SIZE = 20


# The zero-terminated UTF-8 string at offset `p` of `b`, and the offset just after its terminator.
def _cstr(b: bytes, p: int) -> Tuple[str, int]:
    e = b.index(0, p)
    return b[p:e].decode("utf-8"), e + 1


# `n` rounded up to the next multiple of the header alignment.
def _align16(n: int) -> int:
    return (n + HEADER_ALIGN - 1) & ~(HEADER_ALIGN - 1)


# (header fields, nodes) of a plain bundle; anything else (compressed, several blocks, other flags) raises ValueError.
# The header dictionary has what write_plain needs to write the same container again.
# It also holds the info block's data hash and the total size.
def read_plain(data: bytes) -> Tuple[Dict[str, Any], List[Node]]:
    sig, p = _cstr(data, 0)
    if sig != SIGNATURE:
        raise ValueError("not UnityFS")
    version, = struct.unpack_from(">I", data, p)
    p += 4
    unity_ver, p = _cstr(data, p)
    unity_rev, p = _cstr(data, p)
    size, cbi, ubi, flags = struct.unpack_from(">qIII", data, p)
    p += HEADER_TAIL_SIZE
    if flags != ARCHIVE_FLAGS or cbi != ubi:
        raise ValueError("not a plain bundle (flags 0x%x)" % flags)
    p = _align16(p) if version >= ALIGN_FROM_VERSION else p
    bi = data[p:p + ubi]
    body = p + ubi
    q = DATA_HASH_SIZE
    n_blocks, = struct.unpack_from(">i", bi, q)
    q += 4
    blocks = []
    for _ in range(n_blocks):
        blocks.append(struct.unpack_from(">IIH", bi, q))
        q += BLOCK_RECORD_SIZE
    if n_blocks != 1 or blocks[0][2] & COMPRESSION_MASK:
        raise ValueError("not a single uncompressed block")
    n_dirs, = struct.unpack_from(">i", bi, q)
    q += 4
    nodes: List[Node] = []
    for _ in range(n_dirs):
        off, sz, fl = struct.unpack_from(">qqI", bi, q)
        q += NODE_RECORD_SIZE
        path, q = _cstr(bi, q)
        nodes.append((path, fl, data[body + off:body + off + sz]))
    hdr = {"version": version, "unity_ver": unity_ver, "unity_rev": unity_rev, "size": size, "datahash": bi[:DATA_HASH_SIZE], "block_flags": blocks[0][2]}
    return hdr, nodes


# The plain bundle with the given container `version`, Unity version strings and `nodes`.
# `block_flags` is 0 for most bundles and 0x40 for the rest, and read_plain reports which.
# The served file only matches byte for byte with the same value.
# The layout is the one of docs/client-patches/assetbundle/build_plain_bundle.py, which wrote the files this one has to reproduce.
def write_plain(version: int, unity_ver: str, unity_rev: str, nodes: List[Node], block_flags: int = 0) -> bytes:
    bi = bytearray(b"\x00" * DATA_HASH_SIZE)
    total = sum(len(c) for _, _, c in nodes)
    bi += struct.pack(">i", 1) + struct.pack(">IIH", total, total, block_flags) + struct.pack(">i", len(nodes))
    off = 0
    for path, fl, c in nodes:
        bi += struct.pack(">qqI", off, len(c), fl) + path.encode("utf-8") + b"\x00"
        off += len(c)
    head = bytearray(SIGNATURE.encode() + b"\x00" + struct.pack(">I", version) + unity_ver.encode() + b"\x00" + unity_rev.encode() + b"\x00")
    size_at = len(head)
    head += struct.pack(">q", 0) + struct.pack(">I", len(bi)) * 2 + struct.pack(">I", ARCHIVE_FLAGS)
    if version >= ALIGN_FROM_VERSION:
        head += b"\x00" * (_align16(len(head)) - len(head))
    out = bytes(head) + bytes(bi) + b"".join(c for _, _, c in nodes)
    return out[:size_at] + struct.pack(">q", len(out)) + out[size_at + 8:]
