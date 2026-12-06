# Tests of what one address may hold open (core/address_limits.py).

import unittest

import support  # noqa: F401  (puts the code folders on the path)

from core import address_limits

PUBLIC = "52.56.233.31"    # a public address: the limits apply to it
OTHER = "8.8.4.4"    # another public address


# How addresses are counted and which are never limited.
class AddressKeyTest(unittest.TestCase):
    # An IPv4 address is its own key; an IPv6 address counts as its /64 network; an IPv4-in-IPv6 address counts as the IPv4 address.
    def test_keys(self):
        self.assertEqual(address_limits.address_key(PUBLIC), PUBLIC)
        self.assertEqual(address_limits.address_key("2a00:1450:1:2:aaaa:bbbb:cccc:dddd"), address_limits.address_key("2a00:1450:1:2::1"))
        self.assertNotEqual(address_limits.address_key("2a00:1450:1:2::1"), address_limits.address_key("2a00:1450:1:3::1"))
        self.assertEqual(address_limits.address_key("::ffff:52.56.233.31"), PUBLIC)

    # This computer, private networks and the listed addresses are never limited; a public address is.
    def test_exempt(self):
        for host in ("127.0.0.1", "::1", "192.168.0.152", "10.1.2.3", "172.26.4.184"):
            self.assertTrue(address_limits.is_exempt(host), host)
        self.assertFalse(address_limits.is_exempt(PUBLIC))
        self.assertTrue(address_limits.is_exempt(PUBLIC, {PUBLIC}))


# The cap on simultaneous connections.
class ConnectionCapTest(unittest.TestCase):
    # An address holds up to the limit; one more is refused; a connection that ends makes room; other addresses are not affected.
    def test_limit(self):
        cap = address_limits.ConnectionCap(4)
        for _ in range(4):
            self.assertTrue(cap.enter(PUBLIC))
        self.assertFalse(cap.enter(PUBLIC))
        self.assertTrue(cap.enter(OTHER))
        cap.leave(PUBLIC)
        self.assertTrue(cap.enter(PUBLIC))
        self.assertFalse(cap.enter(PUBLIC))

    # Leaving more often than entering does not make room beyond the limit.
    def test_leave_is_not_negative(self):
        cap = address_limits.ConnectionCap(1)
        cap.leave(PUBLIC)
        cap.leave(PUBLIC)
        self.assertTrue(cap.enter(PUBLIC))
        self.assertFalse(cap.enter(PUBLIC))

    # Exempt addresses are never refused and are not counted.
    def test_exempt_addresses(self):
        cap = address_limits.ConnectionCap(1, {OTHER})
        for host in ("127.0.0.1", "192.168.0.5", OTHER):
            for _ in range(5):
                self.assertTrue(cap.enter(host), host)

    # Two addresses of one IPv6 network share the limit.
    def test_ipv6_network(self):
        cap = address_limits.ConnectionCap(1)
        self.assertTrue(cap.enter("2a00:1450:1:2::1"))
        self.assertFalse(cap.enter("2a00:1450:1:2::2"))

    # A refusal is logged the first time and then once per interval, per address.
    def test_refusal_log_is_rare(self):
        cap = address_limits.ConnectionCap(1)
        self.assertTrue(cap.should_log_refusal(PUBLIC))
        self.assertFalse(cap.should_log_refusal(PUBLIC))
        self.assertTrue(cap.should_log_refusal(OTHER))


if __name__ == "__main__":
    unittest.main()
