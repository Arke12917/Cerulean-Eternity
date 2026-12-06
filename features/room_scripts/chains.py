# Following what a script event sets off: its stories, timelines and named events, and theirs in turn.
# A saved run uses this to undo everything one player action caused.

from features.room_scripts.kinds import Action, Event
from features.room_scripts.walk import actions

# The events only the player can cause. A chain may start at one, but never runs on into another.
PLAYER_EVENTS = frozenset({Event.ENTER_AREA, Event.FINISH_INTERACT_NPC, Event.TEXTURE_GUIDE_FINISH, Event.ON_HIT_NPC,
                           Event.ON_NPC_CHOOSE})


# The scene's events that run after something happens: (kind, story, timeline or name) -> event numbers.
def _followers(events: list) -> dict:
    watched = {Event.STORY_BEGIN: "StoryId", Event.STORY_END: "StoryId", Event.PLAY_TIMELINE_END: "TimelineName"}
    followers: dict = {}
    for number, event in enumerate(events):
        kind = event.get("Type")
        if kind == Event.FUNC_MODULE:
            if event.get("EventName"):
                followers.setdefault((kind, event["EventName"]), []).append(number)
        elif kind in watched:
            field = watched[kind]
            for branch in event.get("ConditionActions") or []:
                value = branch.get(field)
                if (value is not None) if field == "StoryId" else bool(value):
                    followers.setdefault((kind, value), []).append(number)
    return followers


# The event numbers the actions of `event` set off.
def _set_off(event: dict, followers: dict) -> list:
    found = []
    for action in actions(event):
        kind = action.get("Type")
        if kind == Action.PLAY_STORY and action.get("StoryId") is not None:
            found += followers.get((Event.STORY_BEGIN, action["StoryId"]), [])
            found += followers.get((Event.STORY_END, action["StoryId"]), [])
        elif kind in (Action.PLAY_TIMELINE, Action.PLAY_SCENE_TIME_LINE):
            timeline = action.get("TimelineName") or action.get("Path")
            if timeline:
                found += followers.get((Event.PLAY_TIMELINE_END, timeline), [])
        elif kind == Action.CALL_CUSTOM_EVENT and action.get("CustomEventName"):
            found += followers.get((Event.FUNC_MODULE, action["CustomEventName"]), [])
    return found


# Everything the event numbered `root` sets off: (all event numbers in the chain, the ones that end it).
# An event ends the chain when it sets off nothing new. `events` is the scene's events.
def event_chain(events: list, root: int) -> tuple:
    if not events:
        return set(), set()
    followers = _followers(events)
    members, ends, seen = set(), set(), set()
    waiting = [root]
    while waiting:
        number = waiting.pop()
        if number in seen:
            continue
        seen.add(number)
        try:
            event = events[number]
        except (IndexError, TypeError):
            continue
        if number != root and event.get("Type") in PLAYER_EVENTS:
            continue
        members.add(number)
        new = [follower for follower in _set_off(event, followers) if follower not in seen]
        if new:
            waiting.extend(new)
        else:
            ends.add(number)
    if not ends:
        ends.add(root)
    return members, ends
