using System;
using System.Security.Cryptography;

// Ed25519 signature check for the in-game updater, a port of TweetNaCl's crypto_sign_open (public domain).
// Only the check is here: the game never signs. It uses long and byte arrays only, because the updater DLL can only carry plain base-library code.
// The field is GF(2^255 - 19) held as 16 limbs of 16 bits in a long[16], as TweetNaCl does.
namespace Game
{
    public static partial class CeUpdate
    {
        // The curve constant d, twice d, the base point's x and y, and sqrt(-1), as 16-bit limbs of a field element.
        // They are the numbers RFC 8032 gives, converted to limbs by a script and checked against TweetNaCl's own tables.
        // They are built by InitCurve on first use from hex text: the tool that copies this class into the game's DLL copies no static constructor and no array-literal data.
        private static long[] CurveD, CurveD2, BaseX, BaseY, SqrtM1, OrderL;

        // Reads space-separated hex numbers into a long array.
        private static long[] Hex(string text)
        {
            string[] parts = text.Split(' ');
            long[] r = new long[parts.Length];
            for (int i = 0; i < parts.Length; i++) r[i] = Convert.ToInt64(parts[i], 16);
            return r;
        }

        // Fills the curve constants once. OrderL is the group order L (2^252 + 27742317777372353535851937790883648493) as 32 little-endian bytes, used to reduce the hash modulo L.
        private static void InitCurve()
        {
            if (CurveD != null) return;
            CurveD2 = Hex("f159 26b2 9b94 ebd6 b156 8283 149a 00e0 d130 eef3 80f2 198e fce7 56df d9dc 2406");
            BaseX = Hex("d51a 8f25 2d60 c956 a7b2 9525 c760 692c dc5c fdd6 e231 c0a4 53fe cd6e 36d3 2169");
            BaseY = Hex("6658 6666 6666 6666 6666 6666 6666 6666 6666 6666 6666 6666 6666 6666 6666 6666");
            SqrtM1 = Hex("a0b0 4a0e 1b27 c4ee e478 ad2f 1806 2f43 d7a7 3dfb 0099 2b4d df0b 4fc1 2480 2b83");
            OrderL = Hex("ed d3 f5 5c 1a 63 12 58 d6 9c f7 a2 de f9 de 14 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 10");
            CurveD = Hex("78a3 1359 4dca 75eb d8ab 4141 0a4d 0070 e898 7779 4079 8cc7 fe73 2b6f 6cee 5203");
        }

        // A new field element equal to `from`.
        private static long[] Copy(long[] from)
        {
            long[] r = new long[16];
            for (int i = 0; i < 16; i++) r[i] = from[i];
            return r;
        }

        // Carries each limb into the next so that every limb is back in 16 bits; the top limb wraps around times 38 (2^256 = 38 mod p).
        private static void Carry(long[] o)
        {
            for (int i = 0; i < 16; i++)
            {
                o[i] += 1L << 16;
                long c = o[i] >> 16;
                if (i < 15) o[i + 1] += c - 1; else o[0] += 38 * (c - 1);
                o[i] -= c << 16;
            }
        }

        // Swaps p and q when b is 1, in constant time as the original does.
        private static void Select(long[] p, long[] q, long b)
        {
            long c = ~(b - 1);
            for (int i = 0; i < 16; i++)
            {
                long t = c & (p[i] ^ q[i]);
                p[i] ^= t;
                q[i] ^= t;
            }
        }

        // The 32 little-endian bytes of the field element `n`, fully reduced modulo p.
        private static byte[] PackField(long[] n)
        {
            long[] t = Copy(n);
            long[] m = new long[16];
            Carry(t); Carry(t); Carry(t);
            for (int j = 0; j < 2; j++)
            {
                m[0] = t[0] - 0xffed;
                for (int i = 1; i < 15; i++)
                {
                    m[i] = t[i] - 0xffff - ((m[i - 1] >> 16) & 1);
                    m[i - 1] &= 0xffff;
                }
                m[15] = t[15] - 0x7fff - ((m[14] >> 16) & 1);
                long b = (m[15] >> 16) & 1;
                m[14] &= 0xffff;
                Select(t, m, 1 - b);
            }
            byte[] o = new byte[32];
            for (int i = 0; i < 16; i++)
            {
                o[2 * i] = (byte)(t[i] & 0xff);
                o[2 * i + 1] = (byte)(t[i] >> 8);
            }
            return o;
        }

