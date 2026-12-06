# Rebuilds one of OUR patched APKs from the player's own original APK.
# It is an entry-level recipe (same / delta / new), written as a plain zip.
# The caller signs the result (apksign.py).
# The recipe lists entry operations in the TARGET's order, because the target's own list decides the new APK.
# An op ["same", name] is the base entry byte for byte (same CRC, size and compression).
# Its compressed bytes are copied raw and nothing is recompressed.
# An op ["delta", name, alg, blob, crc, size, method, dt, ea] is base content plus a delta.
# Its alg "p" is positional runs (same length: native libraries patched in place) and "c" is chunkdelta.
# An op ["new", name, blob, crc, size, method, dt, ea] stores the content whole (certificate, network security config ...).
# There, method is the zip compression (0 stored, 8 deflate), dt the zip date-time and ea the external attributes.
# The old v1 signature files are dropped from both sides: META-INF/MANIFEST.MF, *.SF, *.RSA, *.DSA, *.EC and stamp-cert-sha256.
# That is because the rebuilt APK is v2-signed with the player's own key.
# ALIGNMENT (found on a device 2026-12-05): Android 11+ rejects an APK whose resources.arsc is not stored uncompressed.
# It must also be 4-byte aligned.
# So every stored entry is aligned like `zipalign -p 4`: its data starts on a 4-byte boundary (a stored .so on a 4096 one).
# The padding is a valid zip extra field (id 0xD935, the id zipalign uses) in the local header.
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Tuple
import os
import struct
import sys
import zlib
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chunkdelta

# Bytes read at a time when copying an entry: one mebibyte keeps memory small and is still fast on big libraries.
CHUNK = 1 << 20
# Endings of the v1 signature files in META-INF (the manifest and the stamp are matched by name).
SIG_SUFFIXES = (".SF", ".RSA", ".DSA", ".EC")
# Bytes compared at once when looking for a changed run.
# So equal stretches of the 80 MB native libraries are skipped with one comparison.
DIFF_BLOCK = 1 << 16
# Changed runs closer together than this many bytes are merged into one.
# Two run headers (8 bytes each) cost more than the few equal bytes between.
DIFF_MERGE = 16
# Bytes of a positional-diff run header (u32 offset, u32 length).
RUN_HEADER = 8
# Zip format constants: the signatures of the local header, central directory entry and end record.
# Also the "version needed" value (2.0, which deflate needs).
LOCAL_SIG, CENTRAL_SIG, END_SIG = 0x04034B50, 0x02014B50, 0x06054B50
# The zip "version needed" and "made by" value: 2.0, which deflate requires.
ZIP_VERSION = 20
# General-purpose flag bit that says the entry name is UTF-8.
FLAG_UTF8 = 0x800
# Bytes of a local file header before the name, and the position inside it of the name length and extra length fields.
LOCAL_HEADER_SIZE = 30
# The position of the name length field inside a local file header; the extra field length follows it.
LOCAL_NAME_LENGTH_AT = 26
# Id of the extra field zipalign pads with, and the size of an extra field's own header (id + size).
# A padding shorter than that cannot be an extra field.
PAD_FIELD_ID = 0xD935
# Bytes of an extra field's own header (id and size); a padding shorter than that cannot be an extra field.
EXTRA_HEADER_SIZE = 4
# Alignment of the data of a stored entry: 4 bytes, and 4096 for native libraries (the page size Android maps them with).
ALIGN_DEFAULT, ALIGN_SO = 4, 4096
# Zip compression methods and the deflate level and window size used when an entry is compressed again.
# Level 9, raw deflate (negative window bits).
STORED, DEFLATED = 0, 8
# Deflate level 9 (the best) and raw deflate (negative window bits, no zlib header), the form a zip stores.
DEFLATE_LEVEL, DEFLATE_WBITS = 9, -15
# Earliest year a DOS timestamp can hold.
DOS_EPOCH_YEAR = 1980

# The data of an entry as pieces, so a big one is never held whole in memory.
Chunks = Iterable[bytes]


# Whether `name` is one of the v1 signature files that are dropped from both APKs.
def is_signature_file(name: str) -> bool:
    return name == "META-INF/MANIFEST.MF" or name == "stamp-cert-sha256" or (
        name.startswith("META-INF/") and name.upper().endswith(SIG_SUFFIXES) and name.count("/") == 1)


# The positional diff of two equal-length byte strings.
# Runs of (offset, replacement bytes) serialised as u32 offset, u32 length, data.
def pdiff(a: bytes, b: bytes) -> bytes:
    assert len(a) == len(b)
    out = bytearray()
    i, n = 0, len(a)
    while i < n:
        j = min(i + DIFF_BLOCK, n)
        if a[i:j] == b[i:j]:
            i = j
            continue
        s = i
        while a[s] == b[s]:
            s += 1
        e = s
        while e < n and (a[e] != b[e] or a[e:e + DIFF_MERGE] != b[e:e + DIFF_MERGE]):
            e += 1
        out += struct.pack("<II", s, e - s) + b[s:e]
        i = e
    return bytes(out)


