# Ancient Marks on the game server: the mark list, the board and workshop requests, and giving new marks.

from typing import Callable, NamedTuple

import state_store
from core.connection import Connection
from core.router import Request, Router
from features.ancient_marks import board, rules


# What Ancient Marks need from the rest of the server.
class MarkServices(NamedTuple):
    push_character: Callable    # sends a character again, whose marks changed
    push_resources: Callable    # sends the currencies
    push_resource: Callable     # sends one currency's new amount
    grant_items: Callable       # gives items and shows them


# One player's Ancient Marks.
class AncientMarks:
    # `player` is the connection; `services` reaches characters, currencies and items.
    def __init__(self, player: Connection, services: MarkServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # the rest of the server

    # Tells `router` which messages are about marks, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_puzzle_save_scheme", self._answering(self._save_scheme))
        router.add("c2gs_puzzle_peel_off", self._answering(self._peel_off))
        router.add("c2gs_puzzle_place_in", self._answering(self._place_one))
        router.add("c2gs_puzzle_batch_place_in", self._answering(self._place_many))
        router.add("c2gs_puzzle_decompose", self._answering(self._decompose))
        router.add("c2gs_puzzle_up_quality", self._answering(self._upgrade))
        router.add("c2gs_puzzle_refresh_attr", self._answering(self._refine))

    # A handler answering with what `action` returns; logged-out requests are refused.
    def _answering(self, action: Callable) -> Callable:
        # Runs the action and answers.
        def handle(request: Request) -> None:
            answer = action(request.body) if self._player.account_id else board.FAILED
            self._player.reply(request, {"errcode": answer})

        return handle

    # Giving and sending marks

    # Creates marks for these item ids with random attributes and sends them. Returns the marks created.
    def grant(self, item_ids: list) -> list:
        pieces, skipped = rules.new_pieces(item_ids)
        for item in skipped:
            self._player.log(f"[gate] puzzle grant: item {item} is not in puzzle_cfg.json, skipped")
        had = set(state_store.get_puzzle_archive_ids(self._player.account_id))
        created = state_store.add_puzzles(self._player.account_id, pieces)
        if created:
            self._player.push("gs2c_puzzle_batch_update", {"puzzles": created})
            for mark_id in sorted({piece["id"] for piece in created} - had):
                self._player.push("gs2c_puzzle_arch_update", {"puzzle_arch_data": {"id": mark_id, "red_state": True}})
            self._player.log("[gate] granted Ancient Marks "
                             f"{[(c['id'], c['quality'], c['attr_list']) for c in created]}")
        return created

    # Sends every mark and saved layout, first creating any marks waiting to be given. Errors reach the caller.
    def push_list(self) -> None:
        account_id = self._player.account_id
        if not account_id:
            return
        waiting = state_store.take_pending_puzzles(account_id)
        if waiting:
            state_store.add_puzzles(account_id, rules.new_pieces(waiting)[0])
        bag = state_store.get_puzzles(account_id)
        self._player.push("gs2c_puzzle_list", {
            "puzzles": sorted(bag.values(), key=lambda piece: piece["uuid"]),
            "puzzle_schemes": list(state_store.get_puzzle_schemes(account_id).values())})

    # Saving changes

    # Saves new mark fields, sends them and the changed characters. Returns "success".
    def _apply(self, changes: rules.Changes) -> int:
        changed = state_store.update_puzzles(self._player.account_id, changes.fields)
        if changed:
            self._player.push("gs2c_puzzle_batch_update", {"puzzles": changed})
        for character in changes.characters:
            self._services.push_character(character)
        self._player.log(f"[gate] puzzle layout changed: {[(c['uuid'], c['buddy_id'], c['position']) for c in changed]}")
        return board.OK

    # Deletes marks, sends that and the changed characters.
    def _delete(self, uuids: list, characters: set) -> None:
        removed = state_store.delete_puzzles(self._player.account_id, uuids)
        if removed:
            self._player.push("gs2c_puzzle_delete", {"uuid": [piece["uuid"] for piece in removed]})
        for character in characters:
            self._services.push_character(character)

    # Takes a currency cost and sends the new amounts.
    def _pay(self, cost: tuple) -> None:
        state_store.add_res_amount(self._player.account_id, cost[0], -cost[1])
        self._services.push_resources()
        self._services.push_resource(cost[0])

    # The account's marks.
    def _bag(self) -> dict:
        return state_store.get_puzzles(self._player.account_id)

    # Requests. Each returns the answer's number.

    # Saves a layout the player can apply again later.
    def _save_scheme(self, body: dict) -> int:
        state_store.set_puzzle_scheme(self._player.account_id, body.get("puzzle_scheme") or {})
        return board.OK

    # Takes marks off their boards.
    def _peel_off(self, body: dict) -> int:
        return self._apply(rules.peel_off(self._bag(), body.get("uuids") or []))

    # Places one mark.
    def _place_one(self, body: dict) -> int:
        return self._place([body.get("place_in") or {}], 0)

    # Places several marks, optionally clearing one character's board first.
    def _place_many(self, body: dict) -> int:
        return self._place(body.get("place_in_list") or [], body.get("uninstall_buddy_id") or 0)

    # Places marks if they all fit.
    def _place(self, placements: list, uninstall: int) -> int:
        changes = rules.place(self._player.account_id, self._bag(), placements, uninstall)
        return board.FAILED if changes is None else self._apply(changes)

    # Breaks marks down into items or lower quality marks.
    def _decompose(self, body: dict) -> int:
        result = rules.decompose(self._bag(), body.get("uuids") or [])
        if result is None:
            return board.FAILED
        self._delete(result.uuids, result.characters)
        if result.splits:
            created = state_store.add_puzzles(self._player.account_id, result.splits)
            self._player.push("gs2c_puzzle_batch_update", {"puzzles": created})
            self._player.log(f"[gate] disassembled into {[(c['id'], c['attr_list']) for c in created]}")
        if result.awards:
            self._services.grant_items(list(result.awards.items()))
        return board.OK

    # Raises a mark's quality, using up a spare copy.
    def _upgrade(self, body: dict) -> int:
        paid = rules.upgrade(self._player.account_id, self._bag(), body.get("uuid"), body.get("consume_uuid_list") or [])
        if paid is None:
            return board.FAILED
        if paid.cost:
            self._pay(paid.cost)
        self._delete([paid.used_up], set())    # its character is sent with the changes below
        state_store.bump_puzzle_upgrades(self._player.account_id)
        return self._apply(paid.changes)

    # Changes some of a mark's attributes.
    def _refine(self, body: dict) -> int:
        paid = rules.refine(self._player.account_id, self._bag(), body.get("uuid"), body.get("refresh_attr_list") or [])
        if paid is None:
            return board.FAILED
        self._pay(paid.cost)
        return self._apply(paid.changes)
