# Reads and writes the game's Lua packs (luagame, luabehavior, luaconfig).
# A pack is a UnityCN-encrypted AssetBundle holding one TextAsset.
# Its bytes are: u32 name length, name, padding to 4, u32 stream length, stream.
# The stream is RC4(9-byte header + raw LZMA) of the chunk list [u32 big-endian (len(name) + 1 + len(body)), name, 0, body]...
# The header is `outSize` (4 bytes, a fixed shuffle of the unpacked length) followed by the 5 LZMA property bytes.
# It needs UnityPy.
# The RC4 key is the game's own: the installer reads it from the player's install (luakey.py).
from typing import List, Tuple, Union
import lzma
import os
import struct
import sys

import UnityPy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plainbundle

# The key the game's bundles are encrypted with (UnityCN): UnityPy needs it to read a pack at all.
# It is the game's own key, found in the client.
UNITYCN_KEY = bytes.fromhex("5f6c4e3f3a3f233f3f3f3f663f1a3f3f")
# The LZMA settings every pack uses (properties lc3 lp0 pb2 and a 64 KB dictionary).
# They are fixed by the game's own packs, so a rebuilt pack must match them.
LZMA_FILTERS = [{"id": lzma.FILTER_LZMA1, "dict_size": 65536, "lc": 3, "lp": 0, "pb": 2}]
# Bytes of the stream header: 4 of outSize and 5 of LZMA properties.
HEADER_SIZE = 9
# Bytes of the RC4 state table (the key stream is made from 256 values).
RC4_STATE = 256
# Flags of a node in the plain container: 4 for the serialized file and 0 for a resS stream, as the game's own bundles have them.
SERIALIZED_NODE_FLAGS = 4

# A pack's chunk list: (name, body) in order.
Chunks = List[Tuple[str, bytes]]
# A source bundle given as a file path or as its bytes, since UnityPy accepts either.
Source = Union[str, bytes]


# `data` encrypted (or decrypted, RC4 is its own inverse) with RC4 under `key`.
def rc4(key: bytes, data: bytes) -> bytes:
    s = list(range(RC4_STATE))
    j = 0
    for i in range(RC4_STATE):
        j = (j + s[i] + key[i % len(key)]) & 255
        s[i], s[j] = s[j], s[i]
    i = j = 0
    out = bytearray(len(data))
    for n, c in enumerate(data):
        i = (i + 1) & 255
        j = (j + s[i]) & 255
        s[i], s[j] = s[j], s[i]
        out[n] = c ^ s[(s[i] + s[j]) & 255]
    return bytes(out)


# The 4 `outSize` header bytes for an unpacked length `n`: the game stores the length with its middle bytes swapped.
def out_size(n: int) -> bytes:
    return bytes([(n >> 24) & 0xFF, (n >> 8) & 0xFF, (n >> 16) & 0xFF, n & 0xFF])


# The chunk list of an unpacked stream, and the bytes after the last chunk.
# The hybrid iOS original ends with one stray zero byte; the others have none, which is why the tail is kept and written back.
def split_chunks(stream: bytes) -> Tuple[Chunks, bytes]:
    chunks: Chunks = []
    pos = 0
    while pos + 4 <= len(stream):
        size = struct.unpack(">I", stream[pos:pos + 4])[0]
        body = stream[pos + 4:pos + 4 + size]
        z = body.index(b"\0")
        chunks.append((body[:z].decode(), body[z + 1:]))
        pos += 4 + size
    return chunks, stream[pos:]


# The unpacked stream of a chunk list (the inverse of split_chunks without the tail).
def join_chunks(chunks: Chunks) -> bytes:
    return b"".join(struct.pack(">I", len(n.encode()) + 1 + len(b)) + n.encode() + b"\0" + b for n, b in chunks)


# A pack file opened for reading: `.chunks` is the ordered list of (name, bytes) and `.header` the 9 header bytes.
class Pack:
    # Opens the pack at `path` and decrypts it with the RC4 `key`.
    def __init__(self, path: Source, key: bytes) -> None:
        UnityPy.set_assetbundle_decrypt_key(UNITYCN_KEY)
        self.key = key    # The RC4 key of the pack.
        self.env = UnityPy.load(path)    # The loaded bundle, kept so a rebuilt pack can reuse its container.
        self.asset = [o for o in self.env.objects if o.type.name == "TextAsset"][0]    # The TextAsset object that holds the stream.
        self.raw = bytes(self.asset.get_raw_data())    # The raw bytes of that TextAsset.
        name_len = struct.unpack("<I", self.raw[:4])[0]
        self.offset = (4 + name_len + 3) & ~3    # Where the stream length word starts inside the raw bytes: after the name length, the name and the padding to 4.
        size = struct.unpack("<I", self.raw[self.offset:self.offset + 4])[0]
        plain = rc4(key, self.raw[self.offset + 4:self.offset + 4 + size])
        self.header = plain[:HEADER_SIZE]    # The 9 header bytes of the stream (outSize and LZMA properties); the LZMA part is reused when the pack is written again.
        decoder = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=LZMA_FILTERS)
        self.chunks, self.tail = split_chunks(decoder.decompress(plain[HEADER_SIZE:]))    # The ordered chunks of the pack and the stray bytes after the last one.

    # Writes a pack holding `chunks` (and `tail` after them, normally nothing) to `out_path` and returns the file's bytes.
    # The result is always the uncompressed, unencrypted bundle our patch tools produce (flags 0x40).
    # The served files are plain.
    def build(self, chunks: Chunks, out_path: str, tail: bytes = b"") -> bytes:
        stream = join_chunks(chunks) + tail
        packer = lzma.LZMACompressor(format=lzma.FORMAT_RAW, filters=LZMA_FILTERS)
        packed = out_size(len(stream)) + self.header[4:HEADER_SIZE] + packer.compress(stream) + packer.flush()
        enc = rc4(self.key, packed)
        raw = self.raw[:self.offset] + struct.pack("<I", len(enc)) + enc
        raw += b"\x00" * ((4 - len(raw) % 4) % 4)
        self.asset.set_raw_data(raw)
        data = self._plain_bundle()
        with open(out_path, "wb") as handle:
            handle.write(data)
        return data

    # The bundle with compression none and no UnityCN encryption, written by plainbundle.
    # It holds the serialized file (flags 4) and any resS file (flags 0).
    def _plain_bundle(self) -> bytes:
        files = self.env.file.files
        names = list(files)
        serialized = [n for n in names if not n.endswith(".resS")]
        assert len(serialized) == 1, names
        entries = [(n, SERIALIZED_NODE_FLAGS if n in serialized else 0, files[n].save() if n in serialized else files[n].bytes) for n in names]
        return plainbundle.write_plain(self.env.file.version, self.env.file.version_player, self.env.file.version_engine, entries)
