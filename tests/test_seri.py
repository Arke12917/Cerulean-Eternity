# Tests of the packed script argument codec (core/seri): the bytes of each kind of value, and what the decoder gives back.

import unittest

import support  # noqa: F401 - sets the import paths
from core import seri


# The bytes of each kind of value, as the client's own packer writes them.
class PackTest(unittest.TestCase):
    # Nil is a bare zero byte, and a boolean carries its value in the cookie.
    def test_nil_and_boolean(self):
        self.assertEqual(seri.pack(None), b"\x00")
        self.assertEqual(seri.pack(True), b"\x09")
        self.assertEqual(seri.pack(False), b"\x01")

    # An integer takes the smallest tier that holds it: zero, a byte, a word, a signed dword, a signed qword, and then a double.
    def test_integer_tiers(self):
        self.assertEqual(seri.pack(0), b"\x02")
        self.assertEqual(seri.pack(1), b"\x0a\x01")
        self.assertEqual(seri.pack(255), b"\x0a\xff")
        self.assertEqual(seri.pack(256), b"\x12\x01\x00")
        self.assertEqual(seri.pack(65535), b"\x12\xff\xff")
        self.assertEqual(seri.pack(65536), b"\x22\x00\x01\x00\x00")
        self.assertEqual(seri.pack(2 ** 31 - 1), b"\x22\x7f\xff\xff\xff")
        self.assertEqual(seri.pack(2 ** 31), b"\x32\x00\x00\x00\x00\x80\x00\x00\x00")
        self.assertEqual(seri.pack(2 ** 63 - 1), b"\x32\x7f\xff\xff\xff\xff\xff\xff\xff")
        self.assertEqual(seri.pack(2 ** 63), b"\x42" + bytes.fromhex("43e0000000000000"))

    # A negative integer goes straight to the signed dword tier, the byte and word tiers being unsigned.
    def test_negative_integers(self):
        self.assertEqual(seri.pack(-1), b"\x22\xff\xff\xff\xff")
        self.assertEqual(seri.pack(-2 ** 31), b"\x22\x80\x00\x00\x00")
        self.assertEqual(seri.pack(-2 ** 31 - 1), b"\x32\xff\xff\xff\xff\x7f\xff\xff\xff")

    # A float is always a double.
    def test_float(self):
        self.assertEqual(seri.pack(1.5), b"\x42" + bytes.fromhex("3ff8000000000000"))

    # A short string holds its length in the cookie, a longer one in a word, and one of 65536 bytes or more in a dword.
    def test_strings(self):
        self.assertEqual(seri.pack(""), b"\x04")
        self.assertEqual(seri.pack("ab"), b"\x14ab")
        self.assertEqual(seri.pack(b"x" * 31), bytes([4 | (31 << 3)]) + b"x" * 31)
        self.assertEqual(seri.pack(b"x" * 32), b"\x15\x00\x20" + b"x" * 32)
        self.assertEqual(seri.pack(bytearray(b"yz")), b"\x14yz")
        self.assertEqual(seri.pack(b"x" * 65535)[:3], b"\x15\xff\xff")
        self.assertEqual(seri.pack(b"x" * 65536)[:5], b"\x25\x00\x01\x00\x00")
        self.assertEqual(seri.pack("é"), b"\x14\xc3\xa9")

    # A list holds its length in the cookie, then its items, then a nil; one of more than 31 items is refused.
    def test_list(self):
        self.assertEqual(seri.pack([]), b"\x06\x00")
        self.assertEqual(seri.pack([1, "a"]), b"\x16\x0a\x01\x0ca\x00")
        self.assertEqual(seri.pack((True,)), b"\x0e\x09\x00")
        self.assertEqual(seri.pack(list(range(31)))[0], 6 | (31 << 3))
        with self.assertRaises(NotImplementedError) as refused:
            seri.pack(list(range(32)))
        self.assertIn("array of 32 elements exceeds the verified 5-bit array-length cookie range (0-31)", str(refused.exception))

    # A dictionary is its key and value pairs, then a nil.
    def test_dict(self):
        self.assertEqual(seri.pack({"k": 1}), b"\x06\x0ck\x0a\x01\x00")
        self.assertEqual(seri.pack({}), b"\x06\x00")

    # Several values are written one after the other, and nothing at all gives nothing.
    def test_several_values(self):
        self.assertEqual(seri.pack(1, None, "a"), b"\x0a\x01\x00\x0ca")
        self.assertEqual(seri.pack(), b"")

    # A value of a type the format has no tag for is refused.
    def test_unsupported_type(self):
        with self.assertRaises(TypeError) as refused:
            seri.pack(object())
        self.assertIn("seri.pack: unsupported Python type", str(refused.exception))
        with self.assertRaises(TypeError):
            seri.pack({1, 2})


