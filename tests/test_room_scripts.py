# Tests of the room script tables (features/room_scripts), with made-up scripts.

import json
import os
import tempfile
import unittest
from unittest import mock

import support
from features.room_scripts import chains, tables, walk
from features.room_scripts.kinds import Action, Event


# One action.
def act(kind, **fields):
    return dict(Type=kind, **fields)


# One event, with its actions and condition branches.
def event(kind, actions=(), branches=(), **fields):
    made = dict(Type=kind, **fields)
    if actions:
        made["Actions"] = list(actions)
    if branches:
        made["ConditionActions"] = list(branches)
    return made


# Walking scripts.
class WalkTest(unittest.TestCase):
    # Tables come out before their contents, later ones first; actions come out in script order.
    def test_walk(self):
        first, second = {"a": 1}, {"b": {"c": 2}}
        self.assertEqual(list(walk.parts(first, [second])), [second, {"c": 2}, first])
        nested = event(0, actions=[act(1, Then={"Actions": [act(2), "x", {"no": "type"}]}), act(3)])
        self.assertEqual([action["Type"] for action in walk.actions([nested])], [1, 2, 3])

    # Timeline paths compare without "Root/" or spaces.
    def test_timeline_key(self):
        self.assertEqual(walk.timeline_key("/Root/a b/c"), "ab/c")
        self.assertEqual(walk.timeline_key(5), "")


