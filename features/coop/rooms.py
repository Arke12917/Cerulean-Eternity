# The Joint Operations lobby: rooms, invitations, matchmaking and the start of the war.

from typing import Optional
import itertools
import json
import random
import threading
import time

import account_store
import gamedata
import state_store
from core import directory
from features.coop.data import (
    ACTY_TYPE,
    CHG_AUTOMATCH,
    CHG_DIFFICULTY,
    CHG_PLAYER_STATE,
    CHG_ROLE_ID,
    CONFIG_PATH,
    DIFF_EASY,
    DIFF_HARD,
    EPISODES,
    ERR_BAD_INVITE,
    ERR_BAD_TARGET,
    ERR_NOT_CAPTAIN,
    ERR_NOT_READY,
    ERR_NO_ROOM,
    ERR_ROOM_FULL,
    INVITE_ALL,
    LEAVE_CAPTAIN_KICKOUT,
    MAX_PLAYERS,
    POS_CAPTAIN,
    POS_MEMBER,
    ST_NOT_READY,
    ST_READY,
)
from features.coop import war


# Guards the rooms, the invitations and the queue, which several connections change.
_lock = threading.RLock()


# The counter that gives rooms, invitations and wars their numbers.
_ids = itertools.count(1)


# Room number -> room.
_rooms: dict = {}


# Account -> the number of its room.
_room_of: dict = {}


# Invitation number -> the room, the invited account and the time.
_invites: dict = {}


# Stage -> the accounts that wait for a match on it.
_queue: dict = {}


# Whether the lobby is on for the account: the file lists it, or lists "all".
def enabled_for(account_id: str) -> bool:
    try:
        cfg = gamedata.read_json(CONFIG_PATH)
    except (OSError, ValueError):
        return False
    return bool(cfg.get("all")) or str(account_id) in [str(a) for a in cfg.get("accounts", [])]


# A player in a co-op room.
class Member:
    # Makes the member for `account_id`, who starts not ready and with the first character that the account owns.
    def __init__(self, account_id: str) -> None:
        self.account_id = account_id    # the account of the player
        self.uuid = account_store.get_store().uuid_of(account_id)    # the uuid of the account, which the game needs to be its own player uuid
        self.name = directory.display_name(account_id)    # the name shown in the room
        self.state = ST_NOT_READY    # ST_NOT_READY until the player changes it
        owned = state_store.list_owned_buddy_ids(account_id)
        self.buddy_id = owned[0] if owned else None    # the character the player takes into the war, None when it owns none


# The token that tells the fight server the role of the account: host or guest, with hard added for a hard room.
def _war_token(room: "Room", account_id: str) -> str:
    role = "host" if account_id == room.captain else "guest"
    return role + (":hard" if room.difficulty == DIFF_HARD else "")


# A co-op room and its members.
class Room:
    # Makes the room of the stage `epi_id` and the activity `activity_id` with the member `captain` as its first member.
    def __init__(self, epi_id: int, activity_id: int, auto_match: int, limit_lv: int, captain: Member) -> None:
        self.id = next(_ids)    # the number of the room
        self.epi_id, self.activity_id, self.auto_match, self.limit_lv = epi_id, activity_id, auto_match, limit_lv    # the stage, the activity, auto match and the minimum Seer level
        self.difficulty = DIFF_EASY    # DIFF_EASY until the captain changes it
        self.members = [captain]    # the players in join order
        self.captain = captain.account_id    # the account of the captain


# Sends the push `name` to the account if it is online; gives whether it was sent.
def _push(account_id: str, name: str, body: dict) -> bool:
    s = war.gate_session(account_id)
    if s is None:
        return False
    try:
        s.push(name, body)
        s.log(f"[coop] push {name} -> {account_id}: {json.dumps(body, default=str)[:300]}")
        return True
    except Exception as e:
        s.log(f"[coop] push {name} -> {account_id} failed: {e}")
        return False


# Answers a request, unless it expects no answer.
def _reply(sess, name: str, proto_id: int, session_id: int, body: dict) -> None:
    if session_id is not None:
        sess.send_packet(sess.host.gen_response(name, session_id, body), proto_id)


