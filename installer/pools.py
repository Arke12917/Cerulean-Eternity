# Finds the player's own files by CONTENT, not by name.
# A "pool" is one input the player supplies.
# It is a folder of downloaded game files, or an APK / IPA / zip whose inline bundles sit under a prefix.
# The function scan() hashes the files that could be needed, which are only the files whose size some recipe row asks for.
# It returns an index {(md5, size): (pool label, Locator)}.
# Everything the engine needs (copy sources, delta bases, compose sources) is looked up in this index.
# So a renamed or re-zipped input still works.
# A wrong input is reported as "no file with md5 X", naming the pool it should have come from.
# A Locator says where the bytes are: ("file", path) or ("zip", zip_path, entry_name).
from typing import IO, Any, Callable, Dict, Iterable, Optional, Set, Tuple
import hashlib
import os
import zipfile

# The file endings that can be game data in a pool.
# The other files of a folder or an APK are never needed, so they are not even counted.
MEDIA = (".ab", ".usm", ".acb", ".awb", ".acf", ".mp4")
# Bytes read at a time when hashing or copying: one mebibyte keeps memory small and is still fast on big bundles.
CHUNK = 1 << 20

# Where a file's bytes are: ("file", path) or ("zip", zip path, entry name).
Locator = Tuple[Any, ...]
# The player's files by (md5, size), each with the label of the input it came from and its Locator.
Index = Dict[Tuple[str, int], Tuple[str, Locator]]

# One open handle per (process, zip path). Worker processes are forked, and would otherwise share one file offset.
_zip_cache: Dict[Tuple[int, str], zipfile.ZipFile] = {}


# The open zip at `path` for this process.
def _zip(path: str) -> zipfile.ZipFile:
    key = (os.getpid(), path)
    z = _zip_cache.get(key)
    if z is None:
        z = _zip_cache[key] = zipfile.ZipFile(path)
    return z


# The upper-case md5 of everything left in the open file `f`, read in CHUNK pieces.
def _md5_stream(f: IO[bytes]) -> str:
    h = hashlib.md5()
    for chunk in iter(lambda: f.read(CHUNK), b""):
        h.update(chunk)
    return h.hexdigest().upper()


# Adds the wanted files of the folder `path` to `index` under `label`; returns (files seen, files hashed).
def _scan_folder(index: Index, label: str, path: str, wanted_sizes: Set[int]) -> Tuple[int, int]:
    seen = hashed = 0
    for dp, _, fn in os.walk(path):
        for f in fn:
            if not f.endswith(MEDIA):
                continue
            p = os.path.join(dp, f)
            seen += 1
            size = os.path.getsize(p)
            if size not in wanted_sizes:
                continue
            with open(p, "rb") as fh:
                index.setdefault((_md5_stream(fh), size), (label, ("file", p)))
            hashed += 1
    return seen, hashed


# Adds the wanted entries of the zip-like file `path` (only those under `prefix`) to `index` under `label`.
# Returns (entries seen, entries hashed).
def _scan_zip(index: Index, label: str, path: str, prefix: Optional[str], wanted_sizes: Set[int]) -> Tuple[int, int]:
    seen = hashed = 0
    for i in _zip(path).infolist():
        if i.is_dir() or not i.filename.startswith(prefix or "") or not i.filename.endswith(MEDIA):
            continue
        seen += 1
        if i.file_size not in wanted_sizes:
            continue
        with _zip(path).open(i) as fh:
            index.setdefault((_md5_stream(fh), i.file_size), (label, ("zip", path, i.filename)))
        hashed += 1
    return seen, hashed


# The index of every wanted file in the `inputs`.
# They are a list of (label, path, prefix), where the prefix only matters for zip-like inputs.
# `wanted_sizes` are the sizes some recipe row asks for; `progress` (optional) gets one log line per input.
# The first input that has a file wins.
def scan(inputs: Iterable[Tuple[str, str, Optional[str]]], wanted_sizes: Set[int], progress: Optional[Callable[[str], None]] = None) -> Index:
    index: Index = {}
    for label, path, prefix in inputs:
        if os.path.isdir(path):
            n_seen, n_hashed = _scan_folder(index, label, path, wanted_sizes)
        elif zipfile.is_zipfile(path):
            n_seen, n_hashed = _scan_zip(index, label, path, prefix, wanted_sizes)
        else:
            raise ValueError("input %s (%s) is neither a folder nor a zip / apk / ipa" % (label, path))
        if progress:
            progress("scanned %-14s %6d files, %6d hashed" % (label, n_seen, n_hashed))
    return index


# The bytes at the Locator `loc`.
def read(loc: Locator) -> bytes:
    if loc[0] == "file":
        with open(loc[1], "rb") as f:
            return f.read()
    return _zip(loc[1]).read(loc[2])


# Copies the bytes at `loc` to the file `dst`, streamed through a .part file that is renamed when whole.
# Returns the upper-case md5 of what was written.
# Hashing on the way saves reading a big bundle a second time to check it.
def copy(loc: Locator, dst: str) -> str:
    h = hashlib.md5()
    os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
    tmp = dst + ".part"
    with open(tmp, "wb") as out:
        src = open(loc[1], "rb") if loc[0] == "file" else _zip(loc[1]).open(loc[2])
        with src:
            for chunk in iter(lambda: src.read(CHUNK), b""):
                h.update(chunk)
                out.write(chunk)
    os.replace(tmp, dst)
    return h.hexdigest().upper()
