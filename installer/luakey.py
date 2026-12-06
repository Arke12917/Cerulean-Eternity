# Finds the Lua packs' RC4 key in the player's OWN game files: nothing is shipped.
# The key is the 256-byte static array `Game.DecodeScript.a`.
# IL2CPP keeps such an array as a blob of the metadata's field-default-value data.
# That is global-metadata.dat inside the player's APK / IPA.
# It holds the same 256 bytes in the Global APK, the CN APK and the CN IPA, at a different offset in each.
# The installer does not know where, so it parses the metadata header.
# That is version 29: the fieldDefaultValues table and the data blob.
# Every default-value blob of at least 256 bytes is a candidate.
# The key is the one that RC4-decrypts the stream header of a real pack (packfile.py layout) to the pack LZMA header.
# That header is bytes 4..8 = 5D 00 00 01 00 (lc3 lp0 pb2, 64 KB dictionary).
# A wrong candidate passes that 5-byte test with probability 2^-40.
# Usage: python luakey.py <metadata or apk/xapk/ipa> <pack.ab> [--out key.bin].
from typing import Iterator, Optional, Union
import io
import struct
import sys
import zipfile

import os
import UnityPy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from packfile import UNITYCN_KEY, rc4

# LZMA properties byte (lc3 lp0 pb2) and a 64 KB dictionary: what every pack's stream starts with after the 4-byte outSize.
LZMA_HEADER = bytes.fromhex("5d00000100")
# Name of the IL2CPP metadata file inside an APK, IPA or XAPK.
METADATA_NAME = "global-metadata.dat"
# First four bytes of a genuine IL2CPP metadata file (its "sanity" word): anything else is not one.
SANITY = 0xFAB11BAF
# The only metadata version whose header layout was checked: another version would put the tables elsewhere.
METADATA_VERSION = 29
# Length of the key: the array in the game is this long, so a shorter blob cannot be it.
KEY_SIZE = 256
# Bytes of one fieldDefaultValue record (three int32 fields: field index, type index, data index).
FIELD_DEFAULT_RECORD = 12
# Positions in the 20 int32 values of the metadata header.
# Version, the fieldDefaultValues table (offset, size) and the data blob (offset, size).
H_VERSION, H_FDV_OFFSET, H_FDV_SIZE, H_DATA_OFFSET, H_DATA_SIZE = 1, 16, 17, 18, 19
# How many int32 values of the metadata header are read: all the tables used here are described in the first twenty.
HEADER_INTS = 20
# Bytes of the stream header read from a pack: the 4-byte outSize and the 5 LZMA property bytes.
STREAM_HEAD = 9


# The bytes of global-metadata.dat from a file, from bytes, or from inside a zip (apk / ipa / xapk).
# Nested apks are searched too.
def read_metadata(path_or_bytes: Union[str, bytes]) -> bytes:
    if isinstance(path_or_bytes, (bytes, bytearray)):
        data = bytes(path_or_bytes)
    else:
        with open(path_or_bytes, "rb") as fh:
            data = fh.read()
    if struct.unpack_from("<I", data, 0)[0] == SANITY:
        return data
    z = zipfile.ZipFile(io.BytesIO(data))
    for n in z.namelist():
        if n.endswith(METADATA_NAME):
            return z.read(n)
    for n in z.namelist():
        if n.endswith((".apk", ".zip")):
            try:
                return read_metadata(z.read(n))
            except ValueError:
                continue
    raise ValueError("no %s found" % METADATA_NAME)


# Every default-value blob of the metadata `m` that is at least KEY_SIZE bytes long, as its first KEY_SIZE bytes.
def candidates(m: bytes) -> Iterator[bytes]:
    if struct.unpack_from("<I", m, 0)[0] != SANITY:
        raise ValueError("not an IL2CPP metadata file")
    h = struct.unpack_from("<%di" % HEADER_INTS, m, 0)
    if h[H_VERSION] != METADATA_VERSION:
        raise ValueError("metadata version %d: header layout checked for %d only" % (h[H_VERSION], METADATA_VERSION))
    fdv_off, fdv_size, data_off, data_size = h[H_FDV_OFFSET], h[H_FDV_SIZE], h[H_DATA_OFFSET], h[H_DATA_SIZE]
    idx = sorted({struct.unpack_from("<3i", m, fdv_off + i * FIELD_DEFAULT_RECORD)[2] for i in range(fdv_size // FIELD_DEFAULT_RECORD)} - {-1})
    for a, b in zip(idx, idx[1:] + [data_size]):
        if b - a >= KEY_SIZE:
            yield bytes(m[data_off + a:data_off + a + KEY_SIZE])


# The first STREAM_HEAD bytes of a pack's encrypted stream.
# The TextAsset layout is: u32 name length, name, pad to 4, u32 stream length, stream.
def pack_stream_head(pack_bytes: bytes) -> bytes:
    UnityPy.set_assetbundle_decrypt_key(UNITYCN_KEY)
    env = UnityPy.load(pack_bytes)
    raw = bytes(next(o for o in env.objects if o.type.name == "TextAsset").get_raw_data())
    off = (4 + struct.unpack("<I", raw[:4])[0] + 3) & ~3
    return raw[off + 4:off + 4 + STREAM_HEAD]


# The key found in `metadata` that decrypts the pack `pack_bytes` to a valid LZMA header, or None when no candidate does.
def find_key(metadata: bytes, pack_bytes: bytes) -> Optional[bytes]:
    head = pack_stream_head(pack_bytes)
    for cand in candidates(metadata):
        if rc4(cand, head)[4:STREAM_HEAD] == LZMA_HEADER:
            return cand
    return None


if __name__ == "__main__":
    with open(sys.argv[2], "rb") as pack_file:
        k = find_key(read_metadata(sys.argv[1]), pack_file.read())
    if k is None:
        sys.exit("no candidate decrypts this pack")
    print("key found", k[:8].hex() + "...")
    if "--out" in sys.argv:
        with open(sys.argv[sys.argv.index("--out") + 1], "wb") as out_file:
            out_file.write(k)
