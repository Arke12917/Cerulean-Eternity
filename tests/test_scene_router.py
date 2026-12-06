# Tests of the scene call router (core/scene_router).

import unittest

from core.router import Request
from core.scene_router import STOP, SceneCall, SceneRouter


# One scene call of `method`.
def call(method):
    return SceneCall(method, Request("c2gs_call_scene", 1, 2, {"method": method}))


# The router.
class SceneRouterTest(unittest.TestCase):
    # Handlers for a method run in the order added; ones for other methods do not run; wildcards run for all.
    def test_order(self):
        seen = []
        router = SceneRouter()
        router.add("a", lambda c: seen.append("first"))
        router.add(None, lambda c: seen.append("any"))
        router.add(("a", "b"), lambda c: seen.append("second"))
        router.add("b", lambda c: seen.append("only b"))
        self.assertFalse(router.run(call("a")))
        self.assertEqual(seen, ["first", "any", "second"])
        seen.clear()
        router.run(call("b"))
        self.assertEqual(seen, ["any", "second", "only b"])
        seen.clear()
        router.run(call(None))
        self.assertEqual(seen, ["any"])

    # A handler returning STOP ends the call; any other value does not.
    def test_stop(self):
        seen = []
        router = SceneRouter()
        router.add("a", lambda c: seen.append(1) or 0)
        router.add("a", lambda c: STOP)
        router.add("a", lambda c: seen.append(3))
        self.assertTrue(router.run(call("a")))
        self.assertEqual(seen, [1])

    # A call carries its body.
    def test_call(self):
        self.assertEqual(call("x").body, {"method": "x"})

    # A handler that clears the method keeps the later handlers of that method from running.
    def test_cancel(self):
        seen = []
        router = SceneRouter()

        # Clears the call's method, as a handler that dealt with the whole call does.
        def clear(scene_call):
            scene_call.method = None

        router.add("a", clear)
        router.add("a", lambda c: seen.append("later"))
        router.add(None, lambda c: seen.append("any"))
        router.run(call("a"))
        self.assertEqual(seen, ["any"])


if __name__ == "__main__":
    unittest.main()
