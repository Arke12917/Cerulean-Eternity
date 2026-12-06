# APK Signature Scheme v2 in pure Python (it needs only `cryptography`): signs an APK with the player's own key, and verifies one.
# Why v2 only: the game's minSdk is 26 (Android 8), v2 is enforced from Android 7, and the original APKs carry the same v2 block.
# That also means no Java or apksigner is needed on the player's machine.
# An APK is [zip entries][APK Signing Block][central directory][end of central directory].
# Version 2 signs a digest of those three parts, each cut into 1 MB chunks.
# The end record is digested with its central-directory offset replaced by the signing block's offset.
# A chunk digest is SHA-256(0xA5 || u32 length || chunk).
# The top digest is SHA-256(0x5A || u32 chunk count || chunk digests).
# The signing block is: u64 size | (u64 length, u32 id, value)... | u64 size | "APK Sig Block 42".
# The id of v2 is 0x7109871A.
from typing import Any, BinaryIO, List, Tuple, cast
import datetime
import hashlib
import os
import struct

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from cryptography.x509.oid import NameOID

# Bytes per digest chunk: 1 MB is what the v2 scheme fixes.
CHUNK = 1 << 20
# Id of the v2 signature pair inside the signing block.
V2_ID = 0x7109871A
# The 16 bytes that end every signing block.
MAGIC = b"APK Sig Block 42"
# The one algorithm this signer writes (RSA PKCS#1 v1.5 with SHA-256).
# The verifier accepts only it too, which is enough for the APKs this project builds and the originals.
ALG_RSA_PKCS1_SHA256 = 0x0103
# Signature of the end-of-central-directory record, and the longest it can be (22 fixed bytes plus a comment of up to 65535).
EOCD_SIG = b"PK\x05\x06"
# The longest an end-of-central-directory record can be: 22 fixed bytes plus a zip comment of up to 65535 bytes.
EOCD_MAX = 65535 + 22
# Prefix bytes of the two digest levels: the v2 scheme fixes them.
CHUNK_PREFIX, TOP_PREFIX = b"\xa5", b"\x5a"
# Bytes of the trailer of a signing block: its size repeated (u64) and the magic.
# The size field counts everything after the first size field.
BLOCK_TRAILER = 8 + len(MAGIC)
# Position of the central directory size and offset inside the end record, and of the offset field alone.
EOCD_CD_SIZE_AT, EOCD_CD_OFFSET_AT = 12, 16
# Properties of the generated key.
# RSA with the usual exponent, 2048 bits, valid thirty years.
# An APK signing key must outlive the app, and Android checks the date only when installing.
RSA_EXPONENT, RSA_BITS, KEY_YEARS = 65537, 2048, 30
# Name in the generated certificate: it shows which tool made the key.
KEY_NAME = "Cerulean Eternity player key"
# Days the certificate's start is moved back, so a clock that runs a little slow does not make it "not yet valid".
START_MARGIN_DAYS = 1
# Permission bits of the key file: the owner alone may read it.
KEY_FILE_MODE = 0o600

# What _locate returns: (entries_end, cd_offset, cd_size, eocd_offset, eocd bytes).
Located = Tuple[int, int, int, int, bytes]


# Where the three signed parts are: (entries_end, cd_offset, cd_size, eocd_offset, eocd bytes).
# `entries_end` is the start of any existing signing block, found through the magic just before the central directory.
def _locate(f: BinaryIO) -> Located:
    f.seek(0, 2)
    size = f.tell()
    tail = min(size, EOCD_MAX)
    f.seek(size - tail)
    buf = f.read(tail)
    i = buf.rfind(EOCD_SIG)
    if i < 0:
        raise ValueError("no end-of-central-directory record")
    eocd_off = size - tail + i
    eocd = buf[i:]
    cd_size, cd_off = struct.unpack("<II", eocd[EOCD_CD_SIZE_AT:EOCD_CD_OFFSET_AT + 4])
    entries_end = cd_off
    if cd_off >= BLOCK_TRAILER:
        f.seek(cd_off - BLOCK_TRAILER)
        last = f.read(BLOCK_TRAILER)
        if last[8:] == MAGIC:
            block_size = struct.unpack("<Q", last[:8])[0]
            entries_end = cd_off - (block_size + 8)
    return entries_end, cd_off, cd_size, eocd_off, eocd


