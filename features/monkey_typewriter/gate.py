# The Monkey Typewriter on the game server: runs the typewriter, sells upgrades and sends the screen and tasks.

from typing import Callable, NamedTuple

import clock
import state_store
from core import event_tasks
from core.confirm import OK
from core.connection import Connection
from core.router import Handler, Request, Router
from features.monkey_typewriter import rules


# What the typewriter uses of other features.
class TypewriterServices(NamedTuple):
    push_task_list: Callable       # resends the task list, which holds the typewriter tasks
    push_resources: Callable       # resends currency amounts
    push_item_counts: Callable     # resends the counts of some items, by id
    push_resource: Callable        # resends one currency by item id


# One player's typewriter.
class MonkeyTypewriter:
    # `player` is the connection; `services` is what the typewriter needs from tasks and inventory.
    def __init__(self, player: Connection, services: TypewriterServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # the parts of other features the typewriter uses

    # Tells `router` which messages are the typewriter's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_monkey_typewriter_parse_question", self._checked(self._start_question))
        router.add("c2gs_monkey_typewriter_next_collect_notice", self._checked(self._collect))
        router.add("c2gs_monkey_typewriter_add_font", self._checked(self._click))
        router.add("c2gs_monkey_typewriter_click_typewriter", self._checked(self._cool))
        router.add("c2gs_monkey_typewriter_upgrade", self._checked(self._upgrade))
        router.add("c2gs_monkey_typewriter_get_question_award", self._checked(self._finish_question))

    # The account's task list entries for the typewriter, up to date but without saving.
    def task_entries(self) -> list:
        if not rules.CONFIG or not self._player.account_id:
            return []
        state = self._load()
        rules.tick(state, int(clock.time()))
        return rules.task_entries(state, state_store.get_monkey_typer_tasks_claimed(self._player.account_id))

    # Claims typewriter tasks among `task_ids`; returns ({item id: total}, claimed ids).
    def claim_tasks(self, task_ids: list) -> tuple[dict, list]:
        account_id = self._player.account_id
        if not account_id or not rules.CONFIG:
            return {}, []
        return rules.claim_tasks(account_id, task_ids, int(clock.time()),
                                 lambda item_id, count: event_tasks.add_to_account(state_store, account_id, item_id, count))

    # Sends the upgrades and the current question, at login and after changes. An error is only logged.
    def push_screen(self) -> None:
        if not rules.CONFIG or not self._player.account_id:
            return
        try:
            state = rules.tick(self._load(), int(clock.time()))
            self._save(state)
            questions = []
            if state["question_id"] is not None and state["question_state"] is not None:
                questions.append({"question_id": state["question_id"], "state": rules.STATE_NUMBERS[state["question_state"]]})
            upgrades = [{"type": int(upgrade_type), "level": level} for upgrade_type, level in state["upgrades"].items()]
            self._player.push("gs2c_monkey_typewriter_info", {"activity_id": rules.CONFIG["activity_id"],
                                                              "upgrade_infos": upgrades, "question_states": questions})
            self._player.log(f"[gate] pushed gs2c_monkey_typewriter_info question_id={state['question_id']} "
                             f"state={state['question_state']}")
        except Exception as error:
            self._player.log(f"[gate] push monkey_typewriter_info failed: {error}")

    # Sends the typewriter at login: the screen, then the word count and running minutes of a question being typed.
    # The game forgets both when it is told the screen, and only learns them again when the player opens the typewriter.
    # Without the count the "overheated" red dot is wrong until then.
    def push_login(self) -> None:
        self.push_screen()
        if not rules.CONFIG or not self._player.account_id:
            return
        try:
            now = int(clock.time())
            state = rules.tick(self._load(), now)
        except Exception as error:
            self._player.log(f"[gate] monkey_typewriter word count at login failed: {error}")
            return
        if state["question_state"] == rules.PARSING:
            self.push_word_count(state, now)

    # Sends the word count and running minutes.
    def push_word_count(self, state: dict, now: int) -> None:
        try:
            self._player.push("gs2c_monkey_typewriter_font_count_notice", {
                "activity_id": rules.CONFIG["activity_id"], "font_count": int(state["banked_font"]),
                "hot_count": rules.minutes_running(state, now)})
        except Exception as error:
            self._player.log(f"[gate] push monkey_typewriter_font_count_notice failed: {error}")

    # Client messages. Each runs through _checked: a refused one gets no answer.

    # Starts (or resumes) typing a question.
    def _start_question(self, request: Request) -> None:
        question_id = request.body.get("question_id")
        if question_id not in rules.QUESTIONS:
            self._player.log(f"[gate] monkey_typewriter_parse_question REFUSED: unknown question_id={question_id}")
            return
        now = int(clock.time())
        state = rules.tick(self._load(), now)
        allowed, running = rules.can_start(state, question_id)
        if not allowed:
            self._player.log(f"[gate] monkey_typewriter_parse_question REFUSED: question_id={question_id} "
                             f"cur={state['question_id']}/{state['question_state']}")
            return
        if not running:
            rules.start_question(state, question_id, now)
        self._save(state)
        self._player.reply(request, {"errcode": OK})
        self.push_screen()
        self._player.log(f"[gate] c2gs_monkey_typewriter_parse_question started question_id={question_id}")

    # The game's periodic check, answered with the words and running minutes.
    # Sends the screen if the question just finished, and the tasks if the whole-word total changed.
    def _collect(self, request: Request) -> None:
        now = int(clock.time())
        state = self._load()
        was_typing, words_before = state["question_state"] == rules.PARSING, state["lifetime_words"]
        rules.tick(state, now)
        self._save(state)
        self._player.reply(request, {"errcode": OK, "font_count": int(state["banked_font"]),
                                     "hot_count": rules.minutes_running(state, now)})
        if was_typing and state["question_state"] == rules.COMPLETE:
            self.push_screen()
        if int(state["lifetime_words"]) != int(words_before):
            self._services.push_task_list()

    # A click that types words.
    def _click(self, request: Request) -> None:
        state = rules.tick(self._load(), int(clock.time()))
        added, finished = rules.type_by_click(state)
        self._save(state)
        self._player.reply(request, {"errcode": OK, "font_count": int(state["banked_font"])})
        if finished:
            self.push_screen()
        if added:
            self._services.push_task_list()

    # A click on the typewriter that cools it, so it can run again.
    def _cool(self, request: Request) -> None:
        now = int(clock.time())
        state = rules.tick(self._load(), now)
        state["overheat_start_time"] = now
        self._save(state)
        self._player.reply(request, {"errcode": OK})

    # Buys the next level of an upgrade with the event's coins. Words typed so far are counted at the old level first.
    def _upgrade(self, request: Request) -> None:
        upgrade_type = request.body.get("upgrade_type")
        if str(upgrade_type) not in rules.CONFIG.get("upgrades", {}):
            self._player.log(f"[gate] monkey_typewriter_upgrade REFUSED: unknown upgrade_type={upgrade_type}")
            return
        state = self._load()
        level = state["upgrades"].get(str(upgrade_type), rules.FIRST_LEVEL)
        levels = rules.CONFIG["upgrades"][str(upgrade_type)]
        if level >= len(levels):
            self._player.log(f"[gate] monkey_typewriter_upgrade REFUSED: upgrade_type={upgrade_type} already maxed")
            return
        cost, coin = levels[level]["cost"], rules.CONFIG["coin_item_id"]
        coins = state_store.get_res_amounts(self._player.account_id).get(coin, 0)
        if coins < cost:
            self._player.log(f"[gate] monkey_typewriter_upgrade REFUSED: need {cost} coin, has {coins}")
            return
        state_store.add_res_amount(self._player.account_id, coin, -cost)
        rules.tick(state, int(clock.time()))
        state["upgrades"][str(upgrade_type)] = level + 1
        self._save(state)
        self._player.reply(request, {"errcode": OK, "level": level + 1})
        self._services.push_resources()
        self._services.push_item_counts([coin])
        self._services.push_resource(coin)
        self.push_screen()
        self._player.log(f"[gate] c2gs_monkey_typewriter_upgrade type={upgrade_type} -> level {level + 1} (cost {cost} coin)")

    # Acknowledges a finished question, which lets the next one start; its reward is a task claimed separately.
    def _finish_question(self, request: Request) -> None:
        question_id = request.body.get("question_id")
        state = rules.tick(self._load(), int(clock.time()))
        if state["question_id"] != question_id or state["question_state"] != rules.COMPLETE:
            self._player.log(f"[gate] monkey_typewriter_get_question_award REFUSED: question_id={question_id} "
                             f"cur={state['question_id']}/{state['question_state']}")
            return
        state["question_state"] = rules.GAINED_AWARD
        self._save(state)
        self._player.reply(request, {"errcode": OK})
        self._services.push_task_list()
        self.push_screen()
        self._player.log(f"[gate] c2gs_monkey_typewriter_get_question_award question_id={question_id} acknowledged")

    # Helpers

    # A handler that runs `action` only with the event loaded and a logged-in player; failures are only logged.
    def _checked(self, action: Callable[[Request], None]) -> Handler:
        # Runs the action for one `request`.
        def handle(request: Request) -> None:
            try:
                if rules.CONFIG and self._player.account_id:
                    action(request)
            except Exception as error:
                self._player.log(f"[gate] {request.name} failed: {error}")

        return handle

    # The saved typewriter.
    def _load(self) -> dict:
        return state_store.get_monkey_typer_state(self._player.account_id, rules.CONFIG["activity_id"])

    # Saves the typewriter.
    def _save(self, state: dict) -> None:
        state_store.save_monkey_typer_state(self._player.account_id, rules.CONFIG["activity_id"], **state)
