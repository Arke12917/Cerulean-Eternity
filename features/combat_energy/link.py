# The game's combo link state, run by the same rules as the game. The combo meter and the burst reports drive it.
# Stage two with an unfilled meter only comes after a stage one burst, so the meter alone cannot restore it.

from features.combat_energy import data


# One fight's combo link.
class ComboLink:
    # A new fight's link: stage one, charging, with the meter's stage not yet known.
    def __init__(self) -> None:
        self.stage = data.STAGE_ONE       # the link stage
        self.child = data.CHARGING        # its child state
        self.energy_stage = -1            # the meter's stage: 0, 1 or 2; -1 before the first reading
        self.hold = False                 # stage two is held while the meter is not full, after a restore

    # The meter's stage for a share of a full meter: 0 low, 1 between, 2 full.
    @staticmethod
    def energy_to_stage(share: float) -> int:
        if share <= data.LINK_LOW_SHARE:
            return 0
        return 1 if share <= data.LINK_FULL_SHARE else 2

    # A new meter reading. Returns whether the link changed. Only a change of meter stage does anything.
    def on_meter(self, share: float) -> bool:
        energy_stage = self.energy_to_stage(share)
        if energy_stage == self.energy_stage:
            return False
        self.energy_stage = energy_stage
        before = (self.stage, self.child)
        if energy_stage == 0:
            self.hold = False
            self.stage, self.child = data.STAGE_ONE, data.CHARGING
        elif energy_stage == 1:
            if self.hold:
                self.stage, self.child = data.STAGE_TWO, data.CHARGING
            else:
                self.stage, self.child = data.STAGE_ONE, data.FULL
        else:
            self.hold = False
            if self.stage == data.STAGE_ONE and self.child == data.BURST:
                return False
            self.stage, self.child = data.STAGE_TWO, data.FULL
        return before != (self.stage, self.child)

    # A combo burst starts.
    def burst_start(self) -> None:
        self.child = data.BURST

    # A burst ends. After a stage one burst the link moves to stage two, charging.
    # A full meter makes it full instead, and a low meter returns it to stage one.
    # A stage two burst waits for the meter to move it.
    def burst_end(self) -> None:
        if self.child != data.BURST or self.stage != data.STAGE_ONE:
            return
        stage, child = data.STAGE_TWO, data.CHARGING
        if self.energy_stage == 2:
            child = data.FULL
        elif self.energy_stage == 0:
            stage = data.STAGE_ONE
        self.stage, self.child = stage, child

    # (stage, child, whether the meter is spent) to save. A burst still running counts as finished.
    def final_state(self) -> tuple:
        if self.child != data.BURST:
            return self.stage, self.child, False
        if self.stage == data.STAGE_ONE:
            ended = ComboLink()
            ended.stage, ended.child, ended.energy_stage, ended.hold = (self.stage, self.child, self.energy_stage,
                                                                        self.hold)
            ended.burst_end()
            return ended.stage, ended.child, False
        return data.STAGE_ONE, data.CHARGING, True
