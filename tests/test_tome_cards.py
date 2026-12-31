# Tests of the cards of a Tome of Fate run (features/tome_of_fate/fight_cards): the board push and the answer to an event option.

import types
import unittest
from unittest import mock

import support

# The cards of the made-up stage: floor 1 has a task, a rest, an event, a shop and a plain card, and floor 2 one plain card.
CARDS = [[{"id": 1, "type": 11, "arg": [5, 2]}, {"id": 2, "type": 12, "arg": [6]}, {"id": 3, "type": 13},
          {"id": 4, "type": 15}, {"id": 5, "type": 1}], [{"id": 6, "type": 1}]]
# The made-up stage: two floors, and the cards above.
STAGE = {"floors": [10, 11], "floor_cards": CARDS}
# The made-up shared Tome table: stage 1.
DATA = support.stub("features.tome_of_fate.data", STAGES={1: STAGE}, LIGHT_DUST_ITEM=500001)
# The made-up event options: 100 cuts the Lost Value, 101 has buffs, 102 costs Light Dust and 103 gives some.
EVENT_OPTIONS = {100: {"Id": 100, "Effect": "cut"}, 101: {"Id": 101, "Effect": "buffs"},
                 102: {"Id": 102, "Effect": "pay", "ConditionType": 1, "Arg": [500001, 30]},
                 103: {"Id": 103, "Effect": "You get 20 Light Dust"}}
# The made-up buffs of option 101: a magic cast, an ability offer, an ornament, a pool, a type not built and an unknown ornament.
OPTION_BUFFS = {1: {"Type": 52, "Arg": [77]}, 2: {"Type": 47, "Arg": [8]}, 3: {"Type": 54, "Arg": [31]}, 4: {"Type": 54, "Arg": [32]},
                5: {"Type": 99}, 6: {"Type": 54, "Arg": [33]}}
# The made-up task cards: 9 has a reward that is not built, 20 lowers the Lost Value and 21 gives Light Dust.
# Cards 22 and 23 give a buff, card 24 offers an ornament pool and card 25 gives Echoes of Blessings.
TASK_CARDS = {9: {"AwardTpye": 1, "AwardParam": 2, "AwardCount": 3}, 20: {"AwardTpye": 3, "AwardParam": 2},
              21: {"AwardTpye": 5, "AwardParam": 500001, "AwardCount": 7}, 22: {"AwardTpye": 7, "AwardParam": 1},
              23: {"AwardTpye": 7, "AwardParam": 2}, 24: {"AwardTpye": 6, "AwardParam": 32},
              25: {"AwardTpye": 5, "AwardParam": 4, "AwardCount": 0}}
# The made-up fight tables: one event in the pool, and the task cards above.
FIGHT_DATA = support.stub(
    "features.tome_of_fate.fight_data", EVENT_POOL=[90], TASK_CARDS=TASK_CARDS, REWARD_LOWER_LOST_VALUE=3, REWARD_AWARD=5,
    REWARD_ORNAMENT_POOL=6, REWARD_BUFF=7, TASK_BUFF_DROPS_PHRASE=47, ECHO_OF_BLESSINGS_ITEM=29,
    TASK_BUFFS={1: {"type": 47, "arg": [8]}, 2: {"type": 9, "arg": [1]}},
    SHOP_SELLS_PHRASE=1, EVENTS={90: {"Option": [100, 101, 102, 103]}}, EVENT_OPTIONS=EVENT_OPTIONS, OPTION_CHANGES_LOST_VALUE=6,
    OPTION_EFFECTS={101: {"MastOptionEffect": [{"Id": 1, "Value": 1}, {"Id": 1, "Value": 2}, {"Id": 1, "Value": 3}, {"Id": 1, "Value": 4},
                                                {"Id": 2, "Value": 9}, {"Id": 1, "Value": 5}, {"Id": 1, "Value": 6}]}},
    OPTION_BUFFS=OPTION_BUFFS, ORNAMENTS={31}, ORNAMENT_POOLS={32}, REST_LOWER_LOST_VALUE=1, REST_UPGRADE_RANDOM=2, REST_GET_ORNAMENTS=3,
    REST_UPGRADE_CHOSEN=4, REST_REVIVE_HERO=5, REST_HEAL_HERO=6, PHRASES={20: {"MaxGrade": 3}, 21: {}},
    RECUPERATION_OPTIONS={11: {"Type": 1, "Arg": [2]}, 12: {"Type": 2}, 13: {"Type": 3}, 14: {"Type": 4}, 15: {"Type": 5},
                          16: {"Type": 9, "Name": "Mystery"}})