# What the decoder gives back.
class UnpackTest(unittest.TestCase):
    # Every kind of value that the encoder writes comes back as it was.
    def test_round_trip(self):
        values = (None, True, False, 0, 1, 255, 256, 65535, 65536, 2 ** 31 - 1, 2 ** 31, -1, -2 ** 31 - 1, 2 ** 63 - 1, 1.5, "", "ab", "é",
                  "x" * 40, "y" * 70000)
        for value in values:
            with self.subTest(value=value if not isinstance(value, str) else len(value)):
                self.assertEqual(seri.unpack(seri.pack(value)), (value,))

    # A list comes back as a table with its items under the keys 1 and up, and a dictionary as it was.
    def test_tables(self):
        self.assertEqual(seri.unpack(seri.pack([5, "a"])), ({1: 5, 2: "a"},))
        self.assertEqual(seri.unpack(seri.pack({"k": [True], "n": None})), ({"k": {1: True}, "n": None},))
        self.assertEqual(seri.unpack(seri.pack({})), ({},))

    # Several values come back as a tuple in order, and an empty blob as an empty tuple.
    def test_several_values(self):
        self.assertEqual(seri.unpack(seri.pack(1, "a", None)), (1, "a", None))
        self.assertEqual(seri.unpack(b""), ())

    # A text blob is read as the bytes of the same characters, falling back to UTF-8 for characters beyond one byte.
    def test_text_blob(self):
        self.assertEqual(seri.unpack("\x0a\xff"), (255,))
        self.assertEqual(seri.unpack("\x14ab"), ("ab",))
        self.assertEqual(seri.unpack("\x1c\u4e2d"), ("\u4e2d",))

    # A string that is not valid UTF-8 comes back as its bytes.
    def test_bytes_that_are_no_text(self):
        self.assertEqual(seri.unpack(b"\x14\xff\xfe"), (b"\xff\xfe",))
        self.assertEqual(seri.unpack(b"\x15\x00\x02\xff\xfe"), (b"\xff\xfe",))

    # A blob cut short is refused, naming where it ended.
    def test_truncated(self):
        with self.assertRaises(ValueError) as refused:
            seri.unpack(b"\x12\x01")
        self.assertIn("seri.unpack: truncated data, wanted 2 bytes at offset 1, only 1 available", str(refused.exception))
        with self.assertRaises(ValueError):
            seri.unpack(b"\x24ab")

    # A number cookie, a long string cookie or a type the decoder lacks is refused.
    def test_unrecognized(self):
        with self.assertRaises(NotImplementedError) as refused:
            seri.unpack(bytes([2 | (3 << 3)]))
        self.assertIn("seri.unpack: unrecognized TYPE_NUMBER cookie 3", str(refused.exception))
        with self.assertRaises(NotImplementedError) as refused:
            seri.unpack(bytes([5 | (1 << 3)]))
        self.assertIn("seri.unpack: TYPE_LONG_STRING unexpected cookie 1", str(refused.exception))
        with self.assertRaises(NotImplementedError) as refused:
            seri.unpack(bytes([3]))
        self.assertIn("seri.unpack: unrecognized type tag 3 (tag byte 3)", str(refused.exception))
        with self.assertRaises(NotImplementedError):
            seri.unpack(bytes([7 | (2 << 3)]))

    # A number of each tier reads back, including a qword and a real written by hand.
    def test_number_tiers_by_hand(self):
        self.assertEqual(seri.unpack(b"\x32\xff\xff\xff\xff\xff\xff\xff\xfe"), (-2,))
        self.assertEqual(seri.unpack(b"\x42" + bytes.fromhex("4000000000000000")), (2.0,))
        self.assertEqual(seri.unpack(b"\x02"), (0,))


if __name__ == "__main__":
    unittest.main()