# `a` with the runs of the positional diff `d` written over it.
def papply(a: bytes, d: bytes) -> bytes:
    out = bytearray(a)
    p = 0
    while p < len(d):
        s, n = struct.unpack_from("<II", d, p)
        out[s:s + n] = d[p + RUN_HEADER:p + RUN_HEADER + n]
        p += RUN_HEADER + n
    return bytes(out)


# The recipe ({"entries": [ops]}) that turns the APK at `base_path` into the one at `target_path`.
# Every byte string it needs goes through blob(bytes) -> id.
def make(base_path: str, target_path: str, blob: Callable[[bytes], int]) -> Dict[str, Any]:
    zb, zt = zipfile.ZipFile(base_path), zipfile.ZipFile(target_path)
    bi = {i.filename: i for i in zb.infolist() if not i.is_dir()}
    ops: List[List[Any]] = []
    for t in zt.infolist():
        if t.is_dir() or is_signature_file(t.filename):
            continue
        b = bi.get(t.filename)
        meta = [t.compress_type, list(t.date_time), t.external_attr]
        if b is not None and (b.CRC, b.file_size, b.compress_type) == (t.CRC, t.file_size, t.compress_type):
            ops.append(["same", t.filename])
            continue
        content = zt.read(t)
        if b is None:
            ops.append(["new", t.filename, blob(content), t.CRC, t.file_size] + meta)
            continue
        base = zb.read(b)
        if len(base) == len(content):
            ops.append(["delta", t.filename, "p", blob(pdiff(base, content)), t.CRC, t.file_size] + meta)
        else:
            ops.append(["delta", t.filename, "c", blob(chunkdelta.make(base, content)), t.CRC, t.file_size] + meta)
    return {"entries": ops}


