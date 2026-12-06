# Rebuilds our hybrid iOS app (an UNSIGNED IPA) from the player's own decrypted CN IPA.
# The recipe works per zip entry, and the result is written as a zip.
# The function make(base_ipa, target_ipa, blob, rows) returns the recipe dict, which is JSON-able.
# Its bytes go through blob(bytes) -> id.
# The function apply(base_ipa, recipe, read_blob, row_bytes, out_ipa, edit) writes the IPA.
# The function check_base(base_ipa, recipe) names the entries the player's IPA does not hold as the recipe expects.
# The entry ops follow the TARGET's order: the target's own list decides the new IPA.
# Entries the target lacks are left out, which drops the CN-only files.
# An op ["same", name] is the base entry byte for byte (same CRC and size).
# Its compressed bytes are copied raw and nothing is recompressed.
# An op ["same", name, ea, dt] is the same entry with other zip attributes: external attributes (file mode) and zip date-time.
# An op ["row", name, row, crc, size, method, dt, ea] takes the file the installer wrote for payload row `row`.
# That is the Global base layer: the asset bundles of the update folder.
# An op ["delta", name, alg, blob, crc, size, method, dt, ea] is base content plus a delta.
# Its alg "p" is positional runs (same length) and "c" is chunkdelta.
# An op ["new", name, blob, crc, size, method, dt, ea] stores the content whole (the Global icons, the folder picker library ...).
# The list recipe["base"] = [[name, crc, size], ...] holds the base entries the recipe uses.
# So a decrypted IPA that is not the one this payload was made from is reported BEFORE anything is written.
# The list recipe["server"] = {"entries": [...]} holds the two Mach-O files that carry the SDK host (urlfix.ios_sdk_host).
# The recipe's own content carries the dev LAN address. The player's server is written in at install.
# The IPA is left UNSIGNED: every Mach-O keeps the signature of the original, which is now invalid.
# Whatever installs the IPA (Sideloadly, AltStore, zsign) signs it again.
from typing import Any, Callable, Dict, List, Optional
import hashlib
import os
import sys
import zipfile
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chunkdelta
import urlfix
import ziprecipe

# The folder inside the IPA whose files are the update-folder bundles (payload rows are named after them).
ASSET_DIR = "Payload/ProductName.app/Data/Raw/assetbundles/"
# The two binaries that hold the SDK host string (urlfix.IOS_SDK_HOST), as entry names.
SERVER_ENTRIES = ("Payload/ProductName.app/Frameworks/UnityFramework.framework/UnityFramework", "Payload/ProductName.app/ProductName")
# A progress line is written every this many entries: an IPA has tens of thousands, and a line per entry would bury the log.
PROGRESS_EVERY = 4000