        // The field element of 32 little-endian bytes (the top bit is ignored).
        private static long[] UnpackField(byte[] n, int offset)
        {
            long[] o = new long[16];
            for (int i = 0; i < 16; i++) o[i] = n[offset + 2 * i] + ((long)n[offset + 2 * i + 1] << 8);
            o[15] &= 0x7fff;
            return o;
        }

        // True when the two field elements are different numbers.
        private static bool FieldDiffers(long[] a, long[] b)
        {
            byte[] c = PackField(a), d = PackField(b);
            int diff = 0;
            for (int i = 0; i < 32; i++) diff |= c[i] ^ d[i];
            return diff != 0;
        }

        // The low bit of the field element, which is the sign that a compressed point stores.
        private static int Parity(long[] a)
        {
            return PackField(a)[0] & 1;
        }

        // The sum and difference of two field elements.
        private static long[] FAdd(long[] a, long[] b)
        {
            long[] o = new long[16];
            for (int i = 0; i < 16; i++) o[i] = a[i] + b[i];
            return o;
        }

        private static long[] FSub(long[] a, long[] b)
        {
            long[] o = new long[16];
            for (int i = 0; i < 16; i++) o[i] = a[i] - b[i];
            return o;
        }

        // The product of two field elements: schoolbook multiplication, the high limbs folded back with 2^256 = 38, then two carries.
        private static long[] FMul(long[] a, long[] b)
        {
            long[] t = new long[31];
            for (int i = 0; i < 16; i++) for (int j = 0; j < 16; j++) t[i + j] += a[i] * b[j];
            for (int i = 0; i < 15; i++) t[i] += 38 * t[i + 16];
            long[] o = new long[16];
            for (int i = 0; i < 16; i++) o[i] = t[i];
            Carry(o); Carry(o);
            return o;
        }

        // The inverse of `i` modulo p, as i^(p-2).
        private static long[] FInvert(long[] i)
        {
            long[] c = Copy(i);
            for (int a = 253; a >= 0; a--)
            {
                c = FMul(c, c);
                if (a != 2 && a != 4) c = FMul(c, i);
            }
            return c;
        }

        // `i` to the power (p-5)/8, the step of the square-root computation.
        private static long[] FPow2523(long[] i)
        {
            long[] c = Copy(i);
            for (int a = 250; a >= 0; a--)
            {
                c = FMul(c, c);
                if (a != 1) c = FMul(c, i);
            }
            return c;
        }

        // A point is four field elements (X, Y, Z, T) of the extended coordinates; this adds q into p.
        private static void PointAdd(long[][] p, long[][] q)
        {
            long[] a = FMul(FSub(p[1], p[0]), FSub(q[1], q[0]));
            long[] b = FMul(FAdd(p[0], p[1]), FAdd(q[0], q[1]));
            long[] c = FMul(FMul(p[3], q[3]), CurveD2);
            long[] d = FMul(p[2], q[2]);
            d = FAdd(d, d);
            long[] e = FSub(b, a), f = FSub(d, c), g = FAdd(d, c), h = FAdd(b, a);
            p[0] = FMul(e, f); p[1] = FMul(h, g); p[2] = FMul(g, f); p[3] = FMul(e, h);
        }

        // Swaps the points p and q when b is 1.
        private static void PointSwap(long[][] p, long[][] q, long b)
        {
            for (int i = 0; i < 4; i++) Select(p[i], q[i], b);
        }

        // The 32 bytes a point is stored as: its y with the parity of x in the top bit.
        private static byte[] PointPack(long[][] p)
        {
            long[] zi = FInvert(p[2]);
            long[] tx = FMul(p[0], zi), ty = FMul(p[1], zi);
            byte[] r = PackField(ty);
            r[31] ^= (byte)(Parity(tx) << 7);
            return r;
        }

        // The point s * q (the double-and-add ladder over the 256 bits of s).
        private static long[][] ScalarMult(long[][] q, byte[] s, int sOffset)
        {
            long[][] p = new long[][] { new long[16], Fe(1), Fe(1), new long[16] };
            for (int i = 255; i >= 0; i--)
            {
                long b = (s[sOffset + (i >> 3)] >> (i & 7)) & 1;
                PointSwap(p, q, b);
                PointAdd(q, p);
                PointAdd(p, p);
                PointSwap(p, q, b);
            }
            return p;
        }