# The room entry of the member `m` of `room`, with the card of its character when the account is online.
def _player(room: Room, m: Member) -> dict:
    d = {"uuid": m.uuid, "state": m.state, "player_name": m.name, "pos": POS_CAPTAIN if m.account_id == room.captain else POS_MEMBER}
    s = war.gate_session(m.account_id)
    if s is not None and m.buddy_id is not None:
        b = s.roster.card(m.buddy_id)
        if b:
            d["buddy_info"] = b
    return d


# The room in the form the game receives.
def _roominfo(room: Room) -> dict:
    return {"match": 1 if room.auto_match else 0, "playerlist": [_player(room, m) for m in room.members], "epi_id": room.epi_id, "activity_id": room.activity_id}


# The member of `room` with the account `account_id`, or None.
def _member(room, account_id):
    return next((m for m in room.members if m.account_id == account_id), None)


# Sends a push to every member of `room`, except the account `skip`.
def _broadcast(room, name, body: dict, skip=None) -> None:
    for m in list(room.members):
        if m.account_id != skip:
            _push(m.account_id, name, body)


# Takes the account out of the queues and its room, and tells the others.
# An empty room is deleted, and when the captain left the first member that is left becomes the captain.
def _leave(account_id: str, why: str) -> None:
    for lst in _queue.values():
        if account_id in lst:
            lst.remove(account_id)
    rid = _room_of.pop(account_id, None)
    room = _rooms.get(rid)
    if room is None:
        return
    m = _member(room, account_id)
    if m is None:
        return
    room.members.remove(m)
    if not room.members:
        del _rooms[rid]
        return
    _broadcast(room, "gs2c_player_roomdel", {"uuid": m.uuid})
    if room.captain == account_id:
        new = room.members[0]
        room.captain = new.account_id
        _broadcast(room, "gs2c_room_change_capatin", {"new_capatin_uuid": new.uuid, "new_capatin_state": POS_CAPTAIN, "old_capatin_state": POS_MEMBER})
    _fill_from_queue(room)


# The Seer level of the account.
def _seer_level(account_id) -> int:
    from features.seer_level import seer
    return int(seer.load(account_id)["lv"])


# The minimum Seer level that a room may ask for, `value` kept between 1 and the highest level.
def _min_seer_level(value: int) -> int:
    from features.seer_level import seer
    return max(1, min(int(seer.MAX_LEVEL), int(value or 0)))


# Whether the account may join `room` by quick match.
# Auto match must be on, a seat free, the captain online and the account's level enough.
def _may_quick_join(room, account_id) -> bool:
    return (bool(room.auto_match) and len(room.members) < MAX_PLAYERS and _member(room, account_id) is None and war.gate_session(room.captain) is not None
            and _seer_level(account_id) >= room.limit_lv)


# The first open room of the stage `epi_id` that the account may quick join, or None.
def _open_room_for(account_id: str, epi_id: int):
    return next((_rooms[r] for r in sorted(_rooms) if _rooms[r].epi_id == epi_id and _may_quick_join(_rooms[r], account_id)), None)


# Moves the accounts in the queue of the room's stage into the room, while they may join.
def _fill_from_queue(room: Room) -> None:
    for account in list(_queue.get(room.epi_id) or ()):
        if war.gate_session(account) is not None and _may_quick_join(room, account):
            _join(room, account)


# Puts the account into `room`: it leaves its other room, gets the room and the others are told.
def _join(room: Room, account_id: str) -> None:
    m = Member(account_id)
    _leave(account_id, "joined another room")
    room.members.append(m)
    _room_of[account_id] = room.id
    _push(account_id, "gs2c_roominfo", _roominfo(room))
    if room.difficulty != DIFF_EASY:
        _push(account_id, "gs2c_change_room", {"change_key": CHG_DIFFICULTY, "change_val": room.difficulty, "uuid": m.uuid})
    _broadcast(room, "gs2c_player_roomadd", {"playerdata": _player(room, m)}, skip=account_id)