# The per-script tables.
class TablesTest(unittest.TestCase):
    # NPC use events: their conditions, repeatable NPCs and first entry spawns.
    def test_npcs(self):
        events = [event(Event.FINISH_INTERACT_NPC, ConditionVariable="v", IsNotCondition=True,
                        branches=[{"NPCId": "5", "FinishMarkVariable": "done"}, {"NPCId": 6, "Actions": [
                            act(Action.ADD_FUNCTION_NPC, NPCId=6)]}, {}]),
                  event(Event.ON_FIRST_ENTER, actions=[act(Action.ADD_FUNCTION_NPC, NPCId=7, PosKey="p"),
                                                       act(Action.ADD_FUNCTION_NPC, NPCId=8)])]
        self.assertEqual(tables.npc_events(events)[5], [{"cv": "v", "inc": True, "forever": False, "fmv": "done"}])
        self.assertEqual(tables.repeatable_npcs(events), {6})
        self.assertEqual(tables.first_entry_npcs(events), [{"npc_id": 7, "pos_key": "p", "rotation": 0, "name": ""}])

    # Done markers, exits, one-time waves and the story that finishes a room.
    def test_progress(self):
        events = [event(1, actions=[act(Action.CREATE_ALL_TRANSMIT)], FinishMarkVariable="open"),
                  event(1, branches=[{"FinishMarkVariable": "used"}]),
                  event(Event.ENTER_AREA, branches=[
                      {"Key": "w", "IsRemoveAfterEnter": 1, "IsRemoveForever": 1,
                       "Actions": [act(Action.ADD_MONSTER)]}, {"Key": "x", "Actions": [act(Action.ADD_MONSTER)]}]),
                  event(Event.STORY_END, branches=[{"StoryId": "9", "Actions": [act(Action.FINISH_END)]}])]
        self.assertEqual(tables.finish_variables(events), {"open", "used"})
        self.assertEqual(tables.exit_variables(events), {"open"})
        self.assertEqual(tables.once_monster_areas(events), {"w"})
        self.assertEqual((tables.finish_story(events), tables.finish_story([])), (9, None))

    # Objects and walls raised on every entry and never taken down.
    def test_entry(self):
        show = [act(Action.SET_SCENE_OBJ_VISIBLE, ObjName=name, Visible=True) for name in ("wall", "gone")]
        events = [event(Event.ON_ENTER, actions=show + [act(Action.OPEN_FIGHT_AIR_WAVE_GROUP, GroupID=1),
                                                        act(Action.OPEN_FIGHT_AIR_WAVE_GROUP, GroupID=2),
                                                        act(Action.CLOSE_FIGHT_AIR_WAVE_GROUP, GroupID=2)]),
                  event(Event.FIGHT_END, actions=[act(Action.SET_SCENE_OBJ_VISIBLE, ObjName="gone", Visible=False)]),
                  event(Event.ON_ENTER, ConditionVariable="c",
                        actions=[act(Action.SET_SCENE_OBJ_VISIBLE, ObjName="cond", Visible=True)])]
        self.assertEqual((tables.entry_objects(events), tables.entry_air_walls(events)), ({"wall"}, {1}))

    # Timelines, exits after waves and fights, and hits that calm a unit.
    def test_doors_and_hits(self):
        events = [event(1, actions=[act(Action.PLAY_REVERSIBLE_TIMELINE, Path="Root/a", IsSaveState=1),
                                    act(Action.ADD_MONSTER, RefreshCfg={"x": {"CustomEventName": "after"}})]),
                  event(Event.FUNC_MODULE, EventName="after",
                        actions=[act(Action.OPEN_APPOINT_TP_DIR, Direction=2)]),
                  event(Event.FIGHT_END, actions=[act(Action.OPEN_APPOINT_TP_DIR, Direction="3")]),
                  event(Event.ON_HIT_NPC, branches=[{"NPCName": "guard", "Actions": [
                      act(Action.SET_CD_NPC_INOFFENSIVE, NpcName="guard")]}])]
        self.assertEqual(tables.reversible_timelines(events),
                         {"a": {"path": "Root/a", "plat": "", "rewind": 0, "save": True}})
        self.assertEqual(tables.post_wave_modules(events), ["after"])
        self.assertEqual(tables.fight_end_doors(events), {3})
        self.assertEqual(tables.calming_hits(events), {"guard": (3, 0)})

    # Shared variables to restore, escorts and the areas that settle a stage.
    def test_recovery_and_settle(self):
        events = [event(Event.ON_CHAPTER_NODE_CONTINUE, actions=[act(Action.SET_SYNC_VAR, Key="k", Value=1),
                                                                 act(Action.SET_SYNC_VAR, Key="s", Value=1)]),
                  event(Event.TEXTURE_GUIDE_FINISH, actions=[act(Action.SET_SYNC_VAR, Key="k", Value=2),
                                                             act(Action.SET_SYNC_VAR, Key="s", Value=1)]),
                  event(1, actions=[act(Action.ADD_NPC_BY_POS_KEY, ResId=4, Level=900),
                                    act(Action.ADD_NPC_BY_POS_KEY, ResId=5, Level=899)]),
                  event(Event.ENTER_AREA, branches=[{"Key": "end", "Actions": [act(Action.PLAY_STORY, StoryId=8)]}])]
        self.assertEqual(tables.continue_recovery(events), {"k": 2})
        self.assertEqual(tables.escort_units(events), [4])
        for script in ({"FinishiConditionDict": {"7": {"StoryId": 8}}},
                       {"finish_condition_types": [0, 0, 0, 0, 0, 0, {"StoryId": 8}]}):
            self.assertEqual(tables.settle_areas(script, events), {"end"})
        for script in ({}, {"FinishiConditionDict": {"7": 1}}, {"FinishiConditionDict": [1]}):
            self.assertEqual(tables.settle_areas(script, events), set())

    # A chain of riddle NPCs ends with a chest the server gives, unless the script spawns it.
    def test_npc_chains(self):
        events = [event(Event.ENTER_AREA, ConditionVariable="30",
                        branches=[{"Actions": [act(Action.ADD_FUNCTION_NPC, NPCId=1, PosKey="a")]}]),
                  event(Event.FUNC_MODULE, EventName="spawn", ConditionVariable="30",
                        actions=[act(Action.ADD_FUNCTION_NPC, NPCId=2)]),
                  event(Event.FUNC_MODULE, EventName="BOXAFTER30", ConditionVariable="30",
                        actions=[act(Action.ADD_FUNCTION_NPC, NPCId=3),
                                 act(Action.SET_FOREVER_VARIABLE, Variable=30),
                                 act(Action.SET_SCENE_OBJ_VISIBLE, ObjName="Fx_Common_BoxGuide30")])]
        ends, afters, chests = tables.npc_chains(events, {30: []})
        self.assertEqual((ends, afters), ({1: "BOXAFTER30", 2: "BOXAFTER30"}, {1: "BOXAFTER30", 2: "BOXAFTER30"}))
        self.assertEqual(chests[1], {"chest_id": 30, "pos_key": "a", "prop_npc_id": 3})
        spawned = events + [event(1, actions=[act(Action.ADD_TREASURE_CHEST, TreasureChestId=30)])]
        self.assertEqual(tables.npc_chains(spawned, {30: []})[2], {})
        words = [event(Event.ENTER_AREA, ConditionVariable="w",
                       branches=[{"Actions": [act(Action.ADD_FUNCTION_NPC, NPCId=4)]}])]
        self.assertEqual(tables.npc_chains(words, {}), ({}, {}, {}))

    # One-time areas and the guide a room waits for.
    def test_other(self):
        script = {"Events": [event(Event.ENTER_AREA, ConditionVariable="40", IsNotCondition=1,
                                   branches=[{"Key": "a", "Actions": [act(Action.ADD_MONSTER)]}]),
                             event(1, actions=[act(Action.ADD_TREASURE_CHEST, TreasureChestId=40)]),
                             event(Event.ENTER_AREA, ConditionVariable="x", IsNotCondition=1, branches=[
                                 {"Key": "b", "Actions": [act(Action.REMOVE_AREA, AreaName="b")]},
                                 {"Key": "c", "IsRemoveForever": 1}, {"Actions": []}])]}
        self.assertEqual(tables.once_areas(script), ["b", "c"])
        guides = [event(1, actions=[act(Action.START_GUIDE, GuideId=guide) for guide in (1, 2, 3, 4)])]
        ranked = {1: {"sort": 1}, 2: {"sort": 5}, 3: {"sort": 5}}
        self.assertEqual((tables.gating_guides(guides, ranked), tables.gating_guides(guides, {})), ((2, 3), ()))


