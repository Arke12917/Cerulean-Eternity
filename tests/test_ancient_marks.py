# Tests of Ancient Marks (features/ancient_marks), with made-up tables.

import os
import random
import unittest
from unittest import mock

import support
from core.router import Request, Router

# The made-up data files, by name: a 2x2 board for character 1, a single cell mark (shape 101) and a two cell one (102).
TABLES = {
    "puzzle_grid.json": {
        "graphs": {"3": {"0": [[0, 0], [1, 0], [0, 1], [1, 1]]}, "101": {"0": [[0, 0]]},
                   "102": {"0": [[0, 0], [1, 0]], "1": [[0, 0], [0, 1]]}, "104": {"0": [[0, 0], [0, 0]]}},
        "area_open": {"1": {"graph": 3, "condition": 9}, "2": {"graph": 3, "condition": 99}},
        "unlock_conditions": {"9": {"break_lv": 2, "lv": 20}}},
    "puzzle_cfg.json": {
        "marks": {
            "500": {"Quality": 3, "AttrCount": 1, "AttrGroupId": 4, "GraphID": 101, "DecomposeAwardId": 1,
                    "CanRefine": 1, "RefineItemId": 37, "RefineItemCount": 2},
            "501": {"Quality": 3, "AttrCount": 0, "AttrGroupId": 4, "GraphID": 102, "DecomposeAwardId": 9},
            "502": {"Quality": 3, "AttrCount": 1, "AttrGroupId": 4, "GraphID": 104, "DecomposeAwardId": 1}},
        "attrs": {"41": {"AttrId": 1, "GroupId": 4, "Weight": 1}, "42": {"AttrId": 2, "GroupId": 4, "Weight": 1},
                  "43": {"AttrId": 1, "GroupId": 4, "Weight": 1}, "51": {"AttrId": 3, "GroupId": 5, "Weight": 1}},
        "up_quality": {"3": {"101": [2, 100]}}, "decompose": {"1": [28, 5]}},
}


# One made-up data file.
def read(path):
    return TABLES[os.path.basename(path)]


# One mark as saved.
def mark(uuid, item=500, quality=3, attributes=(41,), character=0, position=()):
    return {"uuid": uuid, "id": item, "quality": quality, "rotate_count": 0, "position": list(position),
            "attr_list": list(attributes), "buddy_id": character}


# Stands in for state_store: the mark bag, saved layouts, waiting marks and currencies.
class Store(support.ProfileStore):
    # A new account whose character 1 has an open board.
    def reset(self, *marks):
        self.bag = {str(piece["uuid"]): piece for piece in marks}
        self.res, self.waiting, self.schemes, self.upgrades = {2: 100, 37: 4}, [], {}, 0
        self.ever = {piece["id"] for piece in marks}    # the Archive's list of marks ever had
        self.progress = {1: {"break_lv": 2, "lv": 20}}

    # The marks.
    def get_puzzles(self, account):
        return {key: dict(piece) for key, piece in self.bag.items()}

    # Creates marks.
    def add_puzzles(self, account, pieces):
        created = []
        for item, quality, attributes in pieces:
            uuid = 100 + len(self.bag)
            self.ever.add(item)
            self.bag[str(uuid)] = mark(uuid, item, quality, attributes)
            created.append(dict(self.bag[str(uuid)]))
        return created

    # Replaces fields.
    def update_puzzles(self, account, fields):
        for uuid, values in fields.items():
            self.bag[str(uuid)].update(values)
        return [dict(self.bag[str(uuid)]) for uuid in fields]

    # Deletes marks.
    def delete_puzzles(self, account, uuids):
        return [self.bag.pop(str(uuid)) for uuid in uuids if str(uuid) in self.bag]

    # The marks the account has ever had.
    def get_puzzle_archive_ids(self, account):
        return sorted(self.ever)

    # A character's levels.
    def get_buddy_progress(self, account, character):
        return self.progress.get(character)

    # Currency amounts.
    def get_res_amounts(self, account):
        return dict(self.res)

    # Changes a currency.
    def add_res_amount(self, account, item, count):
        self.res[item] = self.res.get(item, 0) + count

    # Counts an upgrade.
    def bump_puzzle_upgrades(self, account):
        self.upgrades += 1

    # Saves a layout.
    def set_puzzle_scheme(self, account, scheme):
        self.schemes[scheme.get("id")] = scheme

    # Saved layouts.
    def get_puzzle_schemes(self, account):
        return self.schemes

    # Marks waiting to be given.
    def take_pending_puzzles(self, account):
        waiting, self.waiting = self.waiting, []
        return waiting


