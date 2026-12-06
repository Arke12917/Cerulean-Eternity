# Writes the player's server address into the files that carry the dev LAN address (192.168.0.115) as plain text.
# The installer step "server address".
# It covers the Lua packs, classes.dex of the CN APK, the iOS SDK host constant and the APK's trust-anchor certificate.
# Lua 5.4 string constants are a size byte followed by the bytes, with no offsets elsewhere.
# The size byte is len + 1, and the high bit marks the last varint byte.
# So a pack's substitution is local, and Pack.build keeps the container.
from typing import Any, Callable, Dict, Optional, Tuple
import hashlib
import os
import ssl
import struct
import tempfile
import zlib

# The dev LAN address the patched files carry.
LAN = b"192.168.0.115"
# The high bit of a Lua string size byte: set, it marks the last byte of the size.
LUA_SIZE_LAST = 0x80
# A one-byte Lua string size holds the length plus one in its low seven bits, so the text must be shorter than this.
LUA_SIZE_LIMIT = 127
# Printable ASCII, the characters a Lua constant holding an address can contain around the address.
PRINTABLE_FROM, PRINTABLE_TO = 32, 127
# The SDK host text in the hybrid iOS binary (29 characters, stored length 29).
# A new address has to fit in this space, because it is written in place.
IOS_SDK_HOST = b"https://192.168.0.115:8443/xx"
# Port in that iOS SDK host text.
IOS_SDK_PORT = 8443
# Bytes of one field of a Mach-O CFString constant {isa, flags, ptr, LENGTH}: four 8-byte fields.
CFSTRING_FIELD = 8
# Mask of the target address inside a chained-fixup pointer of an arm64 binary (DYLD_CHAINED_PTR_64 keeps it in the low 36 bits).
CHAINED_TARGET_MASK = 0xFFFFFFFFF
# Dex header: the Adler-32 checksum is at byte 8, the SHA-1 signature at bytes 12..32 and covers everything after it.
# The signature is made first and the checksum covers it.
DEX_CHECKSUM_AT, DEX_SIGNATURE_AT, DEX_BODY_AT = 8, 12, 32
# Seconds to wait when fetching a server's certificate.
CERT_TIMEOUT = 10
# Prefix of the temporary folder made for one pack.
TEMP_PREFIX = "bb_url_"


# The bare host of a `--server` value: `52.56.233.31` from `52.56.233.31`, `https://52.56.233.31:443` or `https://host/`.
def host_of(server: str) -> str:
    s = server.strip().rstrip("/")
    s = s.split("://", 1)[-1]
    return s.split("/", 1)[0].rsplit(":", 1)[0] if s.count(":") == 1 else s.split("/", 1)[0]


# The start of the printable run of ASCII bytes that contains position `j` of `body`, and its end.
def _run_around(body: bytes, j: int) -> Tuple[int, int]:
    s = j
    while s > 0 and PRINTABLE_FROM <= body[s - 1] < PRINTABLE_TO:
        s -= 1
    e = j
    while e < len(body) and PRINTABLE_FROM <= body[e] < PRINTABLE_TO:
        e += 1
    return s, e


# `body` (a Lua 5.4 chunk) with the LAN address replaced by `host` inside every string constant that contains it.
# The size byte is fixed up.
# The size byte just before the constant must say exactly the length found.
# Otherwise the text is not a one-byte-size constant and the edit would corrupt the chunk.
def subst_lua(body: bytes, host: str) -> bytes:
    new_host = host.encode()
    out = bytearray()
    i = 0
    while True:
        j = body.find(LAN, i)
        if j < 0:
            out += body[i:]
            return bytes(out)
        s, e = _run_around(body, j)
        size = body[s - 1]
        if not (size & LUA_SIZE_LAST and (size & (LUA_SIZE_LAST - 1)) == e - s + 1):
            raise ValueError("the string around the LAN address is not a one-byte-size Lua constant: %r" % body[s:e])
        text = body[s:e].replace(LAN, new_host)
        if len(text) + 1 >= LUA_SIZE_LIMIT:
            raise ValueError("server address too long for a one-byte string size: %r" % text)
        out += body[i:s - 1] + bytes([LUA_SIZE_LAST | (len(text) + 1)]) + text
        i = e


# The pack `data` with the server's host; a pack without the LAN address comes back unchanged.
# `key` is the RC4 key and `tmp_dir` where the temporary files go (the default when None).
# They are removed afterwards where the OS allows.
def pack_server(data: bytes, key: bytes, server: str, tmp_dir: Optional[str] = None) -> bytes:
    from packfile import Pack
    host = host_of(server)
    with tempfile.TemporaryDirectory(prefix=TEMP_PREFIX, dir=tmp_dir, ignore_cleanup_errors=True) as d:
        src, dst = os.path.join(d, "in.ab"), os.path.join(d, "out.ab")
        with open(src, "wb") as fh:
            fh.write(data)
        pack = Pack(src, key)
        if not any(LAN in b for _, b in pack.chunks):
            return data
        chunks = [(n, subst_lua(b, host) if LAN in b else b) for n, b in pack.chunks]
        return pack.build(chunks, dst)


