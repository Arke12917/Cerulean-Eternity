# The room script event and action types the server reads, by the game's own names and numbers.
# They are LOGIC_EVENT and LOGIC_ACTION in the game's common_define script.


# What makes a room script event run.
class Event:
    ON_FIRST_ENTER = 0                # the first time the room is entered
    ON_ENTER = 1                      # every time the room is entered
    ENTER_AREA = 3                    # the player walks into a named area
    STORY_END = 5                     # a story finishes
    FINISH_INTERACT_NPC = 6           # the player finishes using an NPC
    FIGHT_END = 7                     # the room's fight ends
    TEXTURE_GUIDE_FINISH = 8          # a picture guide is closed
    FUNC_MODULE = 9                   # called by name from another event
    PLAY_TIMELINE_END = 10            # a timeline (cutscene) finishes
    STORY_BEGIN = 12                  # a story starts
    ON_HIT_NPC = 19                   # a named NPC is hit
    ON_CHAPTER_NODE_CONTINUE = 21     # the chapter moves on to the next stage
    ON_NPC_CHOOSE = 22                # the player picks an option an NPC offers


# What a room script event does.
class Action:
    ADD_FUNCTION_NPC = 0              # spawn an NPC the player can use
    ADD_NPC_BY_POS_KEY = 2            # spawn a unit at a named place
    PLAY_TIMELINE = 6                 # play a timeline
    ADD_MONSTER = 8                   # start a monster wave
    REMOVE_AREA = 9                   # remove a named area
    PLAY_STORY = 10                   # play a story
    CREATE_ALL_TRANSMIT = 12          # open the room's exits
    SET_SCENE_OBJ_VISIBLE = 13        # show or hide a scene object
    CALL_CUSTOM_EVENT = 19            # run a named FUNC_MODULE event
    FINISH_END = 20                   # finish the room
    SET_SYNC_VAR = 23                 # set a variable shared across the tower
    FORCED_CHANGE_CHAR = 28           # make the player a scripted character
    CHANGE_APPOINT_CHAR = 29          # hand control to a named hero in the squad
    START_GUIDE = 41                  # start a tutorial guide
    OPEN_APPOINT_TP_DIR = 51          # open the exit in one direction
    PLAY_REVERSIBLE_TIMELINE = 56     # change the room with a timeline that can be rewound
    SET_CD_NPC_INOFFENSIVE = 77       # stop a unit from attacking
    OPEN_FIGHT_AIR_WAVE_GROUP = 86    # raise a group of invisible walls
    CLOSE_FIGHT_AIR_WAVE_GROUP = 87   # drop a group of invisible walls
    PLAY_SCENE_TIME_LINE = 96         # play a scene timeline
    LOAD_PREFAB = 110                 # load a scene model
    ADD_TREASURE_CHEST = 124          # spawn a chest
    SET_FOREVER_VARIABLE = 128        # set a variable that stays set
