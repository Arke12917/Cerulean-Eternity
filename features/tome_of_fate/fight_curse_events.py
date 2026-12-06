# The curse ring of a Tome of Fate run in a fight: what a defeated enemy gives and which heroes are down.


# The curse ring events of one fight connection.
class CurseEvents:
    # `fight` is the fight session whose curse ring events these are.
    def __init__(self, fight) -> None:
        self._fight = fight    # the fight session this belongs to

    # An enemy was defeated (`source` says how): with the Life-stealer card its last hit gives Light Dust.
    # `uuid` is the enemy's id; an enemy that is not marked by the curse ring gives nothing.
    def _on_enemy_defeated(self, uuid: int, source: str) -> None:
        if uuid is None or uuid not in self._fight.tome._curse_ring_enemy_uuids:
            return
        self._fight.tome._curse_ring_enemy_uuids.discard(uuid)
        amount = sum(int(a[0] or 0) for a in self._fight.tome._owned_buff_args(36) if a)
        self._fight.log(f"[fs] enemy {uuid} defeated via {source}: Life-stealer +{amount} Light Dust")
        if amount > 0:
            self._fight.tome._gain_light_dust(amount)

    # The heroes of the squad that the Tome curse ring left downed, in order, which a full revive brings back.
    def downed_hero_uuids(self) -> list:
        return sorted(u for u in self._fight.tome._curse_ring_dead_heroes if u in self._fight._hero_uuid_to_buddy_id)
