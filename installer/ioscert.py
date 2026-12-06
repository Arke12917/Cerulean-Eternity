# Writes the server certificate an iPhone / iPad has to trust into the installer's output folder (hybrid iOS only).
# Android builds skip certificate checks inside the app, but iOS does the TLS work in a system service.
# So the device must trust the certificate itself.
# Signing the app (Sideloadly, AltStore, an own certificate) does not change that.
# The player installs the certificate once and switches its trust on.
# The certificate comes from a file the player gave, else the installer data (the default server's), else the server itself.
from typing import Any, Callable, Dict, Optional, Tuple
import os
import ssl
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import urlfix

# Name of the certificate file written: the .cer ending makes iOS offer to install it as a profile when it is opened.
CER_NAME = "Cerulean_Eternity_server.cer"
# Name of the instructions file written next to it: plain text, so any device can show it.
README_NAME = "README_iOS_certificate.txt"
# Update-server port of the hybrid iOS build (Global uses 443 and CN 8444).
# This project's own choice, the same one addressfix writes into the game.
IOS_PORT = 8443
# Port of an https address that names none.
HTTPS_PORT = 443
# Characters of an error text kept in a log line, so a long network error does not bury the instructions.
ERROR_TEXT_LIMIT = 120
# The first characters of the SHA-256 fingerprint (eight bytes in hex with colons) shown in the progress line.
# The instructions file has all of it.
FINGERPRINT_SHOWN = 23


# The (host, port) the iOS client connects to for `server`: a bare host gets the iOS port, a full URL keeps its own port.
# The same rule as addressfix.server_url, so the certificate is fetched from the address the game will really use.
def host_port(server: str) -> Tuple[str, int]:
    s = server.strip().rstrip("/")
    if "://" not in s:
        return urlfix.host_of(s), IOS_PORT
    rest = s.split("://", 1)[1].split("/", 1)[0]
    host = urlfix.host_of(s)
    return host, int(rest.rsplit(":", 1)[1]) if rest.count(":") == 1 else HTTPS_PORT


# (PEM bytes, where they came from), or (None, the reason none was found).
# A certificate file the player gave wins.
# The default server's own copy stored in the installer data is next.
# Then the installer does not have to trust whatever answers on the network.
# Only another server (the player's own) is asked for its certificate.
def server_pem(idx: Dict[str, Any], blob: Callable[[int], bytes], server: str, cert_path: Optional[str] = None) -> Tuple[Optional[bytes], str]:
    if cert_path:
        with open(cert_path, "rb") as fh:
            return fh.read(), "the certificate file you gave"
    default = idx.get("default_server")
    if server == default and idx.get("server_cert") is not None:
        return blob(idx["server_cert"]), "the installer data (certificate of %s)" % default
    host, port = host_port(server)
    try:
        return urlfix.server_cert(host, port), "fetched from %s:%d" % (host, port)
    except Exception as e:
        return None, "could not fetch it from %s:%d (%s: %s)" % (host, port, type(e).__name__, str(e)[:ERROR_TEXT_LIMIT])


# (common name, SHA-256 fingerprint as 'AA:BB:...', last valid day as 'YYYY-MM-DD') of a PEM certificate.
# The player checks these before trusting it.
# `cryptography` is imported here because only this step needs it.
def describe(pem: bytes) -> Tuple[str, str, str]:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    c = x509.load_pem_x509_certificate(pem)
    cn = c.subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)
    fp = c.fingerprint(hashes.SHA256()).hex().upper()
    after = getattr(c, "not_valid_after_utc", None) or c.not_valid_after
    return str(cn[0].value) if cn else "(no name)", ":".join(fp[i:i + 2] for i in range(0, len(fp), 2)), after.strftime("%Y-%m-%d")


# The player-facing instructions as text.
# `name`, `fingerprint`, `until` and `source` identify the certificate so it can be checked.
# It says the second step (the trust switch) is separate because that is the one players miss.
# Installed but not trusted still fails.
def readme(name: str, fingerprint: str, until: str, source: str) -> str:
    return """Trusting the game's server on your iPhone / iPad (once)
=====================================================

The game only connects when the device itself trusts the server's certificate. Signing the app does NOT do this. It takes two steps on the device and the second one is easy to miss.

0. Get %(cer)s onto the device.
   - If you copied this folder with the installer's "Move Files to Device" window: open the Files app > On My iPad (or On My iPhone) > Black Beacon > this folder, and tap %(cer)s.
   - Otherwise send it to yourself (AirDrop, e-mail, a cloud folder) and open it from there.
1. Tap Allow when it says "Profile Downloaded". Then Settings > General > VPN & Device Management (older iOS: Profiles), tap the downloaded profile, Install, enter your passcode, Install again.
2. SEPARATELY: Settings > General > About > Certificate Trust Settings. Under "Enable full trust for root certificates" switch ON "%(name)s".
   Installed but not trusted is not enough: the game then still shows a network error.

The certificate (check it before you trust it)
  name: %(name)s
  SHA-256: %(fp)s
  valid until: %(until)s
  came from: %(source)s
""" % {"cer": CER_NAME, "name": name, "fp": fingerprint, "until": until, "source": source}


# Writes the .cer (DER form, which iOS opens directly) and the instructions into `out_dir`, and returns the .cer path.
# `idx` is the payload index and `blob` reads a payload blob.
# `server` is the player's server (empty = the payload's) and `cert_path` an optional own certificate.
# `progress` is the log line writer.
# Without a certificate it only warns and returns None: the rest of the install is still correct.
def write(out_dir: str, idx: Dict[str, Any], blob: Callable[[int], bytes], server: Optional[str], cert_path: Optional[str], progress: Callable[[str], None]) -> Optional[str]:
    pem, source = server_pem(idx, blob, server or idx.get("default_server") or "", cert_path)
    if pem is None:
        progress("WARNING: no server certificate was written (%s). The iPhone / iPad cannot connect until it trusts the server's certificate: "
                 "give one with --cert, or see docs/tls-cert.md." % source)
        return None
    name, fp, until = describe(pem)
    path = os.path.join(out_dir, CER_NAME)
    with open(path, "wb") as fh:
        fh.write(ssl.PEM_cert_to_DER_cert(pem.decode("ascii")))
    with open(os.path.join(out_dir, README_NAME), "w", encoding="utf-8") as fh:
        fh.write(readme(name, fp, until, source))
    progress("server certificate for the device written: %s (%s, SHA-256 %s..., valid until %s). On the iPhone / iPad: install it, then switch on its trust in "
             "Settings > General > About > Certificate Trust Settings (%s explains it)" % (CER_NAME, name, fp[:FINGERPRINT_SHOWN], until, README_NAME))
    return path