# The v2 top-level digest (SHA-256) over the entries, the central directory and the end record.
# The end record is taken with its cd offset set to `entries_end`.
def _digest(f: BinaryIO, entries_end: int, cd_off: int, cd_size: int, eocd: bytes) -> bytes:
    eocd = eocd[:EOCD_CD_OFFSET_AT] + struct.pack("<I", entries_end) + eocd[EOCD_CD_OFFSET_AT + 4:]
    digests: List[bytes] = []

    # Appends the digest of every chunk of the `length` bytes at `start`.
    def section(start: int, length: int) -> None:
        f.seek(start)
        left = length
        while left > 0:
            n = min(CHUNK, left)
            digests.append(hashlib.sha256(CHUNK_PREFIX + struct.pack("<I", n) + f.read(n)).digest())
            left -= n

    section(0, entries_end)
    section(cd_off, cd_size)
    digests.append(hashlib.sha256(CHUNK_PREFIX + struct.pack("<I", len(eocd)) + eocd).digest())
    return hashlib.sha256(TOP_PREFIX + struct.pack("<I", len(digests)) + b"".join(digests)).digest()


# `b` with its length in front (u32), the way the signing block nests its fields.
def _lp(b: bytes) -> bytes:
    return struct.pack("<I", len(b)) + b


# The player's own signing key and certificate from the PEM file `path`, made on first use.
# Android only updates an installed app with a build signed by the SAME key, so the file has to be kept and never shared.
def load_or_create_key(path: str) -> Tuple[Any, x509.Certificate]:
    if os.path.exists(path):
        with open(path, "rb") as fh:
            data = fh.read()
        return serialization.load_pem_private_key(data, None), x509.load_pem_x509_certificate(data)
    key = rsa.generate_private_key(RSA_EXPONENT, RSA_BITS)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, KEY_NAME)])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=START_MARGIN_DAYS)).not_valid_after(now + datetime.timedelta(days=365 * KEY_YEARS))
            .sign(key, hashes.SHA256()))
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()) + cert.public_bytes(serialization.Encoding.PEM)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as out:
        out.write(pem)
    try:
        os.chmod(path, KEY_FILE_MODE)
    except OSError:
        pass
    return key, cert


# The APK signing block holding one v2 signature of `digest` made with `key`, with `cert` as its certificate.
def _signing_block(digest: bytes, key: Any, cert: x509.Certificate) -> bytes:
    cert_der = cert.public_bytes(serialization.Encoding.DER)
    signed_data = _lp(_lp(struct.pack("<II", ALG_RSA_PKCS1_SHA256, len(digest)) + digest)) + _lp(_lp(cert_der)) + _lp(b"")
    signature = key.sign(signed_data, padding.PKCS1v15(), hashes.SHA256())
    pub = cert.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    signer = _lp(signed_data) + _lp(_lp(struct.pack("<II", ALG_RSA_PKCS1_SHA256, len(signature)) + signature)) + _lp(pub)
    pair_value = _lp(_lp(signer))
    pair = struct.pack("<QI", len(pair_value) + 4, V2_ID) + pair_value
    size = len(pair) + BLOCK_TRAILER
    return struct.pack("<Q", size) + pair + struct.pack("<Q", size) + MAGIC


