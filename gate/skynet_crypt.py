# The client's login key exchange and stream cipher.

import os, struct, base64 as _b64

# Keeps a number to 32 bits, as the 32 bit words of the hash do.
_MASK32 = 0xFFFFFFFF
# Keeps a number to 64 bits, the size of the keys of the exchange.
_MASK64 = 0xFFFFFFFFFFFFFFFF
# The prime of the key exchange, 2^64 - 59, as in the game's own library.
P = 0xFFFFFFFFFFFFFFC5
# The base of the key exchange, 5, as in the game's own library.
G = 5


# The number `a` raised to the power `b`, modulo the prime.
def _pow_mod_p(a: int, b: int) -> int:
    return pow(a % P, b, P)


# Eight random bytes that are not all zero, for a private key of the exchange.
def randomkey() -> bytes:
    while True:
        k = os.urandom(8)
        if k != b"\x00" * 8:
            return k


# The 64 bit number in eight bytes, low byte first.
def _u64_le(b: bytes) -> int:
    return struct.unpack("<Q", b)[0]


# The eight bytes of the number `x`, low byte first, cut to 64 bits.
def _le_u64(x: int) -> bytes:
    return struct.pack("<Q", x & _MASK64)


# The public key for the private key `k` (eight bytes); the number is never zero, and a zero key is refused.
def dhexchange(k: bytes) -> bytes:
    assert len(k) == 8
    x = _u64_le(k)
    if x == 0:
        raise ValueError("dh key can't be 0")
    return _le_u64(_pow_mod_p(G, x))


# The secret that the public key `p` and the private key `k` (eight bytes each) agree on.
def dhsecret(p: bytes, k: bytes) -> bytes:
    assert len(p) == 8 and len(k) == 8
    xx = _u64_le(p)
    yy = _u64_le(k)
    if xx == 0 or yy == 0:
        raise ValueError("dh values can't be 0")
    return _le_u64(_pow_mod_p(xx, yy))


# The 64 constants of the MD5 steps.
_K = [
    3614090360, 3905402710, 606105819, 3250441966, 4118548399, 1200080426, 2821735955, 4249261313,
    1770035416, 2336552879, 4294925233, 2304563134, 1804603682, 4254626195, 2792965006, 1236535329,
    4129170786, 3225465664, 643717713, 3921069994, 3593408605, 38016083, 3634488961, 3889429448,
    568446438, 3275163606, 4107603335, 1163531501, 2850285829, 4243563512, 1735328473, 2368359562,
    4294588738, 2272392833, 1839030562, 4259657740, 2763975236, 1272893353, 4139469664, 3200236656,
    681279174, 3936430074, 3572445317, 76029189, 3654602809, 3873151461, 530742520, 3299628645,
    4096336452, 1126891415, 2878612391, 4237533241, 1700485571, 2399980690, 4293915773, 2240044497,
    1873313359, 4264355552, 2734768916, 1309151649, 4149444226, 3174756917, 718787259, 3951481745,
]
# How far each of the 64 MD5 steps turns its word to the left.
_R = [
    7, 12, 17, 22, 7, 12, 17, 22,
    7, 12, 17, 22, 7, 12, 17, 22,
    5, 9, 14, 20, 5, 9, 14, 20,
    5, 9, 14, 20, 5, 9, 14, 20,
    4, 11, 16, 23, 4, 11, 16, 23,
    4, 11, 16, 23, 4, 11, 16, 23,
    6, 10, 15, 21, 6, 10, 15, 21,
    6, 10, 15, 21, 6, 10, 15, 21,
]


# The 32 bit number `x` turned `c` bits to the left.
def _rot(x: int, c: int) -> int:
    x &= _MASK32
    return ((x << c) | (x >> (32 - c))) & _MASK32


# The four words that one raw MD5 block of the 16 words `w` gives, without the padding and the length.
def _digest_md5(w: list) -> list:
    a, b, c, d = 0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476
    for i in range(64):
        if i < 16:
            f = (b & c) | ((~b & _MASK32) & d)
            g = i
        elif i < 32:
            f = (d & b) | ((~d & _MASK32) & c)
            g = (5 * i + 1) % 16
        elif i < 48:
            f = b ^ c ^ d
            g = (3 * i + 5) % 16
        else:
            f = c ^ (b | (~d & _MASK32))
            g = (7 * i) % 16
        f &= _MASK32
        temp = d
        d = c
        c = b
        b = (b + _rot((a + f + _K[i] + w[g]) & _MASK32, _R[i])) & _MASK32
        a = temp
    return [a & _MASK32, b & _MASK32, c & _MASK32, d & _MASK32]


# The 8 byte value that the game's `hmac64` gives for `x8` and `y8`.
# It is one raw MD5 block over the two keys repeated four times, folded to 64 bits.
def hmac64(x8: bytes, y8: bytes) -> bytes:
    assert len(x8) == 8 and len(y8) == 8
    x0, x1 = struct.unpack("<II", x8)
    y0, y1 = struct.unpack("<II", y8)
    w = []
    for _ in range(4):
        w += [x1, x0, y1, y0]
    r = _digest_md5(w)
    return struct.pack("<II", (r[2] ^ r[3]) & _MASK32, (r[0] ^ r[1]) & _MASK32)


# The 32 byte stream cipher key from the 8 byte `secret8`: four `hmac64` values, counted from `start`.
def make_rc4_key(secret8: bytes, start: int = 0) -> bytes:
    return b"".join(hmac64(secret8, struct.pack("<Q", n)) for n in range(start, start + 4))


# Pure-Python RC4, used when pycryptodome is not installed.
class _PyRC4:
    # Sets up the cipher state from `key`.
    def __init__(self, key) -> None:
        S = list(range(256))
        j = 0
        kl = len(key)
        for i in range(256):
            j = (j + S[i] + key[i % kl]) & 0xFF
            S[i], S[j] = S[j], S[i]
        self.S = S    # the 256 byte permutation of the cipher
        self.i = 0    # the first index of the cipher, moved by every byte
        self.j = 0    # the second index of the cipher, moved by every byte

    # The bytes `data` run through the cipher; the same call encrypts and decrypts, and the state moves on.
    def crypt(self, data: dict):
        S = self.S
        i = self.i
        j = self.j
        out = bytearray(len(data))
        for n, ch in enumerate(data):
            i = (i + 1) & 0xFF
            j = (j + S[i]) & 0xFF
            S[i], S[j] = S[j], S[i]
            out[n] = ch ^ S[(S[i] + S[j]) & 0xFF]
        self.i = i
        self.j = j
        return bytes(out)


try:
    from Crypto.Cipher import ARC4 as _ARC4

    # The stream cipher of one direction of a connection.
    class RC4:
        # Sets up the cipher from `key`.
        def __init__(self, key: bytes) -> None:
            self._c = _ARC4.new(bytes(key))    # the library's cipher, which does the same work as _PyRC4 faster

        # The bytes `data` run through the cipher; the same call encrypts and decrypts, and the state moves on.
        def crypt(self, data: dict) -> bytes:
            return self._c.encrypt(bytes(data))
except ImportError:
    RC4 = _PyRC4


# The bytes `b` as base64 text.
def base64encode(b: bytes) -> str:
    return _b64.b64encode(b).decode("ascii")


# The bytes of the base64 text or bytes `s`.
def base64decode(s):
    if isinstance(s, str):
        s = s.encode("ascii")
    return _b64.b64decode(s)
