# Saving and listing a player's squads.

import state_store

# The team leader's position when the game sends none: the first one.
DEFAULT_LEADER = 1


# Saves one squad under `key` in the account value `field`, plus any `extra` account values.
def _save(account_id: str, field: str, key: str, squad: dict, **extra) -> None:
    saved = dict(state_store.load_profile(account_id).get(field) or {})
    saved[key] = squad
    state_store.update_profile(account_id, **{field: saved}, **extra)


# Saves a named formation. Returns False if it has no id.
def save_formation(account_id: str, team: dict) -> bool:
    team_id = team.get("id")
    if team_id is None:
        return False
    _save(account_id, "prefab_teams", str(team_id), {
        "id": team_id, "name": team.get("name", ""), "buddys": team.get("buddys") or [],
        "main_pos": team.get("main_pos", DEFAULT_LEADER)})
    return True


# Saves a mode's team. A team with members is also remembered as the last one used.
def save_mode_team(account_id: str, team: dict) -> None:
    last = {"last_fight_team": team} if team.get("buddys") else {}
    _save(account_id, "fight_teams", str(team.get("id")), {
        "id": team.get("id"), "buddys": team.get("buddys") or [],
        "main_pos": team.get("main_pos", DEFAULT_LEADER)}, **last)


# The named formations, as the game receives them.
def formations(account_id: str) -> list:
    return list((state_store.load_profile(account_id).get("prefab_teams") or {}).values())


# Each mode's team, as the game receives them. These have no names.
def mode_teams(account_id: str) -> list:
    saved = state_store.load_profile(account_id).get("fight_teams") or {}
    return [{"id": team["id"], "name": "", "buddys": team["buddys"], "main_pos": team["main_pos"]}
            for team in saved.values()]
