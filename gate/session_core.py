# Builds the features the others rely on. A mix-in of gated.Session.

from features.mail.gate import Mailbox
from features.inventory.gate import Inventory, InventoryServices
from features.experience_tasks.gate import ExperienceTasks
from features.seer_level.gate import SeerLevel
from features.story_run.state import CurrentRun
from features.roster import data as roster_data
from features.roster.gate import Roster, RosterServices
from features.retrieval import rules as retrieval_rules
from features.wardrobe import data as wardrobe_data


# The features nearly everything else uses.
class CoreSetup:
    # The run being played, the characters, the bags, Seer level and mail.
    def _build_core(self) -> None:
        self.run_state = CurrentRun()    # the stage or story stage being played
        self.roster = Roster(self, RosterServices(    # the characters and weapons
            support_row=lambda *args: self.support.row(*args),
            fight_team=lambda: self.run_state.team,
            sync_achievements=lambda: self.achievements.sync(),
        ))
        self.inventory = Inventory(self, InventoryServices(    # bags, currencies and giving items
            weapon_catalog=roster_data.WEAPONS,
            pictures=wardrobe_data.ALL_PICTURES,
            sync_seer=lambda: self.seer_level.sync(),
            sync_spent=lambda item: self.battle_pass.sync_spent(item),
            mail_overflow=lambda items: self.mail.send_overflow(items),
            grant_marks=lambda items: self.marks.grant(items),
            push_weapons=lambda: self.roster.push_weapons(),
            push_outfits=lambda outfit_list: self.wardrobe.push_new_outfits(outfit_list),
            push_achievements=lambda conditions: self.achievements.push_progress(conditions),
            draw_characters=retrieval_rules.DRAWN_CHARACTERS,
            give_character=lambda item: self.retrieval.give_if_character(item),
            push_new_characters=lambda: self.retrieval.push_new_characters(),
        ))
        self.seer_level = SeerLevel(self, self.inventory.grant)    # the Seer level and its journey rewards
        self.seer_level.register(self.router)
        self.experience_tasks = ExperienceTasks(self, self.inventory.grant)    # the Quest tab tasks
        self.experience_tasks.register(self.router)
        self.mail = Mailbox(self, self.inventory.grant, self.inventory.split_overflow)    # this player's mail
        self.mail.register(self.router)
