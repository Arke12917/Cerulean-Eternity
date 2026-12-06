# The stage chests of a fight: opening one grants its awards and updates the scene and the codex.

from features.fight_rooms import data as fight_rooms
import state_store
from core import seri
from core.router import Request


# The stage chest behaviour of the scene state.
class EpisodeBoxes:
    # Tells the scene whether the stage chest `chest_id` can be opened (`is_can_open`).
    def _push_episode_box_state(self, chest_id, is_can_open) -> None:
        try:
            _st = (self._fight.BATTLE_EPISODE_BOX_STATE_OPEN_INTERACTIVE
                   if is_can_open else 1)
            body = {"id": int(chest_id), "status": _st}
            self._fight.push("gs2c_call_scene", {
                "method": "update_episode_box_status",
                "pack_args": seri.pack(body)})
            self._fight.log(f"[fs] pushed gs2c_call_scene update_episode_box_status "
                     f"(id={chest_id}, is_can_open={is_can_open}, status={_st})")
        except Exception as e:
            self._fight.log(f"[fs] push episode_box_state (id={chest_id}) failed: {e}")

    # Gives the account the awards of chest `chest_id`: through the gate session, or else straight into the account.
    def _grant_chest_awards(self, chest_id: int) -> None:
        items = [(int(a["id"]), int(a["count"])) for a in (fight_rooms.CHEST_AWARDS.get(int(chest_id)) or []) if int(a["count"]) > 0]
        if not items:
            return
        gs = self._fight._gate_session()
        if gs is not None:
            gs.fight_link.grant_chest(chest_id, items)
            return
        self._fight.log(f"[fs] WARNING no live gate session for chest {chest_id}; granting {items} through state_store")
        for item_id, count in items:
            if item_id <= 999:
                state_store.add_res_amount(self._fight.account_id, item_id, count)
            else:
                state_store.add_bag_item(self._fight.account_id, item_id, count)

    # Tells the scene that chest `chest_id` is opened, with its `award_list`.
    def _push_update_episode_box_status(self, chest_id: int, award_list=None) -> None:
        try:
            body = {"id": chest_id, "status": self._fight.BATTLE_EPISODE_BOX_STATE_ALREADY_INTERACTIVE}
            pack_args = seri.pack(body, award_list)
            self._fight.push("gs2c_call_scene", {
                "method": "update_episode_box_status",
                "pack_args": pack_args,
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene update_episode_box_status "
                     f"(id={chest_id}, status=ALREADY_INTERACTIVE, award_list={award_list})")
        except Exception as e:
            self._fight.log(f"[fs] push update_episode_box_status failed: {e}")

    # Answers the player opening a stage chest: the first opening grants its awards and tells the gate for the achievement.
    # The codex is updated at once and the scene is told the chest is opened.
    def _on_battle_episode_box(self, request: Request) -> None:
        proto_name = request.name
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        if session_id is not None:
            self._fight.send_reply(proto_name, session_id, {"errcode": 0}, proto_id)
        chest_id = body.get("id")
        self._fight.log(f"[fs] c2gs_battle_episode_box id={chest_id}")
        if chest_id is not None:
            if self._fight.account_id:
                _first_open = chest_id not in set(state_store.get_opened_box_ids(self._fight.account_id))
                state_store.mark_box_opened(self._fight.account_id, chest_id)
                if _first_open:
                    self._grant_chest_awards(chest_id)
                    try:
                        _gs = self._fight._gate_session()
                        if _gs is not None:
                            _gs.achievements.push_progress({1143})
                    except Exception as e:
                        self._fight.log(f"[fs] stage treasure achievement push failed: {e}")
                try:
                    self._fight.push("gs2c_episode_box_data", {"box_id": int(chest_id), "is_building": False})
                    self._fight.log(f"[fs] pushed gs2c_episode_box_data "
                             f"(box_id={chest_id}) -- live codex update")
                except Exception as _e:
                    self._fight.log(f"[fs] push gs2c_episode_box_data failed: {_e}")
            award_list = fight_rooms.CHEST_AWARDS.get(chest_id)
            self._push_update_episode_box_status(chest_id, award_list)
        return