# Tells a client with Joint Operations which stages exist.
def on_login(sess) -> None:
    sess.push("gs2c_online_battle_list", {"online_battle_list": [{"id": e, "customs": False} for e in EPISODES]})
    sess.log(f"[coop] enabled for {sess.account_id}: Joint Operations activity + stage list pushed")


# Records the war of `room` for each member: its partners, its character with weapon and level, and its role.
def _start_war(room: Room) -> None:
    members = list(room.members)
    accts = [m.account_id for m in members]
    war_id = next(_ids)
    for m in members:
        s = war.gate_session(m.account_id)
        b = s.roster.card(m.buddy_id) if (s is not None and m.buddy_id is not None) else None
        b = b or {}
        war.WARS[m.account_id] = {"go": True, "war": war_id, "point": None, "host": m.account_id == room.captain, "host_acct": room.captain, "partners": [a for a in accts if a != m.account_id],
                               "buddy": m.buddy_id, "weapon": int(b.get("weapon") or 0), "level": int(b.get("lv") or 1), "name": m.name,
                               "difficulty": room.difficulty}


# Forgets the war of the account and takes it out of its room and the queues.
def on_logout(account_id: str) -> None:
    war.WARS.pop(account_id, None)
    with _lock:
        if account_id in _room_of or any(account_id in lst for lst in _queue.values()):
            _leave(account_id, "logout")


# One request from a client, with the way to answer it.
class _Call:
    # Keeps the session `sess` that sent the request and the details needed to answer it.
    def __init__(self, sess, proto_name: str, proto_id: int, session_id: int, body: dict) -> None:
        self.sess = sess    # the gate session of the sender
        self.proto_name = proto_name    # the request's protocol name, which its answer shares
        self.proto_id = proto_id    # the request's protocol number
        self.session_id = session_id    # the request's session number, None when it expects no answer
        self.body = body    # the decoded request
        self.account = sess.account_id    # the sender's account

    # Answers the request with `body`.
    def reply(self, body) -> None:
        _reply(self.sess, self.proto_name, self.proto_id, self.session_id, body)

    # Answers the request with the error code `errcode`.
    def fail(self, errcode: int) -> None:
        self.reply({"errcode": errcode})

    # Answers the request with success.
    def ok(self) -> None:
        self.fail(0)


# The room that the sender of `call` is in, or None.
def _room_of_sender(call):
    return _rooms.get(_room_of.get(call.account))


# The member of the room that the request's "uuid" names when the sender, as the captain, may act on it, or None.
def _captain_target(call, room) -> Optional[str]:
    target = account_store.get_store().name_of(call.body.get("uuid"))
    if room is None or room.captain != call.account or target is None or _member(room, target) is None or target == call.account:
        return None
    return target


# Makes a room with the sender as its captain, and fills it from the queue.
def _on_create_room(call) -> None:
    body = call.body
    _leave(call.account, "created a room")
    room = Room(int(body.get("epi_id") or 0), int(body.get("activity_id") or ACTY_TYPE), int(body.get("auto_match") or 0),
                _min_seer_level(body.get("limit_lv")), Member(call.account))
    _rooms[room.id] = room
    _room_of[call.account] = room.id
    call.ok()
    _push(call.account, "gs2c_roominfo", _roominfo(room))
    _fill_from_queue(room)


# Answers with the number of the sender's room, 0 for none.
def _on_get_room_id(call) -> None:
    call.reply({"errcode": 0, "room_id": _room_of.get(call.account, 0)})


# Takes the sender out of its room.
def _on_leave_room(call) -> None:
    _leave(call.account, "left")
    call.ok()


# The accounts that an invitation from the sender of `call` goes to: all online friends, or the one the request names.
def _invite_targets(call) -> list:
    store = account_store.get_store()
    if int(call.body.get("invite_type") or 0) == INVITE_ALL:
        acc = store.try_get(call.account)
        friends = (acc.profile.get("friend_list") or {}) if acc else {}
        return [a for a in (directory.account_by_uuid(u) for u in friends) if a and war.gate_session(a) is not None]
    target = store.name_of(call.body.get("uuid"))
    return [target] if target and war.gate_session(target) is not None else []


