# Saved squads on the game server: saving them and sending them at login.

from typing import Callable

from core.confirm import confirming
from core.connection import Connection
from core.router import Router
from features.squads import rules


# One player's saved squads.
class Squads:
    # `player` is the connection; `use_team` makes a team the one the connection fights with.
    def __init__(self, player: Connection, use_team: Callable[[dict], None]) -> None:
        self._player = player        # the connection this belongs to
        self._use_team = use_team    # the fight code reads the team from the connection

    # Tells `router` which messages save squads, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_prefab_team_save", confirming(self._player, self._save_formation))
        router.add("c2gs_fight_team_save", confirming(self._player, self._save_mode_team))

    # Sends the named formations. An error is only logged.
    def push_formations(self) -> None:
        try:
            saved = rules.formations(self._player.account_id)
            self._player.push("g2sc_prefab_team_list", {"prefab_team_list": saved})
            self._player.log(f"[gate] pushed g2sc_prefab_team_list ({len(saved)} formations)")
        except Exception as error:
            self._player.log(f"[gate] push prefab_team_list failed: {error}")

    # Sends each mode's team. An error is only logged.
    def push_mode_teams(self) -> None:
        try:
            saved = rules.mode_teams(self._player.account_id)
            self._player.push("g2sc_fight_team_list", {"fight_team_list": saved})
            self._player.log(f"[gate] pushed g2sc_fight_team_list ({len(saved)} teams)")
        except Exception as error:
            self._player.log(f"[gate] push fight_team_list failed: {error}")

    # Saves the formation in the message.
    def _save_formation(self, body: dict) -> None:
        team = body.get("prefab_team") or {}
        if rules.save_formation(self._player.account_id, team):
            self._player.log(f"[gate] saved prefab_team id={team.get('id')} name={team.get('name')!r} "
                             f"({len(team.get('buddys') or [])} buddys) for {self._player.account_id}")

    # Saves the mode team in the message. A team with members is also the one fought with from now on.
    def _save_mode_team(self, body: dict) -> None:
        team = body.get("fight_team") or {}
        if team.get("id") is None:
            return
        if team.get("buddys"):
            self._use_team(team)
        rules.save_mode_team(self._player.account_id, team)
        self._player.log(f"[gate] saved fight_team id={team.get('id')} ({len(team.get('buddys') or [])} buddys) "
                         f"for {self._player.account_id}")
