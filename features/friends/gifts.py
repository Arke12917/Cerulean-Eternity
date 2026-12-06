# Daily friendship gifts: sending one pays the sender Mutual Aid Points, and the friend gets one to claim back.

import clock
import state_store
from core import directory
from features.friends import relations

# The game's gift rules (its system_commcfg and award tables):
PER_FRIEND_PER_DAY = 1    # gifts to the same friend per day (SendPlayerRewardLimit)
SENT_PER_DAY = 15         # gifts sent per day
PAID_PER_DAY = 15         # claimed gifts that pay per day (GetPresentRewardLimit)
REWARD_ITEM = 30          # Mutual Aid Points
REWARD_COUNT = 10         # points per gift (award group 31001)


# The day gift limits count in, as a number like 20261128, in the server computer's local time.
def _today() -> int:
    return int(clock.strftime("%Y%m%d", clock.localtime(clock.time())))


# The saved gift record for today: a new day clears what was sent but keeps the gifts waiting to be claimed.
# `saved` is the account's record; `empty` is used when it has none.
def _for_today(saved: dict, empty: dict) -> dict:
    record = saved or empty
    if record.get("day") != _today():
        record = {"day": _today(), "sent": {}, "can_receive": list(record.get("can_receive") or [])}
    return record


# (ids of friends whose gift can be claimed, {friend id: gifts sent today}, total sent today).
def status(me: str) -> tuple[list, dict, int]:
    with state_store._lock:
        data = state_store._load_profiles()
        record = _for_today(data.setdefault(me, {}).get("friend_presents"), {})
    sent = {int(uuid): int(count) for uuid, count in (record.get("sent") or {}).items()}
    return [int(uuid) for uuid in record.get("can_receive") or []], sent, sum(sent.values())


# Sends today's gift to a friend. Returns (error number, whether the sender is paid).
def send(me: str, target) -> tuple[int, bool]:
    if target is None or str(directory.uuid_of(target)) not in (state_store.load_profile(me).get("friend_list") or {}):
        return relations.REFUSED, False
    their_key, my_uuid = str(directory.uuid_of(target)), directory.uuid_of(me)
    with state_store._lock:
        data = state_store._load_profiles()
        mine = data.setdefault(me, {})
        record = _for_today(mine.get("friend_presents"), {})
        sent = record.setdefault("sent", {})
        if int(sent.get(their_key, 0)) >= PER_FRIEND_PER_DAY or sum(int(count) for count in sent.values()) >= SENT_PER_DAY:
            return relations.REFUSED, False
        sent[their_key] = int(sent.get(their_key, 0)) + 1
        mine["friend_presents"] = record
        theirs = data.setdefault(target, {})
        their_record = theirs.get("friend_presents") or {"day": _today(), "sent": {}, "can_receive": []}
        waiting = [int(uuid) for uuid in their_record.get("can_receive") or []]
        if my_uuid not in waiting:
            waiting.append(my_uuid)
        their_record["can_receive"] = waiting
        theirs["friend_presents"] = their_record
        state_store._save_profiles(data)
    return relations.OK, True


# Takes the gift from `from_uuid`. Returns (error number, whether it pays: it was waiting and today's limit allows).
def claim(me: str, from_uuid: int) -> tuple[int, bool]:
    with state_store._lock:
        data = state_store._load_profiles()
        mine = data.setdefault(me, {})
        record = _for_today(mine.get("friend_presents"), {"day": _today(), "sent": {}, "can_receive": []})
        waiting = [int(uuid) for uuid in record.get("can_receive") or []]
        was_waiting = int(from_uuid) in waiting
        record["can_receive"] = [uuid for uuid in waiting if uuid != int(from_uuid)]
        paid = was_waiting and int(record.get("received") or 0) < PAID_PER_DAY
        if paid:
            record["received"] = int(record.get("received") or 0) + 1
        mine["friend_presents"] = record
        state_store._save_profiles(data)
    return relations.OK, paid
