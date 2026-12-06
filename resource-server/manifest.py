# The file manifest of an update root: merging an overlay into it and describing it.
# The update server and the manifest builder share it.

import hashlib
import json
import os
from typing import Optional

# The manifest the game downloads, and its descriptor.
# The game asks for the descriptor first and downloads the manifest only if it changed.
MANIFEST_NAME = "update_version_md5"
DESCRIPTOR_NAME = MANIFEST_NAME + ".md5"
# The name the overlay's extra rows are kept under, next to the files of the overlay.
OVERLAY_NAME = MANIFEST_NAME + ".overlay.json"
# The manifest fields the descriptor copies from the manifest, each with the value it gets when the manifest has none.
# The descriptor's own checksum field is added next to them.
DESCRIPTOR_COPIED = (("MajorVersion", 100), ("ResVersion", 0), ("Uuid", ""))


# The manifest `raw` with the rows of the overlay folder's overlay file added, as compact JSON bytes.
# Rows of the overlay replace rows of the same file name.
# `raw` is returned unchanged when there is no overlay file or it has no rows.
# A manifest that cannot be read raises, so the server can say so and serve the plain manifest.
def merge_overlay(raw: bytes, overlay_root: Optional[str]) -> bytes:
    path = os.path.join(overlay_root, OVERLAY_NAME) if overlay_root else ""
    if not path or not os.path.isfile(path):
        return raw
    with open(path, encoding="utf-8") as handle:
        added = json.load(handle).get("Versions", {})
    if not added:
        return raw
    manifest = json.loads(raw.decode("utf-8"))
    manifest.setdefault("Versions", {}).update(added)
    return json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


# The descriptor of the manifest `manifest_bytes`: its checksum (lower case, as the game compares it) and the version fields.
# A manifest that cannot be read gets the defaults for those fields.
def descriptor(manifest_bytes: bytes) -> dict:
    try:
        manifest = json.loads(manifest_bytes.decode("utf-8"))
    except ValueError:
        manifest = {}
    found = {"Md5": hashlib.md5(manifest_bytes).hexdigest()}
    for name, default in DESCRIPTOR_COPIED:
        found[name] = manifest.get(name, default)
    return found


# The descriptor as the bytes the server sends.
def descriptor_bytes(manifest_bytes: bytes) -> bytes:
    return json.dumps(descriptor(manifest_bytes), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