        // The field element with the small value `v`.
        private static long[] Fe(long v)
        {
            long[] r = new long[16];
            r[0] = v;
            return r;
        }

        // The point s * B for the base point B.
        private static long[][] ScalarBase(byte[] s, int sOffset)
        {
            long[][] q = new long[][] { Copy(BaseX), Copy(BaseY), Fe(1), FMul(BaseX, BaseY) };
            return ScalarMult(q, s, sOffset);
        }

        // The point -A for the 32-byte compressed public key at `offset`, or null when the bytes are not a point on the curve.
        private static long[][] UnpackNeg(byte[] pk, int offset)
        {
            long[] z = Fe(1);
            long[] y = UnpackField(pk, offset);
            long[] num = FMul(y, y);
            long[] den = FMul(num, CurveD);
            num = FSub(num, z);
            den = FAdd(z, den);
            long[] den2 = FMul(den, den), den4 = FMul(den2, den2), den6 = FMul(den4, den2);
            long[] t = FMul(FMul(den6, num), den);
            t = FMul(FMul(FPow2523(t), num), den);
            t = FMul(t, den);
            long[] x = FMul(t, den);
            long[] chk = FMul(FMul(x, x), den);
            if (FieldDiffers(chk, num)) x = FMul(x, SqrtM1);
            chk = FMul(FMul(x, x), den);
            if (FieldDiffers(chk, num)) return null;
            if (Parity(x) == (pk[offset + 31] >> 7)) x = FSub(new long[16], x);
            return new long[][] { x, y, z, FMul(x, y) };
        }

        // Reduces the 64-byte number in `x` modulo L, to 32 bytes.
        private static byte[] ModL(long[] x)
        {
            long carry;
            int j;
            for (int i = 63; i >= 32; i--)
            {
                carry = 0;
                for (j = i - 32; j < i - 12; j++)
                {
                    x[j] += carry - 16 * x[i] * OrderL[j - (i - 32)];
                    carry = (x[j] + 128) >> 8;
                    x[j] -= carry << 8;
                }
                x[j] += carry;
                x[i] = 0;
            }
            carry = 0;
            for (j = 0; j < 32; j++)
            {
                x[j] += carry - (x[31] >> 4) * OrderL[j];
                carry = x[j] >> 8;
                x[j] &= 255;
            }
            for (j = 0; j < 32; j++) x[j] -= carry * OrderL[j];
            byte[] r = new byte[32];
            for (int i = 0; i < 32; i++)
            {
                x[i + 1] += x[i] >> 8;
                r[i] = (byte)(x[i] & 255);
            }
            return r;
        }

        // True when `sig` (64 bytes) is a valid Ed25519 signature of `msg` under the 32-byte public key `pk`.
        // Like TweetNaCl it does not insist that the scalar half of the signature is below L; the updater only checks signatures it made itself.
        public static bool Ed25519Verify(byte[] pk, byte[] msg, byte[] sig)
        {
            if (pk == null || sig == null || pk.Length != 32 || sig.Length != 64) return false;
            InitCurve();
            long[][] negA = UnpackNeg(pk, 0);
            if (negA == null) return false;
            byte[] data = new byte[64 + msg.Length];
            Buffer.BlockCopy(sig, 0, data, 0, 32);
            Buffer.BlockCopy(pk, 0, data, 32, 32);
            Buffer.BlockCopy(msg, 0, data, 64, msg.Length);
            byte[] hash;
            using (SHA512 sha = SHA512.Create()) hash = sha.ComputeHash(data);
            long[] wide = new long[64];
            for (int i = 0; i < 64; i++) wide[i] = hash[i];
            byte[] h = ModL(wide);
            long[][] p = ScalarMult(negA, h, 0);
            long[][] q = ScalarBase(sig, 32);
            PointAdd(p, q);
            byte[] t = PointPack(p);
            int diff = 0;
            for (int i = 0; i < 32; i++) diff |= t[i] ^ sig[i];
            return diff == 0;
        }
    }
}