# Sends an invitation to the room to each target that is online and not in a room; answers with who was invited.
def _on_invite_player(call):
    room = _room_of_sender(call)
    if room is None:
        return call.fail(ERR_NO_ROOM)
    if len(room.members) >= MAX_PLAYERS:
        return call.reply({"errcode": ERR_ROOM_FULL, "uuidlist": []})
    targets = _invite_targets(call)
    sent = []
    for t in targets:
        if t == call.account or t in _room_of:
            continue
        iid = next(_ids)
        _invites[iid] = {"room_id": room.id, "to": t, "time": time.time()}
        message = {"id": iid, "player_name": _member(room, call.account).name, "room_id": room.id, "epi_id": room.epi_id, "activity_id": room.activity_id}
        if _push(t, "gs2c_invite_message", message):
            sent.append(account_store.get_store().uuid_of(t))
    call.reply({"errcode": 0 if sent or not targets else ERR_BAD_TARGET, "uuidlist": sent})


# Puts the sender into the room of the invitation it accepts, when the invitation is theirs and the room has a seat.
def _on_invite_accept(call):
    inv = _invites.pop(int(call.body.get("id") or 0), None)
    room = _rooms.get(inv["room_id"]) if inv else None
    if inv is None or room is None or inv["to"] != call.account:
        return call.fail(ERR_BAD_INVITE)
    if len(room.members) >= MAX_PLAYERS and _member(room, call.account) is None:
        return call.fail(ERR_ROOM_FULL)
    call.ok()
    _join(room, call.account)


# Applies the room change `key` = `val` that member `m` asked for in `room`; some changes only the captain may make.
def _apply_room_change(call, room, m, key, val) -> None:
    if key == CHG_PLAYER_STATE:
        m.state = val
        _broadcast(room, "gs2c_change_room", {"change_key": key, "change_val": val, "uuid": m.uuid})
    elif key == CHG_ROLE_ID:
        m.buddy_id = val
        m.state = ST_NOT_READY
        b = call.sess.roster.card(val)
        _broadcast(room, "gs2c_room_changebuddy", {"uuid": m.uuid, "buddy_info": b} if b else {"uuid": m.uuid})
        _broadcast(room, "gs2c_change_room", {"change_key": CHG_PLAYER_STATE, "change_val": ST_NOT_READY, "uuid": m.uuid})
    elif key == CHG_AUTOMATCH and call.account == room.captain:
        room.auto_match = val
        _broadcast(room, "gs2c_change_room", {"change_key": key, "change_val": val, "uuid": m.uuid})
        _fill_from_queue(room)
    elif key == CHG_DIFFICULTY and call.account == room.captain and val in (DIFF_EASY, DIFF_HARD):
        room.difficulty = val
        _broadcast(room, "gs2c_change_room", {"change_key": key, "change_val": val, "uuid": m.uuid})
        call.sess.log(f"[coop] room difficulty -> {'hard' if val == DIFF_HARD else 'easy'} (by {call.account})")


# Answers a change of the sender's state in the room, and applies it.
def _on_change_roomstate(call):
    room = _room_of_sender(call)
    m = _member(room, call.account) if room else None
    if m is None:
        return call.fail(ERR_NO_ROOM)
    key, val = int(call.body.get("change_key") or 0), int(call.body.get("change_val") or 0)
    call.ok()
    _apply_room_change(call, room, m, key, val)


# Lets the captain remove another member, who is told that the captain kicked them out.
def _on_kickout_player(call):
    room = _room_of_sender(call)
    target = _captain_target(call, room)
    if target is None:
        return call.fail(ERR_NOT_CAPTAIN)
    call.ok()
    _push(target, "gs2c_system_leaveroom", {"leave_type": LEAVE_CAPTAIN_KICKOUT})
    _leave(target, "kicked")


