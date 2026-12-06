# Tome of Fate save slots on the game server: the save screen, and quick clears from a saved build.

from typing import Optional

from core.connection import Connection
from core.router import Request, Router
from features.tome_of_fate import data, saves


# One player's save slots.
class TomeSaves:
    # `player` is the connection.
    def __init__(self, player: Connection) -> None:
        self._player = player    # the connection this belongs to

    # Tells `router` which messages change save slots, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_activity_curse_set_save_data", self._on_change)
        router.add("c2gs_activity_curse_change_name", self._on_change)
        router.add("c2gs_activity_curse_remove_save_data", self._on_change)
        router.add("c2gs_activity_curse_set_save_id", self._on_quick_slot)

    # Sends every save group. Errors reach the caller.
    def push_all(self) -> None:
        account_id = self._player.account_id
        if account_id and data.SAVE_GROUPS:
            self._player.push("gs2c_activity_curse_save_data", {"curse_save_datas": saves.entries(account_id)})

    # Sends one save group. Errors reach the caller.
    def push_group(self, group_id: int) -> None:
        self._player.push("gs2c_activity_curse_save_data_update",
                          {"curse_save_data": saves.entry(self._player.account_id, group_id)})

    # Keeps a finished run's build so the player can save it into a slot.
    def keep_run_build(self, stage: int, build: dict, equations: dict, sect: int) -> None:
        kept = saves.keep_run_build(self._player.account_id, stage, build, equations, sect)
        if kept is None:
            return
        group_id, saved = kept
        self.push_group(group_id)
        self._player.log(f"[gate] CURSE_RING run-end build kept as the temporary save of group {group_id}: "
                         f"{len(saved['ornament_list'])} ornaments, {len(saved['ability_list'])} phrases, "
                         f"{len(saved['equation_list'])} fragments, school {saved['sect']}")

    # Starts a quick clear. Returns (answer, the quick clear's state or None); the caller keeps the state.
    def start_quick(self, stage: int, info: dict, body: dict) -> tuple[int, Optional[dict]]:
        answer, text, quick = saves.start_quick(self._player.account_id, stage, info, body)
        if text:
            self._player.log(f"[gate] {text}")
        return answer, quick

    # Rewrites a word fragment in the quick clear's slot and resends that group. Returns False if it cannot.
    def reforge(self, quick: Optional[dict], old_id: int, new_id: int, grade: int) -> bool:
        if not saves.reforge(self._player.account_id, quick, old_id, new_id, grade):
            return False
        self.push_group(quick["save_id"])
        self._player.log(f"[gate] CURSE_RING reforge rewrote phrase {old_id} -> {new_id} (grade {grade}) in slot "
                         f"{quick['slot']} of save group {quick['save_id']}")
        return True

    # Picks the slot quick clears start from.
    def _on_quick_slot(self, request: Request) -> None:
        answer = data.BAD_REQUEST
        if self._player.account_id:
            answer, text = saves.pick_quick_slot(self._player.account_id, request.body or {})
            self._player.log(f"[gate] {text}")
        self._player.reply(request, {"errcode": answer})

    # Saves, renames or removes a slot, resends its group, then answers.
    def _on_change(self, request: Request) -> None:
        answer = data.BAD_REQUEST
        if self._player.account_id:
            answer, text, group_id = saves.change_slot(self._player.account_id, request.name, request.body or {})
            self._player.log(f"[gate] {text}")
            if group_id is not None:
                self.push_group(group_id)
        self._player.reply(request, {"errcode": answer})