# The made-up offers: a rest card offers options 7 and 8, a task card an offer built from its group, count and seed.
# The text "cut" of an option lowers the Lost Value by 3 and "raise" raises it by 2; other texts change nothing.
# The phrases that can be raised are all the owned ones, in order.
OFFERS = support.stub("features.tome_of_fate.offers", rest_options=lambda group, step: [7, 8],
                      task_offer=lambda group, count, seed: ("tasks", group, count, seed),
                      lost_value_change=lambda text: {"cut": -3, "raise": 2}.get(text),
                      upgradable_phrases=lambda owned: sorted(owned))
# The made-up test rig, which forces nothing.
RIG = support.stub("test_rig", forced_event_for_card=lambda card_id: None)
# The made-up storage, which records the run it is told is active.
STORE = support.stub("state_store", set_curse_ring_active_run=mock.Mock())
# The made-up packer of scene call arguments, which hands its arguments back as they are.
SERI = support.stub("core.seri", pack=lambda *args: args)
# What the real modules are replaced with.
STUBS = {"features.tome_of_fate.data": DATA, "features.tome_of_fate.fight_data": FIGHT_DATA, "features.tome_of_fate.offers": OFFERS,
         "test_rig": RIG, "state_store": STORE, "core.seri": SERI}
# The module under test is forgotten around its import, which uses the made-up modules.
support.forget("features.tome_of_fate.fight_cards", *STUBS)
with mock.patch("builtins.print"):
    fight_cards = support.import_with("features.tome_of_fate.fight_cards", STUBS)    # the module under test
support.forget("features.tome_of_fate.fight_cards", *STUBS)