# Lets the captain hand the room to another member.
def _on_transfer_captain(call):
    room = _room_of_sender(call)
    target = _captain_target(call, room)
    if target is None:
        return call.fail(ERR_NOT_CAPTAIN)
    call.ok()
    room.captain = target
    _broadcast(room, "gs2c_room_change_capatin", {"new_capatin_uuid": call.body.get("uuid"), "new_capatin_state": POS_CAPTAIN, "old_capatin_state": POS_MEMBER})


# Puts the sender into an open room of the stage, or with a player already waiting, or else into the queue.
def _on_join_match(call) -> None:
    account = call.account
    epi = int(call.body.get("epi_id") or 0)
    act = int(call.body.get("activity_id") or ACTY_TYPE)
    _leave(account, "joined the match queue")
    waiting = [a for a in _queue.get(epi, []) if a != account and war.gate_session(a) is not None]
    call.reply({"errcode": 0, "activity_id": act, "epi_id": epi})
    room = _open_room_for(account, epi)
    if room is not None:
        call.sess.log(f"[coop] quick match: {account} (Seer lv {_seer_level(account)}) joins {room.captain}'s open room (minimum {room.limit_lv})")
        _join(room, account)
    elif waiting:
        first = waiting[0]
        _queue[epi].remove(first)
        room = Room(epi, act, 1, 0, Member(first))
        _rooms[room.id] = room
        _room_of[first] = room.id
        _join(room, account)
        _push(first, "gs2c_roominfo", _roominfo(room))
    else:
        _queue.setdefault(epi, []).append(account)


# Takes the sender out of every queue.
def _on_quit_match(call) -> None:
    for lst in _queue.values():
        if call.account in lst:
            lst.remove(call.account)
    call.ok()


# Starts the war for the captain's room once every member is ready: tells each member where to connect, then closes the room.
def _on_joinwar_room(call):
    room = _room_of_sender(call)
    if room is None:
        return call.fail(ERR_NO_ROOM)
    if room.captain != call.account:
        return call.fail(ERR_NOT_CAPTAIN)
    if len(room.members) < 1 or any(m.state != ST_READY for m in room.members):
        call.sess.log(f"[coop] c2gs_joinwar_room refused: not everyone is ready ({[(m.account_id, m.state) for m in room.members]})")
        return call.fail(ERR_NOT_READY)
    seed = random.randint(1, 0x7FFFFFFF)
    call.sess.log(f"[coop] c2gs_joinwar_room (the war start): room epi={room.epi_id} members={[m.account_id for m in room.members]} seed={seed}")
    call.ok()
    for m in list(room.members):
        ms = war.gate_session(m.account_id)
        _push(m.account_id, "gs2c_enterwar_room",
              {"hero_uuid": m.uuid, "random_seed": seed, "fs_addr": ms.fs_addr if ms is not None else "", "fs_token": _war_token(room, m.account_id)})
    _start_war(room)
    for m in list(room.members):
        _room_of.pop(m.account_id, None)
    _rooms.pop(room.id, None)


# The handler of each lobby request, by protocol name.
_HANDLERS = {
    "c2gs_create_room": _on_create_room,
    "c2gs_getroomid": _on_get_room_id,
    "c2gs_leave_room": _on_leave_room,
    "c2gs_invite_player": _on_invite_player,
    "c2gs_invite_accept": _on_invite_accept,
    "c2gs_change_roomstate": _on_change_roomstate,
    "c2gs_kickout_player": _on_kickout_player,
    "c2gs_room_transfer_capatin": _on_transfer_captain,
    "c2gs_join_match": _on_join_match,
    "c2gs_quit_match": _on_quit_match,
    "c2gs_joinwar_room": _on_joinwar_room,
}


# Answers a lobby request; a request that has no handler here is answered with success.
def handle(sess, proto_name, proto_id, session_id, body) -> None:
    sess.log(f"[coop] {proto_name} from {sess.account_id}: {json.dumps(body, default=str)}")
    call = _Call(sess, proto_name, proto_id, session_id, body)
    with _lock:
        _HANDLERS.get(proto_name, _Call.ok)(call)
