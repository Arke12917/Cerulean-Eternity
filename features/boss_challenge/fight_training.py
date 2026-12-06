# The training room of a fight: the damage meter the scene shows and the markers that refill the heroes.

from typing import TYPE_CHECKING
import time

from core import seri
from features.boss_challenge import data as boss_data

if TYPE_CHECKING:
    from fighted import Session as FightSession


# The training room behaviour of one fight connection.
class TrainingRoom:
    # `fight` is the fight session whose training room this is.
    def __init__(self, fight: "FightSession") -> None:
        self._fight = fight    # the fight session this belongs to

    # Handles a training room fill marker `key`: the combo meter is filled to its maximum, or else the heroes' ultimates are.
    def _train_fill(self, key) -> None:
        if key == self._fight._TRAIN_FILL_COMBO_VAR:
            self._fight.log("[fs] training room: fill marker -> combo meter to max")
            self._fight.combat._rig_push_combo_energy()
            return
        heroes = [u for u in (list(self._fight._hero_uuid_to_buddy_id.keys()) or ([self._fight.hero_uuid] if self._fight.hero_uuid else []))
                  if not (u in self._fight._died_hero_uuids and u not in self._fight._revived_hero_uuids)]
        for uuid in heroes:
            self._fight.push("gs2c_call_scene", {
                "method": "cast_magic", "pack_args": seri.pack(int(uuid), int(uuid), self._fight._TRAIN_FILL_ULT_MAGIC, 1)})
        self._fight.log(f"[fs] training room: fill marker -> ultimate to max on heroes {sorted(heroes)}")

    # Whether the stage the fight is on is a training room.
    def _is_training_fight(self) -> bool:
        info = boss_data.STAGES.get(self._fight.current_point_id)
        return bool(info and info.get("training"))

    # Starts the damage meter again, and shows the empty meter at once in a training room.
    def _train_reset(self) -> None:
        self._fight._train = self._train_new(True)
        if self._is_training_fight():
            self._train_flush(force=True)

    # A fresh damage meter: nothing dealt, by hero or element, started when the first damage lands; `dirty` says it must be sent.
    @staticmethod
    def _train_new(dirty: bool) -> dict:
        return {"by": {}, "elem": {}, "total": 0.0, "dirty": dirty, "last": 0.0, "anom_logged": 0, "t0": None}

    # Counts the damage `delta` that `atk` dealt, by hero and by `element` if given; only a training room keeps the meter.
    def _train_add(self, atk: int, delta: float, element=None) -> None:
        if not self._is_training_fight():
            return
        t = self._fight._train
        if t["t0"] is None:
            t["t0"] = time.time()
        t["total"] += delta
        buddy = self._fight._hero_uuid_to_buddy_id.get(atk)
        if buddy is not None:
            t["by"][buddy] = t["by"].get(buddy, 0.0) + delta
        if element is not None:
            t["elem"][element] = t["elem"].get(element, 0.0) + delta
        t["dirty"] = True

    # Sends the damage meter to the scene when it changed, at most every 0.4 seconds unless `force` is set.
    # The message holds the total, the time since the first damage, and the damage per hero and per element.
    def _train_flush(self, force: bool = False) -> None:
        t = self._fight._train
        if not self._is_training_fight() or not (t["dirty"] or force):
            return
        now = time.time()
        if not force and now - t["last"] < 0.4:
            return
        t["last"] = now; t["dirty"] = False
        buddies = list(dict.fromkeys(self._fight._hero_uuid_to_buddy_id.values()))
        chars = [(int(b), int(round(t["by"].get(b, 0.0)))) for b in buddies]
        other = int(round(max(0.0, t["total"] - sum(t["by"].get(b, 0.0) for b in buddies))))
        age_ms = int((now - t["t0"]) * 1000) if t["t0"] is not None else 0
        args = [sum(v for _, v in chars) + other, age_ms, len(buddies)]
        for b, v in chars:
            args += [b, v]
        for element, value in sorted(t["elem"].items()):
            args += [int(element), int(round(value))]
        try:
            self._fight.push("gs2c_call_scene", {"method": "set_training_stats", "pack_args": seri.pack(*args)})
        except Exception as e:
            self._fight.log(f"[fs] push set_training_stats failed: {e}")