# A made-up Tome run that has the board push and answers what it asks of the rest of the run with fixed values.
class Cards(fight_cards.TomeCards):
    # Starts at floor 1 with nothing set up, no used events and no accepted tasks.
    def __init__(self, fight):
        self._fight = fight    # the fight
        self._curse_ring_floor_idx = 1    # the floor the run is on
        self._curse_quick_seeded = False    # whether the run was quick-started
        self._curse_quick_light_dust = None    # the Light Dust a quick stage starts with, None when its save holds none
        self._curse_ring_value = 5    # the Lost Value
        self._curse_run_stats = {"dust": 4, "ornaments": 4}    # the run counts
        self._curse_ring_used_events = set()    # the events that came up already
        self._curse_ring_card_offers = {}    # the ability offers by card
        self._curse_ring_card_ornaments = {}    # the ornament offers by card
        self._curse_ring_push_debuffs = None    # the debuffs to show instead of the real ones
        self._curse_ring_debuffs = [3]    # the debuffs
        self._curse_ring_accepted_tasks = {}    # the accepted tasks
        self._curse_ring_remodel_used = 2    # how often a card was remodelled
        self.dust_set = []    # the Light Dust amounts set
        self.buffs_pushed = 0    # how often the buffs were sent
        self.snapshots = []    # the snapshots saved
        self.dust = 10    # the Light Dust held
        self.counts = []    # the task counts, as (name, amount)
        self.settled = 0    # how often the debuffs were settled
        self.unlocked = []    # the codex entries unlocked, as (kind, id)
        self.ability_drops = []    # the ability pools offered
        self.ornaments_placed = []    # the ornaments placed, as (id, source)
        self.ornament_drops = []    # the ornament pools offered
        self.spent = []    # the Light Dust costs taken
        self.card_ids = {3: 3}    # the card id of each card index the game sends
        self._curse_ring_owned_abilities = {}    # the phrases held, by id and grade
        self.phrase_magic = []    # the phrase grade magics cast, as (id, grade)
        self.catchups = []    # the ornaments the gift pick caught up on
        self.final_preps = []    # the picks of the chosen upgrade
        self.rests = []    # the rest options used for a hero, as (option, pick)

    # The starting Light Dust of a run.
    def _ld_start_bonus(self):
        return 40

    # Records the Light Dust set, and holds it.
    def _light_dust_set(self, amount):
        self.dust_set.append(amount)
        self.dust = amount

    # The Light Dust held.
    def _light_dust(self):
        return self.dust

    # Records a Light Dust cost.
    def _spend_light_dust(self, cost):
        self.spent.append(cost)

    # The card id of a card index the game sent, None when there is none.
    def _curse_ring_card_id(self, index):
        return self.card_ids.get(index)

    # Records a task count.
    def _curse_task_count(self, name, amount=1):
        self.counts.append((name, amount))

    # Records that the debuffs were settled.
    def _curse_ring_settle_debuffs(self):
        self.settled += 1

    # Records a codex unlock.
    def _unlock_illustrated(self, kind, entry_id):
        self.unlocked.append((kind, entry_id))

    # Records an ability pool offer.
    def _push_buff_ability_drop(self, pool):
        self.ability_drops.append(pool)

    # Records an ornament placed.
    def _place_ornament(self, ornament_id, source):
        self.ornaments_placed.append((ornament_id, source))

    # Records an ornament pool offer.
    def _push_buff_ornament_drop(self, pool, card_id=None):
        self.ornament_drops.append(pool)

    # Records the grade magic cast for a phrase.
    def _cast_phrase_grade_magic(self, ability_id, grade):
        self.phrase_magic.append((ability_id, grade))

    # Records the gift pick catch-up of an ornament.
    def _gift_pick_catchup(self, ornament_id):
        self.catchups.append(ornament_id)

    # Records the pick of the chosen upgrade.
    def _use_final_preparation(self, pick):
        self.final_preps.append(pick)

    # Records the use of a revive or heal option.
    def _use_recuperation_rest(self, option_cfg, pick):
        self.rests.append((option_cfg["Type"], pick))

    # Records that the buffs were sent.
    def _push_battle_buffs(self):
        self.buffs_pushed += 1

    # The shop of a card: one for the shop card, which has an id of 4.
    def _build_shop_state(self, card, floor_idx):
        return ("shop", card["id"], floor_idx)

    # The task list shown on a task card.
    def _build_task_card_list(self, card_id):
        return ["task-list", card_id]

    # The rest data shown on a rest card.
    def _build_recuperation_card_data(self, card_id):
        return {"rest": card_id}

    # The shop data shown on a shop card.
    def _build_shop_card_data(self, card_id):
        return {"shop": card_id}

    # The progress of an accepted task.
    def _curse_task_progress(self, task_id, state):
        return 6

    # The school module of the message.
    def _build_sect_module(self):
        return {"sects": []}

    # Records a snapshot.
    def _curse_save_snapshot(self, reason):
        self.snapshots.append(reason)