# Event chains.
class ChainsTest(unittest.TestCase):
    # A chain follows stories, timelines and named events, but never runs into another player event.
    def test_chain(self):
        events = [event(Event.ENTER_AREA, actions=[act(Action.PLAY_STORY, StoryId=1)]),
                  event(Event.STORY_BEGIN, branches=[{"StoryId": 1}], actions=[act(Action.PLAY_TIMELINE, Path="t")]),
                  event(Event.PLAY_TIMELINE_END, branches=[{"TimelineName": "t"}, {"TimelineName": ""}],
                        actions=[act(Action.CALL_CUSTOM_EVENT, CustomEventName="m")]),
                  event(Event.FUNC_MODULE, EventName="m", actions=[act(Action.PLAY_STORY, StoryId=2)]),
                  event(Event.STORY_END, branches=[{"StoryId": 2}, {}]),
                  event(Event.ENTER_AREA, branches=[{"StoryId": 1}])]
        self.assertEqual(chains.event_chain(events, 0), ({0, 1, 2, 3, 4}, {4}))
        self.assertEqual(chains.event_chain(events, 9), (set(), {9}))
        self.assertEqual(chains.event_chain(None, 0), (set(), set()))
        loop = [event(Event.STORY_BEGIN, branches=[{"StoryId": 1}], actions=[act(Action.PLAY_STORY, StoryId=1)])]
        self.assertEqual(chains.event_chain(loop, 0), ({0}, {0}))


# The made-up scripts of the index: room 10120101's own, a room only a script knows, and a broken file.
SCRIPTS = {
    "Sc1.10120101.json": {"room_id": "10120101", "Events": [
        event(Event.ON_CHAPTER_NODE_CONTINUE, actions=[act(Action.START_GUIDE, GuideId=1)]),
        event(Event.STORY_END, branches=[{"StoryId": 4, "Actions": [act(Action.FINISH_END)]}])]},
    "Sc1.99.json": {"room_id": 99, "Events": [event(Event.ENTER_AREA, branches=[{"Key": "k", "IsRemoveForever": 1}])]},
    "broken.json": None, "notes.txt": {},
}
FOLDER = tempfile.TemporaryDirectory()    # the made-up data folder
os.makedirs(os.path.join(FOLDER.name, "room_events", "raw"))
for name, content in SCRIPTS.items():
    with open(os.path.join(FOLDER.name, "room_events", "raw", name), "w", encoding="utf-8") as handle:
        handle.write("{" if content is None else json.dumps(content))


