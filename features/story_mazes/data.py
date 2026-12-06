# The mazes of chapters 1 and 2: rooms where only one door is right, and wrong doors lead to a punishment room.
# A room is named by (floor, room number), floors by their map number. The answers were found on a real device.
# 1011 is chapter 1's library maze: three right picks in the same room finish it.
# 1015 and chapter 2's floor 102301 are trails: each right pick goes on to the next room.

import gamedata

PENDANT_ROOM = (1011, 2)    # chapter 1's room 101107, where the Cosmos's Pendant is found

CORRECT_DOORS = gamedata.table("maze_tp_correct_answer")    # pick room -> the door that is right
LIBRARY_PICKS = 3    # right picks the library maze needs, which its "Evacuation Progress" banner counts
# pick room -> which banner counts its progress: "evacuate" (the library) or "explore" (the trails)
PROGRESS_BANNERS = gamedata.table("maze_progress_kind")
# pick room -> the number its banner counts up to: one per room of its trail, or the library's picks
PROGRESS_LIMITS = {(1011, 1): LIBRARY_PICKS, (1015, 3): 3, (1015, 12): 3,
                   (102301, 5): 3, (102301, 11): 3, (102301, 12): 3}
# pick room -> every door the player can walk to. The game's fixed room table lacks most of them in a maze.
DOORS = gamedata.table("maze_waypoints")
SELF_LOOP_DOORS = {(1011, 1): [1, 2]}    # doors that lead back into the same room (its door numbers)

PUNISHMENT_ROOMS = gamedata.table("maze_punishment_room")    # pick room -> the room a wrong pick leads to
# pick room -> whether clearing its punishment room still counts as finishing it
PUNISHMENT_COUNTS = gamedata.table("maze_punishment_grants_progress")
# (floor, punishment room number) -> the pick room it punishes, so its exit counts for that room
PICK_ROOM_OF_PUNISHMENT = {(room[0], number): room for room, number in PUNISHMENT_ROOMS.items()}
# pick room -> the door used to send the player to the punishment room. The game ignores doors the room lacks.
PUNISHMENT_DOORS = gamedata.table("maze_punishment_src_dir")
WRONG_PICK_STORIES = {(1011, 1): 201112}    # the library's "That is not the way." line; others play their own

FINISH_DOORS = {(1011, 1): 3}    # the door of the library's real exit, used once its picks are done
NEXT_ON_CORRECT = gamedata.table("maze_advance_on_correct")    # trail room -> (next room number, door used)
# pick room -> (room number, target room number) of the locked way out that finishing opens
UNLOCKS_ON_FINISH = {(1011, 1): (4, 5)}
STAGE_ON_FINISH = {(1011, 1): 5}    # pick room -> the story stage finishing it moves the run to

# The library loads each of its rooms into one real room number by swapping the scene: floor -> that number.
SLOT_ROOMS = {1011: 1}
# The trails instead give each room a number of its own that the game's room table does not have.
# So each room is a new scene, and its first-entry events (voice lines, waves) play.
NATIVE_EXITS = gamedata.table("maze_native_exits")    # trail room -> its way out
FIGHT_PICK_ROOMS = {(1015, 12)}    # pick rooms with a fight of their own, which must be won before picking
# Floor 1015's rooms and doors, which the server resends to open a trail room's exit after its fight.
# The usual "room passed" message crashes the game for these room numbers. The game server sends the same.
FLOOR_1015_ROOMS = gamedata.table("maze_1015_rooms")
CHAPTER_2_ROOMS = gamedata.table("maze_f3_rooms")    # the same for chapter 2's floor 102301
# The trail rooms with numbers the game lacks. "Fight over" must not be sent for them, as it crashes the game.
ADDED_ROOMS = {(1015, 11), (1015, 12), (1015, 13), (102301, 11), (102301, 12), (102301, 13)}
# Chapter 2's maze rooms: every entry replays the room's first-entry events, as the puzzle starts over.
REPLAYED_ROOMS = {(102301, 5), (102301, 11), (102301, 12), (102301, 13)}
# Rooms whose first-entry events the server cannot rebuild, so nothing of them is saved and the game reruns them.
# These are the maze rooms and stage 2-14's escort room, which brings Sarvis back on each entry.
FRESH_ENTRY_ROOMS = REPLAYED_ROOMS | {(102301, 2)}
# Room -> its escort's progress flags, which a resume must forget. Otherwise its monster wave never comes.
ESCORT_FLAGS = {(102301, 2): {"enter2", "EnemyDead", "S2ARRIVE", "201114_gateTwoSwitch"}}
HINT_NPCS = {(102301, 5): 101111, (102301, 11): 101111, (102301, 12): 101111}    # pick room -> its hint
# Rooms whose puzzle NPCs can be used again: (floor, room) -> NPCs.
# Room 101207's bookshelf puzzle starts over with all six whenever they are used out of order.
REPEATABLE_PUZZLE_NPCS = {(1012, 15): frozenset({101211, 101212, 101213, 101214, 101215, 101216})}

# The library's rooms as loaded into its slot: (floor, room) -> its scene and doors. "loop" lists the doors that reload it.
# "on_done" says what happens once it is done: None for a pick room, or ("room", number, door) to move on to another room.
SCENES = gamedata.table("maze_scene")


# The doors of a library room as the game server lists them. Each loops back into the slot.
# A finished room's way on leads to the next room instead.
def slot_doors(floor: int, room: int) -> list:
    scene = SCENES.get((floor, room))
    if not scene:
        return []
    slot = SLOT_ROOMS.get(floor)
    doors = [{"src_dir": door, "target_dir": door, "target_room_num": slot} for door in scene["loop"]]
    done = scene.get("on_done")
    if isinstance(done, tuple) and done[0] == "room":
        _kind, next_room, door = done
        doors = [entry for entry in doors if entry["src_dir"] != door]
        doors.append({"src_dir": door, "target_dir": 1, "target_room_num": next_room})
    return doors