# The tests of what is set up and sent.
class CurseDataTest(unittest.TestCase):
    # Starts a run in stage 1, in the room of card 2, with an account.
    def setUp(self):
        self.fight = support.RecordingPlayer("acc")
        self.fight.current_point_id = 1
        self.fight.current_room_num = 2
        self.run = Cards(self.fight)
        STORE.set_curse_ring_active_run.reset_mock()
        self.addCleanup(setattr, RIG, "forced_event_for_card", RIG.forced_event_for_card)

    # The message of the first push of floor 1: every card with its data, and the floor set up.
    def test_first_push(self):
        self.run._push_curse_data()
        body = self.fight.first("gs2c_curse_data")
        self.assertEqual((body["circle_index"], body["curse_value"], body["card_index_list"]), (1, 0, [1, 2, 3, 4, 5]))
        self.assertEqual(body["card_list"], [
            {"id": 1, "index": 1, "task_list": ["task-list", 1]}, {"id": 2, "index": 2, "recuperation_data": {"rest": 2}},
            {"id": 3, "index": 3, "event_data": {"event_id": 90, "option_room": []}},
            {"id": 4, "index": 4, "new_shop_data": {"shop": 4}}, {"id": 5, "index": 5}])
        self.assertEqual((body["card_index"], body["remoduling_count"], body["curse_debuff_list"]), (2, 2, [3]))
        self.assertEqual(body["sect_module"], {"sects": []})
        self.assertEqual(self.run._curse_ring_card_recup, {2: {"group_id": 6, "step": 1, "options": {7: 1, 8: 1}}})
        self.assertEqual(self.run._curse_ring_card_tasks, {1: ("tasks", 5, 2, (1, 1, 1))})
        self.assertEqual(self.run._curse_ring_card_shop, {4: ("shop", 4, 1)})
        self.assertEqual((self.run.dust_set, self.run.buffs_pushed, self.run.snapshots), ([40], 1, ["floor_start"]))
        self.assertEqual(self.run._curse_run_stats, {"dust": 0, "ornaments": 0})
        STORE.set_curse_ring_active_run.assert_called_once_with("acc", 1, 1)

    # A second push of the same floor sends the board again but does not set the floor up or save a snapshot again.
    def test_second_push_does_not_set_up(self):
        self.run._push_curse_data()
        self.run._curse_ring_value = 8
        self.run._push_curse_data()
        self.assertEqual((self.run.dust_set, self.run.snapshots), ([40], ["floor_start"]))
        self.assertEqual([body["curse_value"] for name, body in self.fight.events if name == "gs2c_curse_data"], [0, 8])

    # A quick-started run keeps its Lost Value and counts, and a later floor sets no starting dust.
    def test_quick_seeded_and_later_floor(self):
        self.run._curse_quick_seeded = True
        self.run._push_curse_data()
        self.assertEqual((self.run._curse_ring_value, self.run._curse_run_stats["dust"]), (5, 4))
        self.run._curse_ring_floor_idx = 2
        self.run._push_curse_data()
        self.assertEqual(self.run.dust_set, [40])
        sent = [body for name, body in self.fight.events if name == "gs2c_curse_data"]
        self.assertEqual(sent[-1]["card_index_list"], [1])

    # A quick stage whose save holds Light Dust starts with that amount, not the start bonus; a save holding 0 starts with 0.
    def test_quick_seeded_light_dust(self):
        for saved in (77, 0):
            self.run._curse_quick_seeded, self.run._curse_quick_light_dust = True, saved
            self.run.dust_set.clear()
            self.run._curse_ring_live_cards_floor = None
            self.run._push_curse_data()
            self.assertEqual(self.run.dust_set, [saved])

    # A card the test rig forces gets the forced event, and an empty event pool draws none.
    def test_forced_event_and_empty_pool(self):
        RIG.forced_event_for_card = lambda card_id: 77
        self.run._push_curse_data()
        self.assertEqual(self.run._curse_ring_card_events, {3: 77})
        self.assertTrue(any("TEST RIG: card 3 forced to event 77" in line for line in self.fight.lines()))
        RIG.forced_event_for_card = lambda card_id: None
        self.run._curse_ring_live_cards_floor = None
        with mock.patch.object(FIGHT_DATA, "EVENT_POOL", []):
            self.run._push_curse_data()
        self.assertEqual(self.run._curse_ring_card_events, {})

    # Offers that wait on a card are added to its entry, the accepted tasks are listed, and an override names the card.
    def test_offers_tasks_and_card_index(self):
        self.run._curse_ring_card_offers = {1: {"abilities": [1]}}
        self.run._curse_ring_card_ornaments = {5: {"ornaments": [2]}}
        self.run._curse_ring_push_debuffs = [4, 4]
        self.run._curse_ring_accepted_tasks = {9: {"state": 2}, 99: {"state": 1}}
        self.run._push_curse_data(card_index_override=4)
        body = self.fight.first("gs2c_curse_data")
        self.assertEqual(body["card_list"][0]["ability_drop_data"], {"abilities": [1]})
        self.assertEqual(body["card_list"][4]["ornaments_drop_data"], {"ornaments": [2]})
        self.assertEqual(body["curse_debuff_list"], [4, 4])
        self.assertEqual(body["curse_task"], [{"id": 9, "state": 2, "progress": [{"id": 1, "progress": 6}],
                                               "task_reward": {"reward_type": 1, "id": 2, "value": 3, "pack_args": ""}}])
        self.assertEqual(body["card_index"], 4)

    # A stage the Tome does not have sends nothing, and a failing send is logged without a snapshot or a saved run.
    def test_no_stage_and_failing_send(self):
        self.fight.current_point_id = 99
        self.run._push_curse_data()
        self.assertEqual(self.fight.sent(), [])
        self.fight.current_point_id = 1

        # A send that always fails.
        def failing(name, body):
            raise RuntimeError("down")
        self.fight.push = failing
        self.run._push_curse_data()
        self.assertTrue(any("push curse_data failed: down" in line for line in self.fight.lines()))
        self.assertEqual(self.run.snapshots, [])
        STORE.set_curse_ring_active_run.assert_not_called()

    # A run that cannot be saved as active is logged, and the snapshot is still taken.
    def test_active_run_save_fails(self):
        STORE.set_curse_ring_active_run.side_effect = RuntimeError("full")
        self.addCleanup(setattr, STORE.set_curse_ring_active_run, "side_effect", None)
        self.run._push_curse_data()
        self.assertTrue(any("set_curse_ring_active_run failed: full" in line for line in self.fight.lines()))
        self.assertEqual(self.run.snapshots, ["floor_start"])