# classes.dex with `https://192.168.0.115:<port>` replaced by a string of the SAME length.
# A dex string table is sorted and packed, so the length cannot change: the port gets leading zeros (`08444` parses as 8444).
# The dex checksum and SHA-1 signature are then calculated again.
def dex_host(dex: bytes, server: str, port: int) -> bytes:
    old = ("https://%s:%d" % (LAN.decode(), port)).encode()
    host = host_of(server)
    zeros = len(old) - len("https://%s:%d" % (host, port))
    if zeros < 0:
        raise ValueError("server address %r is longer than the dex string allows (%d characters)" % (host, len(old)))
    new = ("https://%s:%s%d" % (host, "0" * zeros, port)).encode()
    if dex.count(old) != 1:
        raise ValueError("classes.dex has %d copies of the SDK host string" % dex.count(old))
    out = bytearray(dex)
    at = out.index(old)
    out[at:at + len(old)] = new
    out[DEX_SIGNATURE_AT:DEX_BODY_AT] = hashlib.sha1(bytes(out[DEX_BODY_AT:])).digest()
    struct.pack_into("<I", out, DEX_CHECKSUM_AT, zlib.adler32(bytes(out[DEX_SIGNATURE_AT:])) & 0xFFFFFFFF)
    return bytes(out)


# The offset of the one CFString constant of the Mach-O `data` whose characters are at virtual address `va`.
# The address may also be `va` minus the image base. Otherwise ValueError.
def _cfstring_at(data: bytes, va: int, imagebase: int) -> int:
    hits = [i for i in range(0, len(data) - 2 * CFSTRING_FIELD, CFSTRING_FIELD)
            if struct.unpack_from("<Q", data, i + CFSTRING_FIELD)[0] == len(IOS_SDK_HOST)
            and (struct.unpack_from("<Q", data, i)[0] & CHAINED_TARGET_MASK) in (va, va - imagebase)]
    if len(hits) != 1:
        raise ValueError("expected one CFString struct for the SDK host, found %d" % len(hits))
    return hits[0]


# The Mach-O `data` with the SDK host constant set to `https://<host>:8443/xx`.
# The text is written in place (NUL padded).
# The length field of the constant {isa, flags, ptr, LENGTH} is set to the new length.
def ios_sdk_host(data: bytes, server: str) -> bytes:
    import lief
    new = ("https://%s:%d/xx" % (host_of(server), IOS_SDK_PORT)).encode()
    if len(new) > len(IOS_SDK_HOST):
        raise ValueError("a server address longer than the old one does not fit in place")
    old = IOS_SDK_HOST + b"\x00"
    if data.count(old) != 1:
        raise ValueError("the binary has %d copies of the SDK host string" % data.count(old))
    off = data.index(old)
    binary: Any = lief.parse(list(data))
    if binary.__class__.__name__ == "FatBinary":
        binary = binary.at(0)
    hit = _cfstring_at(data, binary.offset_to_virtual_address(off), binary.imagebase)
    out = bytearray(data)
    out[off:off + len(old)] = new + b"\x00" * (len(old) - len(new))
    struct.pack_into("<Q", out, hit + CFSTRING_FIELD, len(new))
    return bytes(out)


# The certificate (PEM text as bytes) the server presents on `host`:`port`.
# It is taken without validation because our servers use a self-signed one.
def server_cert(host: str, port: int, timeout: float = CERT_TIMEOUT) -> bytes:
    return ssl.get_server_certificate((host, port), timeout=timeout).encode()


# The `edit(name, content) -> content` function for ziprecipe.apply.
# It is None when the APK recipe has no server-bound entries or the server is the LAN one.
# `spec` = {"dex": {"entry", "port"}, "cert": {"entry", "blob"}}.
# The certificate is `cert_pem` (a --cert file), else the payload's own for the default server (`blob` reads it).
# Else it is fetched from the server's port.
def apk_edit(spec: Optional[Dict[str, Any]], server: str, default_server: Optional[str], blob: Callable[[int], bytes],
             cert_pem: Optional[bytes] = None) -> Optional[Callable[[str, bytes], bytes]]:
    if not spec or host_of(server).encode() == LAN:
        return None
    host = host_of(server)
    cert = cert_pem
    if cert is None and "cert" in spec:
        cert = blob(spec["cert"]["blob"]) if server == default_server else server_cert(host, spec["dex"]["port"])

    # The new content of the entry `name`: the dex with the host, the certificate, or `content` unchanged.
    def edit(name: str, content: bytes) -> bytes:
        if "dex" in spec and name == spec["dex"]["entry"]:
            return dex_host(content, server, spec["dex"]["port"])
        if "cert" in spec and name == spec["cert"]["entry"]:
            assert cert is not None
            return cert
        return content
    return edit