# The recipe that turns the IPA at `base_path` (the original) into the one at `target_path`.
# `blob(bytes) -> id` stores bytes in the payload; `rows` = the payload's file rows {name: {"md5", "size"}}.
# An asset bundle of the target whose bytes are one of them becomes a "row" entry, so the bundle itself is not stored twice.
def make(base_path: str, target_path: str, blob: Callable[[bytes], int], rows: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    zb, zt = zipfile.ZipFile(base_path), zipfile.ZipFile(target_path)
    bi = {i.filename: i for i in zb.infolist() if not i.is_dir()}
    ops: List[List[Any]] = []
    used: List[List[Any]] = []
    for t in zt.infolist():
        if t.is_dir():
            continue
        b = bi.get(t.filename)
        meta = [t.compress_type, list(t.date_time), t.external_attr]
        if b is not None and (b.CRC, b.file_size) == (t.CRC, t.file_size):
            used.append([t.filename, b.CRC, b.file_size])
            if (b.external_attr, tuple(b.date_time)) == (t.external_attr, tuple(t.date_time)):
                ops.append(["same", t.filename])
            else:
                ops.append(["same", t.filename, t.external_attr, list(t.date_time)])
            continue
        content = zt.read(t)
        row = t.filename[len(ASSET_DIR):] if t.filename.startswith(ASSET_DIR) else None
        if row in rows and rows[row]["size"] == len(content) and rows[row]["md5"] == hashlib.md5(content).hexdigest().upper():
            ops.append(["row", t.filename, row, t.CRC, t.file_size] + meta)
        elif b is not None:
            used.append([t.filename, b.CRC, b.file_size])
            base = zb.read(b)
            if len(base) == len(content):
                ops.append(["delta", t.filename, "p", blob(ziprecipe.pdiff(base, content)), t.CRC, t.file_size] + meta)
            else:
                ops.append(["delta", t.filename, "c", blob(chunkdelta.make(base, content)), t.CRC, t.file_size] + meta)
        else:
            ops.append(["new", t.filename, blob(content), t.CRC, t.file_size] + meta)
    present = {t.filename for t in zt.infolist()}
    return {"entries": ops, "base": used, "server": {"entries": [n for n in SERVER_ENTRIES if n in present]}}


# The names of the recipe's base entries that the IPA at `base_path` lacks or holds with another CRC / size.
# Empty means it is the right original.
def check_base(base_path: str, recipe: Dict[str, Any]) -> List[str]:
    with zipfile.ZipFile(base_path) as z:
        bi = {i.filename: (i.CRC, i.file_size) for i in z.infolist() if not i.is_dir()}
    return [name for name, crc, size in recipe["base"] if bi.get(name) != (crc, size)]


# The payload row names the recipe takes content from.
def needed_rows(recipe: Dict[str, Any]) -> List[str]:
    return sorted({op[2] for op in recipe["entries"] if op[0] == "row"})


# The content, CRC, size, method, date-time and attributes of a non-"same" op.
# A "row" op reads the installer's own file, the others are rebuilt from the base.
def _content(op: List[Any], zb: zipfile.ZipFile, bi: Dict[str, zipfile.ZipInfo], read_blob: Callable[[int], bytes],
             row_bytes: Callable[[str], bytes]) -> tuple:
    if op[0] != "row":
        return ziprecipe.entry_content(op, zb, bi, read_blob, "IPA entry")
    _, name, row, crc, size, method, dt, ea = op
    content = row_bytes(row)
    ziprecipe.check_content(content, crc, size, "IPA entry", name)
    return content, crc, size, method, dt, ea


# Writes the unsigned IPA `out_path` from the original at `base_path` and the `recipe`.
# `row_bytes(row) -> bytes` gives the content of a payload row (the file the installer wrote, or the player's own copy of it).
# `edit(name, content) -> content` rewrites a server-bound entry after its content was checked against the recipe.
# `progress` gets a line every PROGRESS_EVERY entries.
def apply(base_path: str, recipe: Dict[str, Any], read_blob: Callable[[int], bytes], row_bytes: Callable[[str], bytes], out_path: str,
          edit: Optional[Callable[[str, bytes], bytes]] = None, progress: Optional[Callable[[str], None]] = None) -> None:
    with zipfile.ZipFile(base_path) as zb, open(base_path, "rb") as raw:
        bi = {i.filename: i for i in zb.infolist() if not i.is_dir()}
        out = ziprecipe._Out(out_path + ".part", aligned=False)
        total = len(recipe["entries"])
        for number, op in enumerate(recipe["entries"], 1):
            name = op[1]
            if progress and number % PROGRESS_EVERY == 0:
                progress("IPA %d / %d entries" % (number, total))
            if op[0] == "same":
                ziprecipe.copy_entry(out, raw, bi[name], op[2] if len(op) > 2 else None, tuple(op[3]) if len(op) > 2 else None)
                continue
            content, crc, size, method, dt, ea = _content(op, zb, bi, read_blob, row_bytes)
            if edit is not None:
                content = edit(name, content)
                crc, size = zlib.crc32(content) & 0xFFFFFFFF, len(content)
            comp = ziprecipe._compress(content, method)
            out.add_raw(name, method, tuple(dt), ea, crc, len(comp), size, [comp])
        out.close()
    os.replace(out_path + ".part", out_path)


# The `edit` function writing `server` into the SDK host of the two binaries.
# It is None for the dev LAN address (the recipe's own content).
def server_edit(recipe: Dict[str, Any], server: str) -> Optional[Callable[[str, bytes], bytes]]:
    if urlfix.host_of(server).encode() == urlfix.LAN:
        return None
    names = set(recipe.get("server", {}).get("entries", ()))
    return lambda name, content: urlfix.ios_sdk_host(content, server) if name in names else content


# The installer's IPA step: the unsigned hybrid IPA for `server`, written to `out_path`.
# `rd` is the payload reader and `base_path` the player's decrypted CN IPA.
def build(rd: Any, recipe: Dict[str, Any], base_path: str, out_path: str, row_bytes: Callable[[str], bytes], server: str,
          progress: Callable[[str], None] = print) -> None:
    apply(base_path, recipe, rd.blob, row_bytes, out_path, server_edit(recipe, server), progress)
    progress("IPA %s: %d bytes, UNSIGNED (sign it with your own certificate: Sideloadly, AltStore or zsign)" % (os.path.basename(out_path), os.path.getsize(out_path)))
