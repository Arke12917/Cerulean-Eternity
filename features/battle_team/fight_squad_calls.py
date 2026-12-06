# The scene calls that change the squad: heroes leaving or joining, the controlled hero and the God skill.

from core import seri
from core.scene_router import SceneCall


# The squad scene call behaviour of the door scene calls.
class SquadCalls:
    # Scene call hero_go_out: a hero of a chapter 1, chapter 3, story chapter or side story squad leaves, rejoins or joins in the given slot.
    def _scene_hero_go_out(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "hero_go_out" and (self._fight._ch3_node_id or getattr(self._fight.stage_machine._ss_machine(), "sub_hero", None) is not None
                                        or self._fight.squad._sub_hero_cfg() is not None):
            try:
                _dec = seri.unpack(body.get("pack_args", ""))
                _slot = (int(_dec[0]) if len(_dec) > 0 and _dec[0] is not None
                         else None)
                _flag = bool(_dec[1]) if len(_dec) > 1 else None
            except Exception as e:
                self._fight.log(f"[fs] hero_go_out pack_args decode failed: {e}")
                _slot, _flag = None, None
            if _slot is None:
                self._fight.log("[fs] hero_go_out: no usable slot -- ignored")
            elif not self._fight._ch3_node_id and not _flag:
                self._fight.squad._push_team_hero_leave(_slot)
            elif not self._fight._ch3_node_id and _slot in self._fight._left_slots:
                self._fight.squad._push_team_hero_rejoin(_slot)
            elif _slot in self._fight._ch3_sub_hero_joined:
                self._fight.log(f"[fs] hero_go_out(slot={_slot}, flag={_flag}) -- "
                         f"already joined this session, not acting (no "
                         f"remove/leave implementation yet)")
            else:
                try:
                    self._fight.squad._push_ch3_sub_hero_join(_slot)
                except Exception as e:
                    self._fight.log(f"[fs] _push_ch3_sub_hero_join failed: {e}")

    # Scene call change_appoint_char: swaps the controlled hero for the one the scene names.
    def _scene_change_appoint_char(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "change_appoint_char":
            try:
                _dec = seri.unpack(body.get("pack_args", ""))
                _hid = _dec[0] if _dec else None
            except Exception as e:
                self._fight.log(f"[fs] change_appoint_char pack_args decode failed: {e}")
                _hid = None
            if _hid is None:
                self._fight.log("[fs] change_appoint_char: no hero_id -- ignored")
            else:
                try:
                    self._fight.squad._push_appoint_char(_hid)
                except Exception as e:
                    self._fight.log(f"[fs] _push_appoint_char failed: {e}")

    # Scene call enable_god_skill: turns the God skill on or off in the scene.
    def _scene_enable_god_skill(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "enable_god_skill":
            try:
                decoded_args = seri.unpack(body.get("pack_args", ""))
                self._fight.log(f"[fs] enable_god_skill REAL pack_args decoded: {decoded_args}")
                is_enable = decoded_args[0] if decoded_args else None
                self._fight.squad._push_enable_god_skill(bool(is_enable))
            except Exception as e:
                self._fight.log(f"[fs] enable_god_skill pack_args decode failed: {e}")

    # Scene call set_god_skill_level: sets the God skill's level in the scene, and remembers the highest level reached.
    def _scene_set_god_skill_level(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "set_god_skill_level":
            try:
                decoded_args = seri.unpack(body.get("pack_args", ""))
                self._fight.log(f"[fs] set_god_skill_level REAL pack_args decoded: {decoded_args}")
                level = decoded_args[0] if decoded_args else None
                if isinstance(level, (int, float)):
                    _sgid = getattr(self._fight.stage_machine._ss_machine(), "god_skill_id", None)
                    self._fight.squad._push_scene_skill((_sgid() if _sgid else None) or 3001039, int(level))
                    self._fight._known_god_skill_level = max(
                        self._fight._known_god_skill_level, int(level))
                else:
                    self._fight.log(f"[fs] set_god_skill_level decoded pack_args has no usable "
                             f"level: {decoded_args}")
            except Exception as e:
                self._fight.log(f"[fs] set_god_skill_level pack_args decode failed: {e}")
