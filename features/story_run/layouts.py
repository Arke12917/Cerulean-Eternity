# Room layouts the story tables do not hold: mazes, special doors and where a few resumes are shown.
# Maze and random room doors are (door left by, door arrived at, room number reached).

import gamedata

# Chapter 1's maze rooms, by (floor, room number), with where each of their doors leads.
CH1_MAZE_DOORS = {
    (1011, 1): [(1, 1, 1), (2, 2, 1), (3, 1, 4), (4, 4, 9)],
    (1011, 9): [(1, 1, 4)],
    (1015, 3): [(1, 1, 12), (2, 1, 3), (3, 1, 3), (4, 1, 11)],
    (1015, 11): [(1, 1, 13)],
    (1015, 12): [(1, 1, 11), (2, 1, 12), (3, 1, 12), (4, 1, 13)],
    (1015, 13): [(1, 1, 6)],
}
# Rooms whose doors are also sent as random room doors: chapter 1's first maze room, to room 2.
CH1_RANDOM_DOORS = {(1011, 1): [(1, 1, 2), (2, 1, 2), (4, 1, 2)]}

CH2_MAZE_FLOOR = 102301    # the chapter 2 floor with a maze
CH2_MAZE_HUB = 5           # its room on the floor map that the maze starts in
# The maze's other rooms, which are not on the floor map: room number -> room id.
CH2_MAZE_ROOMS = {11: 102306, 12: 102307, 13: 102308}
CH2_MAZE_DOORS = gamedata.table("ch2_f3_maze_connect")    # room number -> where its doors lead
# Doors of chapter 2 that close behind the player: (floor, room) -> {room behind: the stage from which it is locked}.
CH2_CLOSING_DOORS = {(1010210101, 13): {17: 200004}}
# Resume positions shown in another room: (stage, floor, room) -> the room shown.
CH2_SHOWN_AS = {(200015, CH2_MAZE_FLOOR, 6): 2}

# Chapter 1 doors with an unlock condition open from this stage on, once the door below has opened or past it.
CH1_UNLOCK_STAGE = 20
CH1_UNLOCK_DOOR = "1013:9-15"    # floor 1013, between rooms 9 and 15
