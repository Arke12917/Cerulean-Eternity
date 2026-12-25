# The update step file of the in-game updater: the changes between two consecutive releases for one target.
# It is a plain binary format, not JSON or a zip, because the C# code in the game has only the base library to read it with.
# All numbers are big-endian. Layout:
#   magic "CEUS", version (u8), from stamp (string), to stamp (string), entry count (u32), then the entries.
# A string is a u16 length and UTF-8 bytes. An entry is:
#   file name (string), op (u8), flags (u8), base md5 (string), new md5 (string), new size (u64), blob length (u32), blob.
# Op REMOVE deletes the file. Op FULL carries the whole new file, zlib-compressed.
# Op DELTA carries a chunk delta (installer/chunkdelta.py) that builds the new file from the file with the base md5.
# Flag ADDRESS marks a file that carries the player's server address: a player on their own server has another file, so it is skipped for them.
from typing import List, NamedTuple
import struct

# The first four bytes of a step file, and the version of the layout above. A reader refuses any other version.
MAGIC = b"CEUS"
VERSION = 1
# The operations of an entry.
OP_REMOVE = 0
OP_FULL = 1
OP_DELTA = 2
# The flag of an entry that holds the server address (see the top of this file).
FLAG_ADDRESS = 1


# One file change of a step. `blob` is empty for REMOVE.
class Entry(NamedTuple):
    name: str          # File name inside the game's update folder.
    op: int            # OP_REMOVE, OP_FULL or OP_DELTA.
    flags: int         # FLAG_ADDRESS or 0.
    base_md5: str      # Lower-case md5 the file must have before the step (empty when the file is new).
    new_md5: str       # Lower-case md5 the file has after the step (empty for REMOVE).
    new_size: int      # Size of the file after the step (0 for REMOVE).
    blob: bytes        # The zlib file (FULL) or the chunk delta (DELTA).


# A whole step: the stamps it goes from and to, and its entries.
class Step(NamedTuple):
    from_stamp: str
    to_stamp: str
    entries: List[Entry]


# The bytes of a string field: u16 length, then UTF-8.
def _string(text: str) -> bytes:
    raw = text.encode("utf-8")
    return struct.pack(">H", len(raw)) + raw


# The bytes of `step` in the layout at the top of this file.
def write(step: Step) -> bytes:
    out = bytearray(MAGIC + bytes([VERSION]) + _string(step.from_stamp) + _string(step.to_stamp) + struct.pack(">I", len(step.entries)))
    for e in step.entries:
        out += _string(e.name) + bytes([e.op, e.flags]) + _string(e.base_md5) + _string(e.new_md5)
        out += struct.pack(">QI", e.new_size, len(e.blob)) + e.blob
    return bytes(out)


# Reads strings and numbers from a step's bytes in order, so `read` does not track offsets by hand.
class _Cursor:
    # `data` is the whole step file.
    def __init__(self, data: bytes) -> None:
        self.data = data    # The bytes being read.
        self.pos = 0        # Offset of the next unread byte.

    # The next `n` bytes; raises ValueError when the file ends early (a damaged or cut-off download).
    def take(self, n: int) -> bytes:
        if self.pos + n > len(self.data):
            raise ValueError("update step is cut off")
        chunk = self.data[self.pos:self.pos + n]
        self.pos += n
        return chunk

    # The next u8, and then the next string field.
    def u8(self) -> int:
        return self.take(1)[0]

    def string(self) -> str:
        return self.take(struct.unpack(">H", self.take(2))[0]).decode("utf-8")


# The Step in `data`; raises ValueError for anything that is not a step of this version.
def read(data: bytes) -> Step:
    c = _Cursor(data)
    if c.take(len(MAGIC)) != MAGIC:
        raise ValueError("not an update step")
    if c.u8() != VERSION:
        raise ValueError("update step of another version")
    from_stamp, to_stamp = c.string(), c.string()
    count = struct.unpack(">I", c.take(4))[0]
    entries: List[Entry] = []
    for _ in range(count):
        name, op, flags = c.string(), c.u8(), c.u8()
        base_md5, new_md5 = c.string(), c.string()
        size, blob_len = struct.unpack(">QI", c.take(12))
        entries.append(Entry(name, op, flags, base_md5, new_md5, size, c.take(blob_len)))
    if c.pos != len(data):
        raise ValueError("update step has bytes after its last entry")
    return Step(from_stamp, to_stamp, entries)

