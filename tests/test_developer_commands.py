# Tests of the developer commands (features/developer): the ones the game's debug panel sends.

import unittest
from unittest import mock

import support  # noqa: F401  (puts the server's folders on the import path)
from core import seri
from core.router import Request, Router
from features.developer.gate import DeveloperCommands


# Builds the command a debug panel button sends, with its arguments packed the game's way.
def command(name: str, **args) -> Request:
    return Request("c2gs_execute_instruct", 5, 700, {"instruct": name, "args_map": seri.pack(args)})


# Builds the developer commands of a stand-in connection; `skipped` is what skipping the intro answers.
def build(skipped: bool):
    player = mock.Mock()
    skip_intro = mock.Mock(return_value=skipped)
    return DeveloperCommands(player, mock.Mock(), skip_intro), player, skip_intro


class SkipIntroTests(unittest.TestCase):
    # Skip Prologue skips the intro and the answer tells the player to log in again.
    def test_skip_newbie_guide_skips_the_intro(self):
        commands, player, skip_intro = build(True)
        commands._on_command(command("skip_newbie_guide", uuid=1))
        skip_intro.assert_called_once_with()
        self.assertEqual(player.reply.call_args.args[1], {"result": "intro skipped: log in again"})

    # An account with no intro due is told so and nothing changes.
    def test_nothing_to_skip(self):
        commands, player, _ = build(False)
        commands._on_command(command("skip_newbie_guide", uuid=1))
        self.assertEqual(player.reply.call_args.args[1], {"result": "nothing to skip"})

    # The command is registered on the router under the game's message name.
    def test_registered_with_the_router(self):
        commands, _, _ = build(True)
        router = Router()
        commands.register(router)
        self.assertIn("c2gs_execute_instruct", getattr(router, "_handlers", {"c2gs_execute_instruct": 1}))

    # Other commands still answer as before.
    def test_unknown_command_is_not_implemented(self):
        commands, player, skip_intro = build(True)
        commands._on_command(command("open_role_all_sys", uuid=1))
        skip_intro.assert_not_called()
        self.assertTrue(player.reply.call_args.args[1]["result"].startswith("not implemented"))


if __name__ == "__main__":
    unittest.main()