# Stands in for gamedata.read_json: the guides, the riddle answers and kinds, or the file itself.
def read_json(path):
    if path.endswith("guide_fight_ui.json"):
        return {"guides": {"1": {"sort": 2}}}
    if path.endswith("ch2_choose_npc.json"):
        return {"_note": 1, "7": {"event_result": ["not the correct answer", "yes", ""]},
                "8": {"event_result": ["a", "b"]}}
    if path.endswith("npc_kinds.json"):
        return {"kinds": {"5": "2"}}
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


ROOMS = support.stub("features.fight_rooms.data", CHEST_AWARDS={},    # made-up room tables
                     ROOM_EVENTS={10120101: {"scene_logic_id": "Sc1.10120101"},
                                  5: {"source": "behavior_loader x"}, 6: None},
                     CHAPTER2_SCENES={99: {"scene_logic_id": "Sc1.99"}, 98: {}})
# What the real modules are replaced with.
STUBS = {"gamedata": support.stub("gamedata", DATA_DIR=FOLDER.name, read_json=read_json,
                                  table=lambda name: {}),
         "features.fight_rooms.data": ROOMS}
support.forget("features.room_scripts.index", "features.room_scripts.data", "features.fight_rooms.data")
with mock.patch("builtins.print"):
    index = support.import_with("features.room_scripts.index", STUBS)    # reads the made-up scripts
    data = support.import_with("features.room_scripts.data", STUBS)      # and the made-up settings
support.forget("features.room_scripts.index", "features.room_scripts.data", "features.fight_rooms.data")


# The index and settings.
class IndexTest(unittest.TestCase):
    # Every readable script is read, new rooms join the room table, and the later tables use them.
    def test_index(self):
        self.assertEqual(sorted(index.SCENE_EVENTS), ["Sc1.10120101", "Sc1.99"])
        self.assertEqual(ROOMS.ROOM_EVENTS[99]["source"], "raw-only")
        self.assertEqual((index.BEHAVIOR_ROOMS, index.FINISH_STORIES), ({5}, {10120101: 4}))
        self.assertEqual((index.GATING_GUIDES, index.CONTINUE_ROOMS), ({10120101: (1,)}, {10120101}))
        self.assertEqual(index.ONCE_AREAS, {99: ["k"]})

    # Rooms with bad ids are skipped.
    def test_bad_rooms(self):
        index._add_room({"room_id": "x"}, "s")
        index._add_finish_story({"room_id": None}, [])
        self.assertNotIn("x", ROOMS.ROOM_EVENTS)

    # A failure leaves the tables as far as they got, with a warning.
    def test_failures(self):
        with mock.patch.object(index.os, "listdir", side_effect=OSError("gone")), mock.patch("builtins.print") as out:
            index._read_scripts()
        with mock.patch.object(index.gamedata, "read_json", side_effect=OSError("gone")), \
                mock.patch.object(index, "SCENE_EVENTS", {"bad": None}), \
                mock.patch.object(index.fight_rooms, "ROOM_EVENTS", None), mock.patch("builtins.print"):
            self.assertEqual((index._gating_guides(), index._continue_rooms()), ({}, set()))
        with mock.patch.object(index.os.path, "exists", return_value=True), mock.patch("builtins.print"):
            with mock.patch.object(index.gamedata, "read_json", side_effect=OSError("gone")):
                self.assertEqual(index._once_areas(), {})
        self.assertGreaterEqual(out.call_count, 1)

    # Riddles with one right answer, unit kinds, and empty settings without their files.
    def test_settings(self):
        self.assertEqual((data.RIDDLE_ANSWERS, data.NPC_KINDS), ({7: 2}, {5: 2}))
        with mock.patch.object(data.gamedata, "read_json", side_effect=OSError("gone")), mock.patch("builtins.print"):
            self.assertEqual((data._riddle_answers(), data._npc_kinds()), ({}, {}))


if __name__ == "__main__":
    unittest.main()
