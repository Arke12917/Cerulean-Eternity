# Builds the manifest of a player's OWN manifest-only server (resource-server --manifest-only).
# The rows of files that carry the server address (the address bundle, the Lua packs that name the server) depend on it.
# Their md5 and size change with it.
# So a server at another address than the payload's default must list the rows of the files ITS installer wrote.
# This takes the payload's template manifest (the default server's) and replaces those rows by what the installer just produced.
# Every other row, the version fields and the descriptor format stay as the template has them.
from typing import Any, Dict, Tuple
import hashlib
import json
import os

# The descriptor fields copied from the manifest, each with the value used when the manifest has none.
# They are the same three as DESCRIPTOR_COPIED in resource-server/manifest.py.
# So the descriptor matches the one that server would write itself.
DESCRIPTOR_FIELDS = (("MajorVersion", 100), ("ResVersion", 0), ("Uuid", ""))


# Whether the bytes of this payload row change with the server address.
# The address bundle, and a Lua pack that carries the dev address.
def depends_on_server(row: Dict[str, Any]) -> bool:
    return row["k"] == "address" or bool(row.get("lan"))


# {file name: (md5, size)} for the address-dependent rows of payload `index`, as the installer wrote them.
# `built` is installer_manifest.json "files".
# A row this run did not produce (--only) is left out, so it keeps the template's value.
def server_rows(index: Dict[str, Any], built: Dict[str, Dict[str, Any]]) -> Dict[str, Tuple[str, int]]:
    return {n: (built[n]["md5"], built[n]["size"]) for n, r in index["rows"].items() if depends_on_server(r) and n in built}


# (manifest bytes, descriptor bytes) of the `template` manifest with the rows in `rows` replaced.
# A row the template does not have is an error: the server would list a file the payload does not know.
# The descriptor is the small file the game asks for first: the md5 of the manifest bytes plus the version fields.
def build(template: bytes, rows: Dict[str, Tuple[str, int]]) -> Tuple[bytes, bytes]:
    data = json.loads(template.decode("utf-8"))
    for name, (md5, size) in rows.items():
        if name not in data["Versions"]:
            raise KeyError("the template manifest has no row for " + name)
        data["Versions"][name]["Md5"], data["Versions"][name]["Size"] = md5, size
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    desc: Dict[str, Any] = {"Md5": hashlib.md5(raw).hexdigest()}
    for field, default in DESCRIPTOR_FIELDS:
        desc[field] = data.get(field, default)
    return raw, json.dumps(desc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


# Writes update_version_md5 and update_version_md5.md5 into `folder` (made when missing) and returns the descriptor text.
# Both files go to the server's folder, then its update service is restarted.
def write(folder: str, template: bytes, rows: Dict[str, Tuple[str, int]]) -> str:
    raw, desc = build(template, rows)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "update_version_md5"), "wb") as fh:
        fh.write(raw)
    with open(os.path.join(folder, "update_version_md5.md5"), "wb") as fh:
        fh.write(desc)
    return desc.decode("utf-8")