STORE = Store()    # the saved account
STORE.reset()
STUBS = {"gamedata": support.stub("gamedata", DATA_DIR="data", read_json=read),
         "state_store": STORE}    # what the real modules are replaced with
MODULES = ["features.ancient_marks." + name for name in ("board", "rules", "gate")]    # rebuilt around the stand-ins
support.forget(*MODULES)
marks_gate = support.import_with("features.ancient_marks.gate", STUBS)    # imports the rules and board
rules, board = marks_gate.rules, marks_gate.board    # the ones the gate uses
support.forget(*MODULES)


# The board rules.
class BoardTest(unittest.TestCase):
    # Boards open with the character's levels; characters without a condition have none.
    def test_boards(self):
        self.assertEqual((board.board_id(1), board.board_id(2), board.board_id(7)), (3, 0, 0))
        self.assertTrue(board.board_unlocked(1, 2, 20))
        for break_lv, lv in ((1, 20), (2, 19)):
            self.assertFalse(board.board_unlocked(1, break_lv, lv))
        self.assertFalse(board.board_unlocked(7, 9, 99))

    # Pieces must fit the board, in a known rotation, without overlapping themselves or each other.
    def test_layouts(self):
        self.assertEqual(board.piece_cells(501, 1, [1, 0]), [(1, 0), (1, 1)])
        for item, turn, position in ((501, 5, [0, 0]), (999, 0, [0, 0]), (501, 0, [0]), (501, 0, None)):
            self.assertIsNone(board.piece_cells(item, turn, position))
        self.assertTrue(board.validate_layout(1, [(500, 0, [0, 0]), (501, 0, [0, 1])]))
        for placements in ([(500, 0, [0, 0]), (501, 0, [0, 0])], [(502, 0, [0, 0])], [(500, 0, [5, 5])]):
            self.assertFalse(board.validate_layout(1, placements), placements)
        self.assertFalse(board.validate_layout(7, []))
        pieces = {"2": mark(2, character=1, position=[0, 1]), "1": mark(1, character=1, position=[0, 0]),
                  "3": mark(3, character=2, position=[1, 1]), "4": mark(4, character=1)}
        self.assertEqual([piece["uuid"] for piece in board.build_graph(1, pieces)["puzzle_place_infos"]], [1, 2])

    # New marks draw different attributes from their group.
    def test_rolls(self):
        random.seed(3)
        with mock.patch.dict(board.MARKS[500], AttrCount=9):
            self.assertEqual(sorted(board.roll_attributes(board.MARKS[500])), [41, 42, 43])
        with mock.patch.object(random, "uniform", return_value=99):    # past every weight: the last one
            self.assertEqual(board.roll_attributes(board.MARKS[500]), [43])

    # Upgrading, refining, splitting and breaking down follow the table.
    def test_costs_and_splits(self):
        self.assertEqual((board.decompose_award(500, 3), board.decompose_award(500, 4), board.decompose_award(9, 3)),
                         ((28, 5), None, None))
        self.assertEqual((board.up_quality_cost(500, 3), board.up_quality_cost(500, 4), board.up_quality_cost(9, 3)),
                         ((2, 100), None, None))
        self.assertTrue(board.can_upgrade_with(mark(1), mark(2, attributes=[42])))
        for spare in (mark(1, attributes=[42]), mark(2, attributes=[43]), mark(2, quality=4, attributes=[42]),
                      mark(2, item=501, attributes=[42])):
            self.assertFalse(board.can_upgrade_with(mark(1), spare), spare)
        self.assertFalse(board.can_upgrade_with(mark(1, quality=5), mark(2, attributes=[42])))
        self.assertEqual((board.refine_cost(500, 2), board.refine_cost(501, 1)), ((37, 4), None))
        self.assertTrue(board.validate_refine(mark(1), [(41, 42)]))
        for changes in ([], [(42, 43)], [(41, 41)], [(41, 51)], [(41, 42), (41, 42)]):
            self.assertFalse(board.validate_refine(mark(1), changes), changes)
        self.assertFalse(board.validate_refine(mark(1, item=9), [(41, 42)]))
        self.assertEqual(board.disassemble(mark(1, quality=4, attributes=[41, 42])), [[41], [42]])
        for piece in (mark(1), mark(1, item=501, quality=4), mark(1, quality=4, attributes=[])):
            self.assertIsNone(board.disassemble(piece), piece)


