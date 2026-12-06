# The installer's data file: one zip per target.
# It holds index.json (the recipe rows) and blobs/<n> (deltas, patches, shipped files).
# The index is `{"format": 1, "target": "global", "install_pools": [...], "rows": {file name: row}}`.
# A row says how to produce one output file. Its "k" is its kind.
# Kind "copy" is `{"md5", "size", "pool"}`: the bytes exist in one of the player's inputs, found by md5.
# Kind "delta" is a bundle rebuilt node by node.
# It is `{"md5", "size", "bases": [[md5, size, pool]...], "header", "nodes": [...]}`.
# Each node is `{"p", "f", "op": "same"|"delta"|"raw", "b"}`.
# Kind "pack" is a Lua pack (packpatch): `{..., "bases", "donors", "patch": enc(packpatch patch)}`.
# Its donors are the player's CN copy of the pack (CN-origin chunks).
# Kind "raw" is the raw config bundle (rawconfig).
# It is `{..., "bases", "donors", "mode": "pid"|"path", "patch": enc(rawconfig patch)}`.
# Its donors hold CN-origin objects.
# Kind "compose" is built from objects of the player's own bundles (composed): `{"md5", "size", "header", "nodes": [...]}`.
# Each node is `{"p", "f", "segs": [["lit", blob] | ["ref", md5, size, off, len, pool]]}`.
# Kind "ship" is `{"md5", "size", "b"}`: our own file, stored in the payload.
# Kind "address" is the address bundle (addressfix).
# It is a delta to our LAN-patched object, then the SERVER URL written into its url fields.
# It is `{"md5", "size", "bases", "header", "suffix", "nodes": [...]}`.
# Each node is `{"p", "f", "op": "same"|"urls", "objects": [[path id, delta blob, [offsets]]]}`.
# Its md5 and size are those for the payload's `default_server`, and "suffix" is the port part ("" or ":8444").
# A pack row that carries the dev LAN address also has "lan": [md5, size], the pack as the recipe builds it (checked).
# Its md5 and size are then the result for `default_server`, after urlfix.pack_server wrote the player's host in.
# An entry index["apks"][i] may have "server": {"dex": {"entry", "port"}, "cert": {"entry", "blob"}}.
# Those are the entries urlfix.apk_edit rewrites for the player's server (the SDK host in the dex, the trust-anchor certificate).
# There is NO pickle anywhere: a payload is downloaded, so it must never be able to run code. Blobs are referenced by integer id.
from typing import Any, Dict
import hashlib
import json
import zipfile

# Version of the index layout above; a reader refuses any other, so an old installer does not misread a newer payload.
FORMAT = 1
# Name of the index file inside the payload zip, and the folder the blobs are stored in.
INDEX_NAME = "index.json"
# The folder inside the zip that holds the blobs.
BLOB_DIR = "blobs/"
# Deflate level of the payload zip: the highest, because the file is downloaded and size matters more than build time.
COMPRESS_LEVEL = 9


# A JSON-able copy of `o` with every bytes value stored through the writer `w` as a blob.
# Bytes become {"b": blob id}, tuples become lists.
def enc(w: "Writer", o: Any) -> Any:
    if isinstance(o, (bytes, bytearray)):
        return {"b": w.blob(bytes(o))}
    if isinstance(o, (list, tuple)):
        return [enc(w, x) for x in o]
    if isinstance(o, dict):
        return {k: enc(w, v) for k, v in o.items()}
    return o


# The inverse of enc, reading blobs through the reader `rd` (lists stay lists).
# A dictionary with the single integer key "b" is a blob reference.
# That is why a recipe row never uses a lone "b" for anything else.
def dec(rd: "Reader", o: Any) -> Any:
    if isinstance(o, dict):
        if len(o) == 1 and isinstance(o.get("b"), int):
            return rd.blob(o["b"])
        return {k: dec(rd, v) for k, v in o.items()}
    if isinstance(o, list):
        return [dec(rd, x) for x in o]
    return o


# Writes a payload zip: blobs while it is built, then the index on close.
class Writer:
    # Opens the zip at `path` for writing.
    # `n` counts blobs written and `seen` maps the SHA-1 of each blob to its id, so equal data is stored once.
    def __init__(self, path: str) -> None:
        self.z = zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=COMPRESS_LEVEL)    # The zip being written.
        self.n = 0    # How many blobs were written; the next id is one more.
        self.seen: Dict[bytes, int] = {}    # The SHA-1 of every blob written, mapped to its id.

    # Stores `data` once (de-duplicated by SHA-1) and returns its blob id.
    def blob(self, data: bytes) -> int:
        key = hashlib.sha1(data).digest()
        if key in self.seen:
            return self.seen[key]
        self.n += 1
        self.z.writestr("%s%d" % (BLOB_DIR, self.n), data)
        self.seen[key] = self.n
        return self.n

    # Writes `index` (with the format number added) and closes the zip.
    def close(self, index: Dict[str, Any]) -> None:
        index = dict(index, format=FORMAT)
        self.z.writestr(INDEX_NAME, json.dumps(index, separators=(",", ":")))
        self.z.close()


# Reads a payload zip: the index at once, blobs on demand.
class Reader:
    # Opens the zip at `path` and loads its index; a format other than FORMAT raises ValueError.
    def __init__(self, path: str) -> None:
        self.z = zipfile.ZipFile(path)    # The zip being read.
        self.index = json.loads(self.z.read(INDEX_NAME))    # The payload's index, loaded at once because every step needs it.
        if self.index.get("format") != FORMAT:
            raise ValueError("payload format %r not supported" % self.index.get("format"))

    # The bytes of blob number `n`.
    def blob(self, n: int) -> bytes:
        return self.z.read("%s%d" % (BLOB_DIR, n))

    # Closes the zip, which Windows needs before the file can be deleted or replaced.
    def close(self) -> None:
        self.z.close()
