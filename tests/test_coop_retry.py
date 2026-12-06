# Tests of retrying a co-op stage (features/coop/war.py on_challenge), which reads the game server's current stage.

import unittest
from unittest import mock

import support

# The server modules the lobby imports, none of which this path uses.
STUBS = {name: mock.Mock() for name in ("account_registry", "account_store", "state_store", "gamedata",
                                        "core.directory")}
support.forget("core.directory", "features.coop.war")
coop = support.import_with("features.coop.war", STUBS)    # the war state under test
support.forget("core.directory", "features.coop.war")


# A stand-in game server connection playing a stage.
def session(account, stage):
    connection = mock.Mock(account_id=account)
    connection.run_state.point_id = stage
    return connection


# Starting a stage again during a co-op war.
class RetryTest(unittest.TestCase):
    # No co-op war yet.
    def setUp(self):
        self.addCleanup(coop.WARS.clear)
        coop.WARS.clear()

    # Outside a war nothing is refused.
    def test_no_war(self):
        self.assertEqual(coop.on_challenge(session("a", 5)), 0)

    # The host's retry remembers the stage and tells the partners still in the war to retry.
    def test_host(self):
        coop.WARS.update({"host": {"host": True, "war": 1, "partners": ["guest", "gone"]}, "guest": {"war": 1}})
        fight = object()    # the partner's fight connection
        with mock.patch.object(coop, "stage_session", lambda account, war: fight if account == "guest" else None), \
                mock.patch.object(coop, "rpc") as told:
            self.assertEqual(coop.on_challenge(session("host", 77)), 0)
        self.assertEqual((coop.WARS["host"]["point"], coop.WARS["host"]["gen"]), (77, 1))
        self.assertTrue(coop.WARS["guest"]["go"])
        told.assert_called_once_with(fight, "coop_retry")

    # A partner told to retry enters the host's new stage; a partner on their own is refused.
    def test_partner(self):
        coop.WARS["guest"] = {"go": True}
        self.assertEqual(coop.on_challenge(session("guest", 88)), 0)
        self.assertEqual((coop.WARS["guest"]["go"], coop.WARS["guest"]["point"]), (False, 88))
        self.assertEqual(coop.on_challenge(session("guest", 88)), coop.ERR_NOT_CAPTAIN)


if __name__ == "__main__":
    unittest.main()
