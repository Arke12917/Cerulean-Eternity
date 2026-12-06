# Tests of the online player count (gate/account_registry.py), with stand-in sessions.

import types
import unittest

import support  # noqa: F401  (puts the server folders on the import path)
from gate import account_registry


# A stand-in gate session; `detached` and `dead` are what the recovery code sets when the connection is lost or ended.
def session(detached: bool = False, dead: bool = False):
    return types.SimpleNamespace(_rec_detached=detached, _rec_dead=dead)


# The count of players online.
class OnlineCountTest(unittest.TestCase):
    # Players whose session waits for a reconnect, or ended, are not online: the chat window showed two players for one.
    def test_held_sessions_are_not_online(self):
        registry = account_registry.AccountRegistry()
        registry.register_gate("a", session())
        registry.register_gate("b", session(detached=True))
        registry.register_gate("c", session(dead=True))
        registry.register_fight("d", object())    # a fight session alone is no gate login
        self.assertEqual(registry.count_gate_online(), 1)
        registry.register_gate("b", session())    # the held session was taken over by a reconnect
        self.assertEqual(registry.count_gate_online(), 2)


if __name__ == "__main__":
    unittest.main()