# Writes `dst`: the APK `src` with any existing signing block removed and a fresh v2 block added.
# The v1 META-INF files are the caller's business (ziprecipe drops them), because a v1 signature would not match the new content.
def sign(src: str, dst: str, key: Any, cert: x509.Certificate) -> None:
    with open(src, "rb") as f:
        entries_end, cd_off, cd_size, _eocd_off, eocd = _locate(f)
        block = _signing_block(_digest(f, entries_end, cd_off, cd_size, eocd), key, cert)
        new_eocd = eocd[:EOCD_CD_OFFSET_AT] + struct.pack("<I", entries_end + len(block)) + eocd[EOCD_CD_OFFSET_AT + 4:]
        with open(dst + ".part", "wb") as out:
            f.seek(0)
            left = entries_end
            while left > 0:
                data = f.read(min(CHUNK, left))
                out.write(data)
                left -= len(data)
            out.write(block)
            f.seek(cd_off)
            out.write(f.read(cd_size))
            out.write(new_eocd)
    os.replace(dst + ".part", dst)


# The bytes of the v2 signer sequence inside the signing block of the APK at `path`.
# Also the digest the APK's contents really have.
def _read_v2(path: str) -> Tuple[bytes, bytes]:
    with open(path, "rb") as f:
        entries_end, cd_off, cd_size, _eocd_off, eocd = _locate(f)
        if entries_end == cd_off:
            raise ValueError("no APK signing block")
        f.seek(entries_end)
        total = struct.unpack("<Q", f.read(8))[0]
        body = f.read(total - BLOCK_TRAILER)
        digest = _digest(f, entries_end, cd_off, cd_size, eocd)
    pos, signers = 0, None
    while pos < len(body):
        n, pid = struct.unpack_from("<QI", body, pos)
        if pid == V2_ID:
            signers = body[pos + 12:pos + 8 + n]
        pos += 8 + n
    if signers is None:
        raise ValueError("no v2 signature in the signing block")
    return signers, digest


# Checks one signer record `s` against `digest`.
# Returns the SHA-256 fingerprint of its certificate, or raises ValueError for any mismatch.
def _check_signer(s: bytes, digest: bytes) -> str:
    sd_len = struct.unpack_from("<I", s, 0)[0]
    signed_data, rest = s[4:4 + sd_len], s[4 + sd_len:]
    sig_seq_len = struct.unpack_from("<I", rest, 0)[0]
    sigs, rest2 = rest[4:4 + sig_seq_len], rest[4 + sig_seq_len:]
    pub = rest2[4:4 + struct.unpack_from("<I", rest2, 0)[0]]
    dseq_len = struct.unpack_from("<I", signed_data, 0)[0]
    dseq = signed_data[4:4 + dseq_len]
    cseq_off = 4 + dseq_len
    cert_der = signed_data[cseq_off + 8:cseq_off + 8 + struct.unpack_from("<I", signed_data, cseq_off + 4)[0]]
    q = 0
    found = False
    while q < len(dseq):
        dl = struct.unpack_from("<I", dseq, q)[0]
        alg, dg_len = struct.unpack_from("<II", dseq, q + 4)
        if alg == ALG_RSA_PKCS1_SHA256 and dseq[q + 12:q + 12 + dg_len] == digest:
            found = True
        q += 4 + dl
    if not found:
        raise ValueError("digest in the signature does not match the APK contents")
    alg, sg_len = struct.unpack_from("<II", sigs, 4)
    signature = sigs[12:12 + sg_len]
    cert = x509.load_der_x509_certificate(cert_der)
    if cert.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo) != pub:
        raise ValueError("public key does not match the certificate")
    if alg != ALG_RSA_PKCS1_SHA256:
        raise ValueError("signature algorithm 0x%x not handled by this verifier" % alg)
    cast(RSAPublicKey, cert.public_key()).verify(signature, signed_data, padding.PKCS1v15(), hashes.SHA256())
    return hashlib.sha256(cert_der).hexdigest()


# Checks every v2 signer of the APK at `path` and returns their certificates' SHA-256 fingerprints.
# Raises ValueError when a digest or signature does not match.
def verify(path: str) -> List[str]:
    signers, digest = _read_v2(path)
    out: List[str] = []
    seq_len = struct.unpack_from("<I", signers, 0)[0]
    p = 4
    while p < 4 + seq_len:
        slen = struct.unpack_from("<I", signers, p)[0]
        out.append(_check_signer(signers[p + 4:p + 4 + slen], digest))
        p += 4 + slen
    return out