# The tests of the answer to an event option.
class EventOptionTest(unittest.TestCase):
    # Starts a run on floor 1, in the room of event card 3 whose event is 90, with the floor already set up.
    def setUp(self):
        self.fight = support.RecordingPlayer("acc")
        self.fight.current_point_id = 1
        self.fight.current_room_num = 3
        self.fight.hero_uuid = 4
        self.fight._hero_uuid_to_buddy_id = {4: 1001}
        self.replies = []    # the answers sent
        self.fight.send_reply = lambda name, session_id, body, proto_id: self.replies.append((name, body))
        self.run = Cards(self.fight)
        self.run._curse_ring_card_events = {3: 90}
        self.run._curse_ring_live_cards = [1, 2, 3, 4, 5]
        self.run._curse_ring_live_cards_floor = 1

    # Makes the request that picks option number `option_idx` of the event card.
    def pick(self, option_idx, body=True):
        request = types.SimpleNamespace(body={"card_index": 3, "option_idx": option_idx} if body else None, session_id=5, proto_id=6)
        self.run._on_select_event_option(request)

    # An option that cuts the Lost Value settles the debuffs, tells the game, counts the cut and closes the event.
    def test_lost_value_cut(self):
        self.pick(1)
        self.assertEqual((self.run._curse_ring_value, self.run.settled, self.run.counts), (2, 2, [("lost_value_deleted", 3)]))
        self.assertEqual(self.fight.first("gs2c_curse_update_value_and_debuff"),
                         {"curse_value": 2, "curse_debuff_list": [3], "invalid_debuff_indexs": []})
        self.assertEqual(self.replies, [("c2gs_select_event_option", {"errcode": 0, "option_effect_list": [
            {"type": 6, "value": 2, "count": 0}]})])
        self.assertEqual((self.run._curse_ring_card_events, self.run._curse_ring_used_events, self.run.unlocked), ({3: 0}, {90}, [(3, 90)]))
        self.assertEqual(self.fight.first("gs2c_curse_data")["card_index"], 3)
        self.assertTrue(any("option_id=100 effect='cut' lost_value_delta=-3 -- resolved as terminal" in line for line in self.fight.lines()))

    # An event card that carries Lost Value (the "+1" shown on it) adds it when its event is answered.
    # It comes before the option's own change.
    def test_event_card_adds_its_lost_value(self):
        CARDS[0][2]["curse_value"] = 1
        self.addCleanup(CARDS[0][2].pop, "curse_value")
        self.pick(1)
        self.assertEqual(self.run._curse_ring_value, 3)    # 5 + 1 from the card, then -3 from the option
        updates = [body for name, body in self.fight.events if name == "gs2c_curse_update_value_and_debuff"]
        self.assertEqual([u["curse_value"] for u in updates], [6, 3])
        self.assertTrue(any("event card 3: Lost Value +1 -> 6" in line for line in self.fight.lines()))
        self.pick(1)    # the event is answered already, so nothing more is added
        self.assertEqual(self.run._curse_ring_value, 3)

    # An event option that changes no Lost Value still adds the card's own.
    def test_event_card_value_without_option_change(self):
        CARDS[0][2]["curse_value"] = 1
        self.addCleanup(CARDS[0][2].pop, "curse_value")
        self.pick(4)
        self.assertEqual(self.run._curse_ring_value, 6)

    # The buffs of an option are applied by type: a magic cast on the hero, an ability offer and an ornament or an ornament pool.
    # An ornament that is neither, a type that is not built and an effect of another kind are logged or skipped.
    def test_buffs(self):
        self.pick(2)
        self.assertEqual(self.fight.first("gs2c_call_scene"), {"method": "cast_magic", "pack_args": (4, 4, 77, 1)})
        self.assertEqual((self.run.ability_drops, self.run.ornaments_placed, self.run.ornament_drops), ([8], [(31, "curse_event")], [32]))
        lines = "\n".join(self.fight.lines())
        for text in ("(ADD_MAGIC_LIST) -> cast magic 77 on 1 hero(es)", "(GET_ABILITY) -> ability drop pool 8 offered",
                     "ornament arg 33 is neither an ornament nor a pool", "type=99 not applied (not built yet)"):
            self.assertIn(text, lines)
        self.assertEqual(self.run._curse_ring_value, 5)
        self.assertEqual(self.fight.sent().count("gs2c_curse_update_value_and_debuff"), 0)

    # A cast that fails is logged and not counted, and without known heroes the hero is cast on.
    def test_failing_cast(self):
        self.fight._hero_uuid_to_buddy_id = {}
        with mock.patch.object(SERI, "pack", side_effect=RuntimeError("bad")):
            self.pick(2)
        lines = "\n".join(self.fight.lines())
        self.assertIn("cast_magic(magic=77, hero=4) failed: bad", lines)
        self.assertIn("cast magic 77 on 0 hero(es)", lines)

    # A cost option takes its Light Dust, and a gain option adds what its text says and counts it.
    def test_light_dust(self):
        self.pick(3)
        self.assertEqual(self.run.spent, [30])
        self.assertTrue(any("option_id=102 spent 30 Light Dust -> 0" in line for line in self.fight.lines()))
        self.run._curse_ring_card_events = {3: 90}
        self.pick(4)
        self.assertEqual((self.run.dust, self.run.counts, self.run._curse_run_stats["dust"]), (30, [("get_item:500001", 20)], 24))
        self.assertTrue(any("option_id=103 gained 20 Light Dust -> 30" in line for line in self.fight.lines()))

    # An option that is not found, or a request with no body or a card with no event, is answered as done with nothing changed.
    def test_option_not_found(self):
        self.pick(9)
        self.assertTrue(any("option config not found, ack'd as no-op" in line for line in self.fight.lines()))
        self.assertEqual(self.replies[-1], ("c2gs_select_event_option", {"errcode": 0, "option_effect_list": []}))
        self.assertEqual(self.run._curse_ring_card_events, {3: 0})
        self.run._curse_ring_card_events = {3: 90}
        self.pick(1, body=False)
        self.assertEqual(self.replies[-1][1], {"errcode": 0, "option_effect_list": []})
        self.assertEqual(self.run._curse_ring_card_events, {3: 90})
        self.assertEqual(self.run._curse_ring_value, 5)


