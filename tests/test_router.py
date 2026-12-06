# Tests of core/router.py and of answering a request.

import unittest

import support  # noqa: F401 - sets the import paths
from core.router import Request, Router
from outbox import Outbox


# core/router.py.
class RouterTest(unittest.TestCase):
    # A handler runs for its own message only; others are reported back so the caller can take them.
    def test_runs_the_registered_handler_only(self):
        router, seen = Router(), []
        router.add("c2gs_known", seen.append)
        request = Request("c2gs_known", 1, 10, {})
        self.assertTrue(router.dispatch(request))
        self.assertFalse(router.dispatch(Request("c2gs_other", 2, 11, {})))
        self.assertFalse(router.dispatch(Request(None, 3, 12, {})))
        self.assertEqual(seen, [request])

    # Registering twice must fail loudly rather than silently replace a feature.
    def test_a_message_cannot_have_two_handlers(self):
        router = Router()
        router.add("c2gs_known", print)
        with self.assertRaises(ValueError):
            router.add("c2gs_known", print)


# Outbox.reply, which answers a request.
class ReplyTest(unittest.TestCase):
    # Nothing is sent for a message without a tag. The Outbox is made without setup because only reply() is tested.
    def test_answers_only_when_the_client_waits(self):
        sent = []
        session = Outbox.__new__(Outbox)
        session.send_reply = lambda *args: sent.append(args)
        session.reply(Request("c2gs_a", None, 5, {}), {"errcode": 0})
        session.reply(Request("c2gs_a", 7, 5, {}), {"errcode": 0})
        self.assertEqual(sent, [("c2gs_a", 7, {"errcode": 0}, 5)])


if __name__ == "__main__":
    unittest.main()
