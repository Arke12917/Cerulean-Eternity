# Signs and checks the release index of the in-game updater, with Ed25519.
# The updater downloads files from a public place (a GitHub release), so the only thing that makes a download trustworthy is this signature.
# The index lists every update file with its SHA-256; the signature covers the index bytes exactly.
# The game carries the public keys; the private key stays on the maintainer's computer and is never committed.
# Two public keys are accepted at once, so a key can be replaced: the game is updated to carry the new one before the old one is retired.
from typing import Iterable
from Crypto.PublicKey import ECC
from Crypto.Signature import eddsa

# The signature scheme and curve: Ed25519 as RFC 8032 defines it. The game's C# check is written to the same standard.
CURVE = "Ed25519"
MODE = "rfc8032"
# Bytes of a raw Ed25519 public key and of a signature, both fixed by the standard.
PUBLIC_KEY_SIZE = 32
SIGNATURE_SIZE = 64


# A new key pair as (private key PEM text, raw 32-byte public key). The private key is returned for the caller to store outside any repository.
def generate() -> "tuple[str, bytes]":
    key = ECC.generate(curve=CURVE)
    return key.export_key(format="PEM"), key.public_key().export_key(format="raw")


# The 64-byte signature of `data` made with the private key in the PEM text `private_pem`.
def sign(private_pem: str, data: bytes) -> bytes:
    return eddsa.new(ECC.import_key(private_pem), MODE).sign(data)


# True when `signature` is a valid signature of `data` by the raw public key `public_key`.
def verify_one(public_key: bytes, data: bytes, signature: bytes) -> bool:
    if len(public_key) != PUBLIC_KEY_SIZE or len(signature) != SIGNATURE_SIZE:
        return False
    try:
        key = eddsa.import_public_key(public_key)
        eddsa.new(key, MODE).verify(data, signature)
    except (ValueError, TypeError):
        return False
    return True


# True when `signature` is valid for `data` under any of the accepted public keys.
def verify(public_keys: Iterable[bytes], data: bytes, signature: bytes) -> bool:
    return any(verify_one(k, data, signature) for k in public_keys)
