using System;
using System.IO;
using System.IO.Compression;
using System.Security.Cryptography;

// The C# twin of installer/chunkdelta.py `apply`.
// Plain base-library code only (no generics, lambdas or LINQ), because the updater DLL can only carry that subset.
namespace Game
{
    public static partial class CeUpdate
    {
        // First bytes of every delta, to tell a delta from other data (the same text as chunkdelta.MAGIC).
        private const string DeltaMagic = "CD1";

        // Bytes of a SHA-1 digest (chunkdelta.DIGEST_SIZE).
        private const int DigestSize = 20;

        // A varint stores 7 bits per byte; this is the top bit that says another byte follows.
        private const int VarintMore = 0x80;

        // The low seven bits of a varint byte, which carry the number.
        private const int VarintMask = 0x7F;

        // The bytes of a zlib stream inflated. The two-byte zlib header is skipped and the trailing checksum is left unread, because DeflateStream wants the raw deflate data.
        public static byte[] Inflate(byte[] zlib, int offset, int count)
        {
            using (MemoryStream src = new MemoryStream(zlib, offset + 2, count - 2))
            using (DeflateStream z = new DeflateStream(src, CompressionMode.Decompress))
            using (MemoryStream dst = new MemoryStream())
            {
                byte[] buf = new byte[65536];
                int n;
                while ((n = z.Read(buf, 0, buf.Length)) > 0) dst.Write(buf, 0, n);
                return dst.ToArray();
            }
        }

        // SHA-1 of `data`.
        private static byte[] Sha1(byte[] data)
        {
            using (SHA1 h = SHA1.Create()) return h.ComputeHash(data);
        }

        // True when `a` and `b[offset..offset+20]` are the same digest.
        private static bool SameDigest(byte[] a, byte[] b, int offset)
        {
            for (int i = 0; i < DigestSize; i++) if (a[i] != b[offset + i]) return false;
            return true;
        }

        // The varint at `pos` of `buf`; `pos` is moved behind it.
        private static long Varint(byte[] buf, ref int pos)
        {
            long n = 0;
            int shift = 0;
            while (true)
            {
                int b = buf[pos++];
                n |= (long)(b & VarintMask) << shift;
                if (b < VarintMore) return n;
                shift += 7;
            }
        }

        // The target bytes that `delta` (a zlib stream) builds from `baseBytes`; throws for a wrong base, a damaged delta or a wrong result.
        public static byte[] DeltaApply(byte[] baseBytes, byte[] delta)
        {
            byte[] raw = Inflate(delta, 0, delta.Length);
            for (int i = 0; i < DeltaMagic.Length; i++) if (raw[i] != DeltaMagic[i]) throw new IOException("not a chunk delta");
            if (!SameDigest(Sha1(baseBytes), raw, DeltaMagic.Length)) throw new IOException("the original chunk is not the one this delta was made for");
            int opsStart = DeltaMagic.Length + 2 * DigestSize;
            using (MemoryStream outS = new MemoryStream())
            {
                int pos = opsStart;
                while (pos < raw.Length)
                {
                    long tag = Varint(raw, ref pos);
                    int len = (int)(tag >> 1);
                    if ((tag & 1) != 0)
                    {
                        int off = (int)Varint(raw, ref pos);
                        outS.Write(baseBytes, off, len);
                    }
                    else
                    {
                        outS.Write(raw, pos, len);
                        pos += len;
                    }
                }
                byte[] result = outS.ToArray();
                if (!SameDigest(Sha1(result), raw, DeltaMagic.Length + DigestSize)) throw new IOException("the rebuilt chunk is wrong");
                return result;
            }
        }
    }
}
