# The constants of Joint Operations (co-op): ids, states, error codes, limits and switches.

import os


# The activity type of Joint Operations, the co-op mode.
ACTY_TYPE = 4


# The activity id of Joint Operations, the id of its row in the game's online battle config.
ACTY_ID = 1


# The co-op stages that are open; the next two stay locked behind the first, as the game marks a passed stage.
EPISODES = [20030101]


# The roles in a room: member and captain, the numbers the game uses.
POS_MEMBER, POS_CAPTAIN = 0, 1


# The states of a player in a room, the numbers the game uses; the war starts when all are ready.
ST_NOT_READY, ST_CHOICE_ROLE, ST_READY, ST_IN_WAR = 0, 1, 2, 3


# The room changes the game defines: a player's state, a player's character and auto match.
CHG_PLAYER_STATE, CHG_ROLE_ID, CHG_AUTOMATCH = 1, 2, 3


# The leave type of a member that the captain removed.
LEAVE_CAPTAIN_KICKOUT = 0


# The invite types: one friend and all friends.
INVITE_SINGLE, INVITE_ALL = 0, 1


# The errors of the lobby.
# The game has no text for them, it shows its generic unknown error, so they only have to be non-zero.
ERR_NOT_AVAILABLE, ERR_NO_ROOM, ERR_NOT_CAPTAIN, ERR_BAD_INVITE, ERR_BAD_TARGET, ERR_NOT_READY = 90020, 90021, 90022, 90023, 90024, 90025


# The error for a room that has no free seat.
ERR_ROOM_FULL = 90026


# The most players in a room, the only limit: the war code works for any number.
# It is 3 because the game's room screen has 3 seats.
MAX_PLAYERS = 3


# The file in the gate folder that lists the accounts with Joint Operations; it is read at every login, so no restart is needed.
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "gate", "coop_trace.json")


# The lobby requests that this module answers.
HANDLED = {"c2gs_create_room", "c2gs_leave_room", "c2gs_invite_player", "c2gs_invite_accept", "c2gs_change_roomstate", "c2gs_joinwar_room", "c2gs_join_match",
           "c2gs_quit_match", "c2gs_getroomid", "c2gs_kickout_player", "c2gs_room_transfer_capatin", "c2gs_match_stress_join"}


# The room change for the difficulty; it is this server's own, the game defines only 1 to 3.
CHG_DIFFICULTY = 90


# The two difficulties of a room.
DIFF_EASY, DIFF_HARD = 1, 2


# Added to a hero id to get the character id of its ghost, a copy of the hero's own row that the stage script makes.
PUPPET_BASE = 9000000


# The first scene id of a ghost in the receiving client's scene; the next ones count up.
PUPPET_UUID = 880001


# The game's camp number of friendly units, found on a device.
CAMP_FRIEND = 1


# Seconds a member waits for the others at the start before the start goes ahead anyway, so nobody sits on a black screen.
HOLD_TIMEOUT = 45.0


# Seconds the start waits for every client to confirm its ghosts before it goes ahead anyway.
BUILD_TIMEOUT = 15.0


# Whether a partner is shown as a real hero object, as the stage script does, and not as a friendly NPC.
USE_GHOST = True


# Whether friendly NPCs are copied to the partners; it is off.
# A ghost runs its hero's own script and makes its own summons, so a copy would duplicate them and clash on character ids.
# The copies of enemies are still made.
MIRROR_FRIENDLY_NPCS = False


# The first scene id of an NPC that a partner created, as it is shown in the receiving client's scene.
NPC_MIRROR_BASE = 890000


# The enemy script actions that are kept, so a copy made later catches up with the phase of its enemy.
COOP_FOE_PHASE_OPS = ("phase_number", "phase_state")