# The (DOS time, DOS date) words of a zip date-time (year, month, day, hour, minute, second).
def _dos(dt: Tuple[int, ...]) -> Tuple[int, int]:
    y, mo, d, h, mi, s = dt
    return ((h << 11) | (mi << 5) | (s // 2)) & 0xFFFF, (((max(y, DOS_EPOCH_YEAR) - DOS_EPOCH_YEAR) << 9) | (mo << 5) | d) & 0xFFFF


# A minimal zip writer: local header and data per entry, then the central directory and the end record.
# There is no zip64, because every APK of this game is under 4 GB with under 65,535 entries.
class _Out:
    # Opens the file at `path`; `aligned` turns on the Android alignment padding of stored entries (an IPA does not need it).
    def __init__(self, path: str, aligned: bool = True) -> None:
        self.f = open(path, "wb")    # The zip file being written.
        self.cd: List[bytes] = []    # The central directory records, collected while entries are written and written at the end.
        self.aligned = aligned    # Whether stored entries are padded for Android's alignment.

    # The extra field that pads a stored entry named `name` (UTF-8 bytes `nm`), written at the current offset.
    # Its data then starts aligned. b"" when no padding is needed.
    def _padding(self, name: str, nm: bytes, off: int) -> bytes:
        align = ALIGN_SO if name.endswith(".so") else ALIGN_DEFAULT
        pad = (-(off + LOCAL_HEADER_SIZE + len(nm))) % align
        if not pad:
            return b""
        if pad < EXTRA_HEADER_SIZE:
            pad += align
        return struct.pack("<HH", PAD_FIELD_ID, pad - EXTRA_HEADER_SIZE) + bytes(pad - EXTRA_HEADER_SIZE)

    # Writes one entry whose data is already in its final form.
    # `chunks` are its bytes, `csize` / `usize` its stored and real sizes, and `crc` the CRC-32 of the real content.
    # `method` is the zip compression, `dt` the date-time and `ea` the external attributes.
    def add_raw(self, name: str, method: int, dt: Tuple[int, ...], ea: int, crc: int, csize: int, usize: int, chunks: Chunks) -> None:
        nm = name.encode("utf-8")
        flags = FLAG_UTF8 if nm != name.encode("ascii", "ignore") else 0
        tm, dd = _dos(dt)
        off = self.f.tell()
        extra = self._padding(name, nm, off) if method == STORED and self.aligned else b""
        self.f.write(struct.pack("<IHHHHHIIIHH", LOCAL_SIG, ZIP_VERSION, flags, method, tm, dd, crc, csize, usize, len(nm), len(extra)) + nm + extra)
        for c in chunks:
            self.f.write(c)
        self.cd.append(struct.pack("<IHHHHHHIIIHHHHHII", CENTRAL_SIG, ZIP_VERSION, ZIP_VERSION, flags, method, tm, dd, crc, csize, usize, len(nm), 0, 0, 0, 0, ea, off) + nm)

    # Writes the central directory and the end record, and closes the file.
    def close(self) -> None:
        start = self.f.tell()
        data = b"".join(self.cd)
        self.f.write(data)
        self.f.write(struct.pack("<IHHHHIIH", END_SIG, 0, 0, len(self.cd), len(self.cd), len(data), start, 0))
        self.f.close()


# The zip form of `content` for the compression `method`: unchanged when stored, raw deflate otherwise.
def _compress(content: bytes, method: int) -> bytes:
    if method == STORED:
        return content
    c = zlib.compressobj(DEFLATE_LEVEL, zlib.DEFLATED, DEFLATE_WBITS)
    return c.compress(content) + c.flush()


# Copies one entry of an open zip into `out` byte for byte: same CRC, size and compression, nothing recompressed.
# `raw` is the zip's own file object and `info` the entry's ZipInfo.
# The local header is read for its own name and extra lengths, which can differ from the central one.
# `ea` and `dt` replace the entry's external attributes and date-time when given.
# An IPA recipe can change them without touching the data.
def copy_entry(out: _Out, raw: Any, info: zipfile.ZipInfo, ea: Optional[int] = None, dt: Optional[Tuple[int, ...]] = None) -> None:
    raw.seek(info.header_offset + LOCAL_NAME_LENGTH_AT)
    nl, el = struct.unpack("<HH", raw.read(4))
    raw.seek(info.header_offset + LOCAL_HEADER_SIZE + nl + el)

    # The entry's raw compressed bytes in pieces of CHUNK, so a big entry is never held whole in memory.
    def chunks(left: int = info.compress_size) -> Iterator[bytes]:
        while left > 0:
            d = raw.read(min(CHUNK, left))
            left -= len(d)
            yield d
    out.add_raw(info.filename, info.compress_type, info.date_time if dt is None else dt, info.external_attr if ea is None else ea,
                info.CRC, info.compress_size, info.file_size, chunks())


# Raises ValueError unless `content` has the expected CRC-32 and size.
# `what` names the kind of entry ("entry", "IPA entry") in the message.
def check_content(content: bytes, crc: int, size: int, what: str, name: str) -> None:
    if len(content) != size or zlib.crc32(content) & 0xFFFFFFFF != crc:
        raise ValueError("rebuilt %s %s does not match its expected CRC / size" % (what, name))


# The content, CRC, size, method, date-time and attributes of a delta or new op of the recipe.
# They are rebuilt from the base entries `zb` / `bi` and `read_blob`.
# The rebuilt content is checked against the recipe's CRC and size before it is returned.
# So a wrong base or a damaged payload stops here.
def entry_content(op: List[Any], zb: zipfile.ZipFile, bi: Dict[str, zipfile.ZipInfo], read_blob: Callable[[int], bytes],
                  what: str = "entry") -> Tuple[bytes, int, int, int, Any, int]:
    if op[0] == "delta":
        _, name, alg, blobid, crc, size, method, dt, ea = op
        base = zb.read(bi[name])
        d = read_blob(blobid)
        content = papply(base, d) if alg == "p" else chunkdelta.apply(base, d)
    else:
        _, name, blobid, crc, size, method, dt, ea = op
        content = read_blob(blobid)
    check_content(content, crc, size, what, name)
    return content, crc, size, method, dt, ea


# Writes the unsigned APK `out_path` from the base APK at `base_path`, the recipe `patch` and `read_blob` (blob id -> bytes).
# `edit(name, content)` is optional.
# A server-bound entry (urlfix.apk_edit) is checked against the recipe first, then rewritten by it.
def apply(base_path: str, patch: Dict[str, Any], read_blob: Callable[[int], bytes], out_path: str, edit: Optional[Callable[[str, bytes], bytes]] = None) -> None:
    with zipfile.ZipFile(base_path) as zb, open(base_path, "rb") as raw:
        bi = {i.filename: i for i in zb.infolist() if not i.is_dir()}
        out = _Out(out_path + ".part")
        for op in patch["entries"]:
            name = op[1]
            if op[0] == "same":
                copy_entry(out, raw, bi[name])
                continue
            content, crc, size, method, dt, ea = entry_content(op, zb, bi, read_blob)
            if edit is not None:
                content = edit(name, content)
                crc, size = zlib.crc32(content) & 0xFFFFFFFF, len(content)
            comp = _compress(content, method)
            out.add_raw(name, method, tuple(dt), ea, crc, len(comp), size, [comp])
        out.close()
    os.replace(out_path + ".part", out_path)