# A stand-in connection that records what is sent to it.
class Player:
    account_id = "a"    # any logged-in account

    # Starts with nothing recorded.
    def __init__(self):
        self.events = []    # what happened, as (kind, detail), kept in order because order matters

    # Records a log line.
    def log(self, text):
        self.events.append(("log", text))

    # Records a message sent to the game.
    def push(self, name, body):
        self.events.append((name, body))

    # Records an answer.
    def reply(self, request, body):
        self.events.append(("reply", body))

    # The recorded kinds, without log lines.
    def sent(self):
        return [kind for kind, _detail in self.events if kind != "log"]

    # The first recorded detail of one kind.
    def first(self, kind):
        return next(detail for found, detail in self.events if found == kind)


# The messages.
class MessagesTest(unittest.TestCase):
    # A new account with a few marks and a connection with the feature.
    def setUp(self):
        STORE.reset(mark(1), mark(2, attributes=[42]), mark(3, item=501, attributes=[]), mark(4, quality=4,
                    attributes=[41, 42]), mark(5, character=5, position=[1, 1]))
        self.player, self.router = Player(), Router()
        record = lambda what: lambda *args: self.player.push(what, args)
        self.marks = marks_gate.AncientMarks(self.player, marks_gate.MarkServices(
            push_character=record("character"), push_resources=record("resources"), push_resource=record("resource"),
            grant_items=record("items")))
        self.marks.register(self.router)

    # Sends one request and returns the answer's number.
    def ask(self, name, body):
        self.player.events.clear()
        self.assertTrue(self.router.dispatch(Request("c2gs_puzzle_" + name, 1, 1, body)))
        return self.player.first("reply")["errcode"]

    # The spot a placement asks for.
    @staticmethod
    def spot(uuid, x, y, character=1):
        return {"uuid": uuid, "buddy_id": character, "position": [x, y]}

    # Placements must fit an open board and not take marks from another character's board.
    def test_placing(self):
        self.assertEqual(self.ask("place_in", {"place_in": self.spot(1, 0, 0)}), board.OK)
        self.assertEqual(self.player.sent(), ["gs2c_puzzle_batch_update", "character", "reply"])
        for spot in (self.spot(2, 0, 0), self.spot(5, 1, 0), self.spot(2, 1, 0, 5), self.spot(9, 1, 0),
                     self.spot(2, 1, 0, 0)):
            self.assertEqual(self.ask("place_in", {"place_in": spot}), board.FAILED, spot)
        STORE.progress = {}
        self.assertEqual(self.ask("place_in", {"place_in": self.spot(2, 1, 0)}), board.FAILED)

    # Clearing a board first frees its cells; marks can then move from it.
    def test_batch_and_peel(self):
        STORE.bag["5"].update(buddy_id=1)
        batch = {"uninstall_buddy_id": 1, "place_in_list": [self.spot(1, 1, 1), self.spot(2, 0, 0)]}
        self.assertEqual(self.ask("batch_place_in", batch), board.OK)
        self.assertEqual(STORE.bag["5"]["buddy_id"], 0)
        self.assertEqual(self.ask("batch_place_in", {}), board.OK)
        self.assertEqual(self.ask("peel_off", {"uuids": [1, 99]}), board.OK)
        self.assertEqual((STORE.bag["1"]["buddy_id"], STORE.bag["1"]["position"]), (0, []))

    # Breaking down gives items for new marks and splits upgraded ones.
    def test_decompose(self):
        self.assertEqual(self.ask("decompose", {"uuids": [4, 5]}), board.OK)
        self.assertEqual(self.player.sent(), ["gs2c_puzzle_delete", "character", "gs2c_puzzle_batch_update", "items",
                                              "reply"])
        self.assertEqual(self.player.first("items"), ([(28, 5)],))
        for uuids in ([], [99], [3]):
            self.assertEqual(self.ask("decompose", {"uuids": uuids}), board.FAILED, uuids)
        with mock.patch.object(board, "disassemble", return_value=None):
            STORE.bag["9"] = mark(9, quality=4)
            self.assertEqual(self.ask("decompose", {"uuids": [9]}), board.FAILED)

    # Upgrading pays, uses up the spare and counts; each refusal changes nothing.
    def test_upgrade(self):
        body = {"uuid": 1, "consume_uuid_list": [2]}
        self.assertEqual(self.ask("up_quality", body), board.OK)
        self.assertEqual(self.player.sent(), ["resources", "resource", "gs2c_puzzle_delete",
                                              "gs2c_puzzle_batch_update", "reply"])
        self.assertEqual((STORE.upgrades, STORE.bag["1"]["quality"], STORE.bag["1"]["attr_list"]), (1, 4, [41, 42]))
        for wrong in ({"uuid": 1, "consume_uuid_list": [2]}, {"uuid": 5, "consume_uuid_list": [1]}, {}):
            self.assertEqual(self.ask("up_quality", wrong), board.FAILED, wrong)
        STORE.bag["8"] = mark(8, attributes=[42])
        self.assertEqual(self.ask("up_quality", {"uuid": 5, "consume_uuid_list": [8]}), board.FAILED)    # too poor
        with mock.patch.object(board, "up_quality_cost", return_value=None):    # free upgrades are not paid
            self.assertEqual(self.ask("up_quality", {"uuid": 5, "consume_uuid_list": [8]}), board.OK)
        self.assertNotIn("resources", self.player.sent())

    # Refining pays its item and swaps attributes.
    def test_refine(self):
        swap = {"uuid": 5, "refresh_attr_list": [{"attr_id": 41, "target_attr_id": 42}]}
        self.assertEqual(self.ask("refresh_attr", swap), board.OK)
        self.assertEqual((STORE.bag["5"]["attr_list"], STORE.res[37]), ([42], 2))
        self.assertEqual(self.ask("refresh_attr", swap), board.FAILED)
        STORE.res[37] = 0
        self.assertEqual(self.ask("refresh_attr", {"uuid": 1, "refresh_attr_list": [{"attr_id": 41,
                                                                                     "target_attr_id": 42}]}), board.FAILED)

    # Layouts are saved; logged-out requests are refused.
    def test_schemes_and_logged_out(self):
        self.assertEqual(self.ask("save_scheme", {"puzzle_scheme": {"id": 4}}), board.OK)
        self.assertEqual(STORE.schemes, {4: {"id": 4}})
        self.player.account_id = ""
        self.assertEqual(self.ask("save_scheme", {}), board.FAILED)
        self.player.events.clear()
        self.marks.push_list()
        self.assertEqual(self.player.events, [])

    # A mark the player never had before is also announced to the Archive, which shows a mark as "Not Obtained" until then.
    # One the player had before is not announced again.
    def test_new_mark_reaches_the_archive(self):
        self.marks.grant([502])
        arrivals = [body for name, body in self.player.events if name == "gs2c_puzzle_arch_update"]
        self.assertEqual(arrivals, [{"puzzle_arch_data": {"id": 502, "red_state": True}}])
        self.player.events.clear()
        self.marks.grant([502])
        self.assertEqual([name for name, _body in self.player.events if name == "gs2c_puzzle_arch_update"], [])

    # Waiting marks are created before the list is sent; unknown items are skipped.
    def test_grants_and_list(self):
        STORE.waiting = [500, 999]
        self.marks.push_list()
        self.assertEqual(len(self.player.first("gs2c_puzzle_list")["puzzles"]), 6)
        self.player.events.clear()
        self.assertEqual([piece["id"] for piece in self.marks.grant([500, 999])], [500])
        self.assertIn("999", self.player.events[0][1])
        self.player.events.clear()
        self.assertEqual(self.marks.grant([999]), [])
        self.assertEqual(self.player.sent(), [])


if __name__ == "__main__":
    unittest.main()