# The tests of the answer to a rest option.
class RestOptionTest(unittest.TestCase):
    # Starts a run whose rest card 2 offers options 11 to 16, with nothing explored.
    def setUp(self):
        self.fight = support.RecordingPlayer("acc")
        self.replies = []    # the answers sent
        self.fight.send_reply = lambda name, session_id, body, proto_id: self.replies.append((name, body))
        self.run = Cards(self.fight)
        self.run.card_ids = {2: 2}
        self.state = {"group_id": 6, "step": 1, "options": {11: 1, 12: 1, 13: 1, 14: 1, 15: 1, 16: 1}}    # the rest card's state
        self.run._curse_ring_card_recup = {2: self.state}

    # Makes the request that uses rest option `option_id` with the pick `arg`.
    def use(self, option_id, arg=None, session_id=5):
        body = {"card_index": 2, "recuperation_id": option_id, "arg": arg}
        self.run._on_use_recuperation_func(types.SimpleNamespace(body=body, session_id=session_id, proto_id=6))

    # The rest data pushed again after an option was used.
    UPDATE = {"card_data": {"id": 2, "index": 2, "recuperation_data": {"rest": 2}}}

    # A rest option that lowers the Lost Value counts it, settles the debuffs, spends the option and shows the card again.
    def test_lower_lost_value(self):
        self.use(11)
        self.assertEqual((self.run._curse_ring_value, self.run.counts, self.run.settled, self.state["options"][11]), (3, [("lost_value_deleted", 2)], 1, 0))
        self.assertEqual(self.fight.sent(), ["gs2c_curse_update_value_and_debuff", "gs2c_update_recuperation_data"])
        self.assertEqual(self.fight.first("gs2c_update_recuperation_data"), self.UPDATE)
        self.assertEqual(self.replies, [("c2gs_use_recuperation_func", {"errcode": 0, "reward_ability": [], "reward_item": []})])
        self.assertTrue(any("DEC_CURSE_VALUE amount=2 -> curse_value=3" in line for line in self.fight.lines()))

    # The Study option raises the picked phrase by one grade, up to its maximum, and a bad pick changes nothing.
    def test_study(self):
        self.run._curse_ring_owned_abilities = {20: 2, 21: 1}
        self.use(12, [9])
        self.assertTrue(any("Study arg=[9] not in candidates [20, 21] -- ack'd as no-op" in line for line in self.fight.lines()))
        self.assertEqual((self.state["options"][12], self.run._curse_ring_owned_abilities), (1, {20: 2, 21: 1}))
        self.use(12, [1])
        self.assertEqual((self.run._curse_ring_owned_abilities[20], self.run.phrase_magic, self.state["options"][12]), (3, [(20, 3)], 0))
        self.assertEqual(self.fight.first("gs2c_update_ability_data"), {"ability_data": {"ability_id": 20, "ability_grade": 3}, "update_reason": 2})
        self.assertEqual(self.fight.first("gs2c_update_recuperation_data"), self.UPDATE)
        self.assertTrue(any("STUDY ability=20 grade -> 3 (max 3)" in line for line in self.fight.lines()))
        self.state["options"][12] = 1
        self.use(12, [2])
        self.assertEqual(self.run._curse_ring_owned_abilities[21], 2)

    # The Explore option gives the picked ornament of its offer once, and a pick with no offer changes nothing.
    def test_explore(self):
        self.use(13, [1])
        self.assertTrue(any("Explore arg=[1]: no matching offer or already used, ack as no-op" in line for line in self.fight.lines()))
        self.state["explore"] = {"offer": [31, 32]}
        self.use(13, [2])
        self.assertEqual((self.run.ornaments_placed, self.run.catchups, self.state["options"][13]), ([(32, "curse_ring")], [32], 0))
        self.assertNotIn("explore", self.state)
        self.assertEqual(self.fight.first("gs2c_update_recuperation_data"), self.UPDATE)
        self.assertTrue(any("EXPLORE ornament=32" in line for line in self.fight.lines()))
        self.state["explore"] = {"offer": [31]}
        self.use(13, [1])
        self.assertEqual(self.run.ornaments_placed, [(32, "curse_ring")])

    # The chosen upgrade and the revive and heal options are handed on with the pick, which is None without one.
    def test_chosen_upgrade_and_hero_options(self):
        self.use(14, [7])
        self.use(14)
        self.use(15, [3])
        self.use(15)
        self.assertEqual((self.run.final_preps, self.run.rests), ([7, None], [(5, 3), (5, None)]))

    # An option or card that is not found, or a kind not built, is logged and answered as done.
    def test_not_found_and_not_built(self):
        self.use(99)
        self.run._curse_ring_card_recup = {}
        self.use(11)
        self.assertEqual(sum("option/card state not found, ack'd as no-op" in line for line in self.fight.lines()), 2)
        self.run._curse_ring_card_recup = {2: self.state}
        self.use(16, session_id=None)
        self.assertIn("Type=9 ('Mystery') -- not yet implemented", self.fight.lines()[-1])
        self.assertEqual(len(self.replies), 2)


