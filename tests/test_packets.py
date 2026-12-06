# Tests of reading the game's packets (core/packets): decrypting the contents and decoding a request.

import struct
import types
import unittest
from unittest import mock

import support

# The made-up outbox: the cipher byte of an encrypted packet is 2.
OUTBOX = support.stub("outbox", CRYPTO_RC4=2)
# The made-up protocol unpacker, which hands the packed message back as it is.
SPROTO = support.stub("sproto", unpack=lambda packed: packed)
# What the real modules are replaced with.
STUBS = {"outbox": OUTBOX, "sproto": SPROTO}
# The module under test, which is forgotten around the import.
support.forget("core.packets", *STUBS)
packets = support.import_with("core.packets", STUBS)    # the module under test
support.forget("core.packets")


# Makes decrypted packet contents: eight bytes for the player, the proto id and the message.
def contents(proto_id, message=b"mx"):
    return b"h" * 8 + struct.pack(">Q", proto_id) + message


# The tests of decrypting.
class DecryptTest(unittest.TestCase):
    # An encrypted packet is decrypted with the cipher once there is one, else left as it is.
    def test_decrypt(self):
        cipher = mock.Mock()
        cipher.crypt.return_value = b"plain"
        self.assertEqual(packets.decrypt_inner(b"abc", 2, None), b"abc")
        self.assertEqual(packets.decrypt_inner(b"abc", 2, cipher), b"plain")
        self.assertEqual(packets.decrypt_inner(b"abc", 0, cipher), b"abc")


# The tests of decoding a request.
class DecodeTest(unittest.TestCase):
    # A protocol with message 7, which has a request type, and message 5, which has none, and a header in one byte.
    def setUp(self):
        self.lines = []    # the log lines
        self.sp = types.SimpleNamespace(protos={7: ("c2gs_test", "Req"), 5: ("c2gs_none", None)},
                                        decode=lambda req_type, content: {"type": req_type, "content": content})    # the protocol
        self.host = types.SimpleNamespace(_decode_header=lambda bin_: ({"session": 3, "type": 7}, 1))    # the reader of the header

    # Decodes `data` with the made-up protocol, tagging log lines "[t]".
    def decode(self, data):
        return packets.decode_request(self.sp, self.host, data, self.lines.append, "[t]")

    # A request decodes to its proto id and name, its session and its body.
    def test_request(self):
        self.assertEqual(self.decode(contents(7)), (7, "c2gs_test", 3, {"type": "Req", "content": b"x"}))
        self.assertEqual(self.lines, [])

    # A packet shorter than its header is refused and logged with the tag and its size.
    def test_short_packet(self):
        self.assertIsNone(self.decode(b"short"))
        self.assertEqual(self.lines, ["[t] short packet (5B)"])

    # A header that does not decode is logged and the request refused.
    def test_header_error(self):
        self.host = types.SimpleNamespace(_decode_header=mock.Mock(side_effect=ValueError("bad")))
        self.assertIsNone(self.decode(contents(7)))
        self.assertEqual(self.lines, ["[t] decode error: bad"])

    # A body that does not decode is logged, and the request still comes back, without a body.
    def test_body_error(self):
        self.sp.decode = mock.Mock(side_effect=ValueError("worse"))
        self.assertEqual(self.decode(contents(7)), (7, "c2gs_test", 3, None))
        self.assertEqual(self.lines, ["[t] body decode error for c2gs_test: worse"])

    # An unknown proto id is looked up by the header's type, and has no name when that is unknown too.
    def test_unknown_proto(self):
        self.assertEqual(self.decode(contents(55))[1], "c2gs_test")
        self.host = types.SimpleNamespace(_decode_header=lambda bin_: ({"session": 3, "type": None}, 1))
        self.assertEqual(self.decode(contents(55)), (55, None, 3, None))

    # A message with no request type, or with no contents after its header, has no body.
    def test_no_body(self):
        self.assertEqual(self.decode(contents(5))[3], None)
        self.assertEqual(self.decode(contents(7, b"m"))[3], None)


if __name__ == "__main__":
    unittest.main()
