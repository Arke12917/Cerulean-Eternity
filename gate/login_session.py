# The game server session's login: admitting the account, the encrypted answer, and filling every screen.
# A mix-in of gated.Session, whose connection and features it uses.

from typing import Optional
import account_registry
import settings
import skynet_crypt as crypt
import state_store
from core import daily_reset
import clock
from features.new_player_intro import prologue
from features.cut_grass import gate as cut_grass_gate
from features.event_menu import gate as event_menu_gate
from features.login import admission, grants, rules as login_rules
from features.roster import starters
from features.coop import data as coop_data
from features.coop import rooms as coop_rooms

# Whether the role info is also sent straight after login, which server.py's --push-roleinfo turns on for diagnosis.
PUSH_ROLEINFO = False


# Logging a connection in.
class LoginSession:
    # Refuses a login with an error code and closes the connection.
    def _refuse_login(self, session_id: int, errcode: int) -> None:
        packed = self.host.gen_response("c2gs_login", session_id, login_rules.refusal(errcode, self.addr[0]))
        self.send_packet(packed, login_rules.LOGIN_PROTO_ID, plain=True)
        try:
            self.conn.close()
        except Exception:
            pass

    # A new login of an account ends its other connections: the newest login wins.
    def _replace_other_logins(self, account_id: str) -> None:
        existing = account_registry.REGISTRY.get(account_id)
        if existing is None:
            return
        for other in (existing.gate_session, existing.fight_session):
            if other is not None and other is not self:
                other._rec_kick(f"replaced by a new login of {account_id!r} from {self.addr}")

    # Checks the login and opens the account. Returns (account name, account, whether it is new), or None once refused.
    def _admit(self, session_id: int, body: dict) -> Optional[tuple]:
        account_id = body.get("account_id", "guest")
        address, unlimited = self.addr[0], settings.UNLIMITED_ADDRESSES
        error = (admission.check_res_version(settings.RES_VERSION_STAMPS, body, self.log)
                 or admission.check_lockout(account_id, address, unlimited, self.log)
                 or admission.check_name(account_id, self.log)
                 or admission.check_address_accounts(account_id, address, unlimited, self.log)
                 or admission.check_new_account_confirmed(account_id, body, self.log)
                 or admission.check_password(account_id, body.get("token"), self.log))
        admission.note_login_result(account_id, address, unlimited, error)
        if not error:
            self._replace_other_logins(account_id)
            error = admission.check_room(account_id, account_registry.REGISTRY.count_gate_online(), self.log)
        account, new = None, False
        if not error:
            error, account, new = admission.open_account(account_id, self.log)
            if new:
                admission.note_new_account(account_id, address, unlimited)
        if error:
            self._refuse_login(session_id, error)
            return None
        return account_id, account, new

    # Takes up the opened account: the intro for new ones, the game build, starting characters and the last squad.
    def _take_account(self, account_id: str, account, new: bool, body) -> None:
        self.account_acquired = True
        self.account_id = account_id
        if new and prologue.arm_new_account(account_id):
            self.log(f"[gate] new account {account_id!r}: it will play the prologue (gate/intro_config.json)")
        account_registry.REGISTRY.register_gate(account_id, self)
        account_registry.LEAKED_NPCS.pop(account_id, None)    # a new login starts without the last run's NPCs
        self.client_channel = login_rules.client_channel(body.get("client_version", ""),
                                                         body.get("package_name", ""))
        self.log(f"[gate] login from account_id={account_id} dh={body.get('client_dh_key')} "
                 f"client_channel={self.client_channel} package_name={body.get('package_name', '')!r} "
                 f"client_version={body.get('client_version', '')!r} "
                 f"app_version={body.get('app_version', '')!r} channel={body.get('channel', '')!r} res_version={body.get('res_version', '')!r} "
                 f"platform={body.get('platform', '')!r}")
        starters.give_starters(account_id)
        starters.give_backported(account_id)
        try:
            self.run_state.last_team = state_store.load_profile(account_id).get("last_fight_team")
        except Exception:
            self.run_state.last_team = None
        self.uuid = account.uuid

    # Answers the login unencrypted, then turns on encryption with the key agreed with the game, if it sent one.
    def _answer_login(self, session_id: int, client_key: Optional[str]) -> None:
        response = {"errcode": 0, "uuid": self.uuid,
                    "server_dh_key": crypt.base64encode(crypt.dhexchange(self.server_key)),
                    "recover_session": self._rec_allocate(), "is_new_role": True, "ip": self.addr[0],
                    "daily_reset_hour": daily_reset.RESET_HOUR}
        packed = self.host.gen_response("c2gs_login", session_id, response)
        self.log(f"[gate] login resp packed ({len(packed)}B): {packed.hex()}")
        self.send_packet(packed, login_rules.LOGIN_PROTO_ID, plain=True)
        if not client_key:
            self.log("[gate] WARNING: no client_dh_key; staying Plain")
            return
        secret = crypt.dhsecret(crypt.base64decode(client_key), self.server_key)
        key = crypt.make_rc4_key(secret)
        self.rc4_w = crypt.RC4(key)    # to the game
        self.rc4_r = crypt.RC4(key)    # from the game
        self.log(f"[gate] login OK uuid={self.uuid} secret={secret.hex()} rc4 keyed")

    # The login message.
    def handle_login(self, session_id: int, body) -> None:
        admitted = self._admit(session_id, body)
        if admitted is None:
            return
        self._take_account(*admitted, body)
        self._answer_login(session_id, body.get("client_dh_key"))
        self.logged_in = True
        try:
            state_store.update_profile(self.account_id, last_login_time=int(clock.time()))
        except Exception as error:
            self.log(f"[gate] last_login_time persist failed: {error}")
        if PUSH_ROLEINFO:
            self._push_initial_state()

    # With the diagnostic switch on, the role info straight after login.
    def _push_initial_state(self) -> None:
        if "gs2c_role_base_info" in self.sp.proto_by_name:
            self.seer_level.push_role_info()

    # Today's birthday mail and expired cards go in before the mail list; the notice goes after it.
    def _push_login_mail(self) -> None:
        birthday = self.mail.send_birthday_if_due()
        self.shop.mail_expired_cards()
        self.mail.push_list()
        if birthday is not None:
            self.mail.push_birthday_notice()

    # What a new day changes on screen, while connected.
    def _on_new_day(self) -> None:
        self.buildings.push_list()
        self.support.push_pool()
        self.mail.announce_birthday_today()
        for sent in self.shop.mail_expired_cards():
            self.mail.announce(sent)

    # Every screen filled when the game asks after logging in, in the order the game must receive them.
    def _login_steps(self) -> list:
        give_gifts = lambda: grants.give_pending(self, self.inventory.push_currencies)
        open_modes = lambda: event_menu_gate.push_open_modes(
            self, lambda: coop_rooms.enabled_for(self.account_id),
            {"acty_type": coop_data.ACTY_TYPE, "acty_id": coop_data.ACTY_ID}, lambda: coop_rooms.on_login(self))
        return [
            # The player, their cards, bag and currencies
            self.player_card.push_player_info, self.world_chat.push_status, self.seer_level.push_role_info,
            self.client_data.push_settings, self.player_card.push_shown_characters,
            self.player_card.push_business_cards, self.inventory.push_bag, self.inventory.push_avatars,
            self.exchange.push_shop_list, give_gifts, self.tome_rings.recover_keys, self.inventory.push_currencies,
            self.marks.push_list, self.battle_pass.push_pass, self.retrieval.push_banners,
            self.new_player.push_phases, self.new_player.push_claimed_phases, self.tasks.push_list,
            # The story, the Archive and mail (the opening stages of chapters 2 and 3 are settled first, so their pictures are in the lists below)
            self.story_nodes.settle_openings, self.chapter_lists.push_chapters, self.chapter_lists.push_nodes, self.chapter_lists.push_opened_boxes,
            self.archive.push_collections, self.archive.push_glossary, self.archive.push_album,
            self.wardrobe.push_pictures, self.archive.push_weapon_pages, self.archive.push_puzzle_pages,
            self.archive.push_enemy_pages,
            self.archive.push_story_recaps, self.archive.push_character_news, self.archive.push_voices,
            self.archive.push_guides, self.journey_events.push_list, self._push_login_mail,
            self.inventory.push_currencies,
            # Squads, characters, shops and events
            self.squads.push_formations, self.squads.push_mode_teams, self.wardrobe.push_character_outfits,
            self.wardrobe.push_backgrounds, self.wardrobe.push_hub_character, self.seer_level.push_open_systems,
            self.roster.push_characters, self.roster.push_weapons, self.wardrobe.push_weapon_skins,
            lambda: event_menu_gate.push_activities(self), self.privilege.push_status, self.intro.push_info,
            self.shop.push_gift_list, self.shop.push_recharge_state, self.story_rewards.push_list,
            self.level_rewards.push_list, self.outfit_trial.push_all, self.character_trial.push_list,
            self.minesweeper.push_info, self.shooting.push_board, self.fishing.push_stages, self.stellar.push_data,
            self.barbecue.push_stall, self.forsaken.push_all, self.ponder.push_maze, self.buildings.push_list,
            self.reset_watch.start, self.buildings.push_clue_list, self.exchange.push_remaining,
            self.daily.push_seven_day_event, self.daily.push_sign_in, self.daily.push_notices,
            self.vulcans_grace.push_info, self.kitten_escape.push_stages, self.typewriter.push_login,
            self.materials.push_list, lambda: cut_grass_gate.push_stages(self),
            # Runs to resume and the game modes
            self.brute_force.push_list, self.brute_force.restore_run, self.tome_run.restore_floor,
            self.resume.restore, open_modes, self.tome_course.push_chapters, self.tome_course.push_album,
            self.tome_rings.push_list, self.tome_saves.push_all, self.tutorial.push_list, self.bosses.push_list,
            self.librarian.push_list, self.trial_of_prophecy.push_list, self.experience_tasks.push_list,
            self.seer_level.push_journeys, self.support.push_pool, self.multiverse.push_all,
            self.client_data.push_login_windows,
        ]