# The tests of the answer to claiming a task reward.
class TaskRewardTest(unittest.TestCase):
    # Starts a run with accepted tasks 9 and 20 to 25, all waiting for their reward.
    def setUp(self):
        self.fight = support.RecordingPlayer("acc")
        self.replies = []    # the answers sent
        self.fight.send_reply = lambda name, session_id, body, proto_id: self.replies.append((name, body))
        self.run = Cards(self.fight)
        self.run._curse_ring_accepted_tasks = {task: {"state": 3} for task in (9, 20, 21, 22, 23, 24, 25)}
        self.gate = mock.Mock()    # the gate session
        self.fight._gate_session = lambda: self.gate
        patcher = mock.patch.object(self.run, "_curse_ring_check_task_completions")
        self.check = patcher.start()    # the check of the task completions after a claim
        self.addCleanup(patcher.stop)

    # Claims the reward of task `task_id` as session 5 asks.
    def claim(self, task_id, session_id=5):
        self.run._on_get_task_reward(types.SimpleNamespace(body={"task_id": task_id}, session_id=session_id, proto_id=6))

    # A task that is not waiting for its reward, or that is unknown, is answered as done with nothing changed.
    def test_not_waiting(self):
        self.run._curse_ring_accepted_tasks[20]["state"] = 1
        self.claim(20)
        self.claim(99)
        self.assertEqual(self.run._curse_ring_value, 5)
        self.assertEqual(self.replies, [("c2gs_get_task_reward", {"errcode": 0, "is_remove": True})] * 2)
        self.assertEqual(sum("ack'd as no-op" in line for line in self.fight.lines()), 2)
        self.check.assert_not_called()
        self.assertIn(20, self.run._curse_ring_accepted_tasks)

    # A reward that lowers the Lost Value counts it, settles the debuffs and shows the new value.
    def test_lower_lost_value(self):
        self.claim(20)
        self.assertEqual((self.run._curse_ring_value, self.run.counts, self.run.settled), (3, [("lost_value_deleted", 2)], 1))
        self.assertEqual(self.fight.first("gs2c_curse_update_value_and_debuff"),
                         {"curse_value": 3, "curse_debuff_list": [3], "invalid_debuff_indexs": []})
        self.assertNotIn(20, self.run._curse_ring_accepted_tasks)
        self.check.assert_called_once_with()
        self.assertTrue(any("DEC_CURSE amount=2 -> curse_value=3" in line for line in self.fight.lines()))

    # A Light Dust reward adds to the dust held and to the run's count.
    def test_light_dust(self):
        self.claim(21)
        self.assertEqual((self.run.dust_set, self.run._curse_run_stats["dust"]), ([17], 11))
        self.assertTrue(any("Light Dust +7 -> 17" in line for line in self.fight.lines()))

    # A buff reward that drops a phrase offers it, and any other buff is claimed without a grant.
    def test_buff_rewards(self):
        self.claim(22)
        self.assertEqual(self.run.ability_drops, [8])
        self.claim(23)
        self.assertEqual(self.run.ability_drops, [8])
        self.assertTrue(any("phrase offer from pool 8 (buff 1)" in line for line in self.fight.lines()))
        self.assertTrue(any("BUFF 2 is not a phrase-drop buff, claimed without a grant" in line for line in self.fight.lines()))

    # An ornament pool reward offers the pool.
    def test_ornament_pool(self):
        self.claim(24)
        self.assertEqual(self.run.ornament_drops, [32])
        self.assertTrue(any("ornament offer from pool 32" in line for line in self.fight.lines()))

    # An award with no count gives Echoes of Blessings through the gate, and a failing grant is logged.
    def test_echo_of_blessings(self):
        self.claim(25)
        self.gate.tome_run.grant_task_reward.assert_called_once_with(29, 4)
        self.assertTrue(any("GET_AWARD Echo of Blessings x4" in line for line in self.fight.lines()))
        self.run._curse_ring_accepted_tasks[25] = {"state": 3}
        self.gate.tome_run.grant_task_reward.side_effect = RuntimeError("down")
        self.claim(25)
        self.assertTrue(any("item grant failed: down" in line for line in self.fight.lines()))
        self.fight._gate_session = lambda: None
        self.run._curse_ring_accepted_tasks[25] = {"state": 3}
        self.claim(25)
        self.assertEqual(self.gate.tome_run.grant_task_reward.call_count, 2)

    # A reward kind that is not built is claimed without a grant, and without a session nothing is answered.
    def test_unbuilt_reward_and_no_session(self):
        self.claim(9, session_id=None)
        self.assertTrue(any("AwardTpye=1 AwardParam=2 AwardCount=3 -- not yet grantable" in line for line in self.fight.lines()))
        self.assertEqual(self.replies, [])
        self.assertNotIn(9, self.run._curse_ring_accepted_tasks)


if __name__ == "__main__":
    unittest.main()
