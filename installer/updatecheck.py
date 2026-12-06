# A non-blocking "is this installer data out of date?" notice for the progress log.
# The payload stores the server's manifest as it was when the payload was made.
# The live server serves a small descriptor of its own manifest.
# When the two differ the server has newer game files than the payload knows.
# Then the files this run writes may not match what the server lists.
# The check only ever returns a text.
# An unreachable server, a slow answer or an odd reply gives a short note or nothing and never stops the install.
# It is made only for the payload's own server, because a player's own server has its own manifest.
from typing import Any, Callable, Dict, Optional
import json
import os
import ssl
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import servermanifest
import urlfix

# Update-server port of each target, the same ports the games and urlfix use.
# This project's own choice, one per client so the three can share a host.
PORTS = {"global": 443, "cn": 8444, "ios": 8443}
# Seconds to wait for the server: short on purpose, because a notice must not hold the install back.
TIMEOUT = 4


# The descriptor dictionary served by the update server at `host`:`port`, waiting at most `timeout` seconds.
# Our servers use a self-signed certificate (the game does not validate it either), so it is not verified here.
def live_descriptor(host: str, port: int, timeout: float = TIMEOUT) -> Dict[str, Any]:
    context = ssl._create_unverified_context()
    with urllib.request.urlopen("https://%s:%d/update_version_md5.md5" % (host, port), timeout=timeout, context=context) as reply:
        return json.loads(reply.read().decode("utf-8"))


# A text for the log, or None when there is nothing to say.
# `rd` is the payload reader and `index` its index.
# `server` is the player's server and `fetch(host, port)` how to ask a server (replaceable for tests).
def check(rd: Any, index: Dict[str, Any], server: str, fetch: Callable[[str, int], Dict[str, Any]] = live_descriptor) -> Optional[str]:
    if "server_manifest" not in index or server != index.get("default_server"):
        return None
    try:
        mine = json.loads(servermanifest.build(rd.blob(index["server_manifest"]), {})[1].decode("utf-8"))
        live = fetch(urlfix.host_of(server), PORTS[index["target"]])
    except Exception as e:
        return "note: could not ask the server whether this installer data is up to date (%s); continuing" % type(e).__name__
    if live.get("Md5") == mine.get("Md5"):
        return "this installer data is up to date with the server"
    return ("NOTE: the server has newer game files than this installer data was made for (server version %s, this data %s). "
            "You can continue, but the result may be out of date: look for a newer installer / installer data." % (live.get("ResVersion", "?"), mine.get("ResVersion", "?")))
