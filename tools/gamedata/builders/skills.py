# Builds the character skill files and the material stage catalog from the client's config tables.
# Each file is listed in FILES below with the function that reads its parts (see filesbuild.py).
from typing import Any, Callable, Dict

import configtree
import filesbuild
import recipes
from filesbuild import listed


# {buddy id: the ids of the buddy's battle skills (the mastery skills picked at level up)}, in id order.
def battle_skills() -> Any:
    out: Dict[str, Any] = {}
    for skill_id, row in sorted(configtree.load_table("XLS/battle/battle_skill.lua").items()):
        out.setdefault(str(row["BuddyId"]), []).append(row["SkillId"])
    return out


# {character id: the skill id of each combat button slot}; slots can share a skill, so ids repeat.
def default_skills() -> Any:
    return {str(key): listed(row) for key, row in sorted(configtree.load_table("XLS/character/default_skill_list.lua").items())}


# {skill id: the highest level the skill has}: the top level of each skill's level rows (the client crashes on a level above it).
def skill_max_levels() -> Any:
    return {str(skill): max(level["Lv"] for level in listed(rows)) for skill, rows in sorted(configtree.load_table("XLS/buddy/buddy_skill_level.lua").items())}


# The material stages: the stage index the client is sent, its episode, the condition that opens it, its category and its English difficulty name.
def material_episodes() -> Any:
    language = recipes.language_table()
    return [{"id": row["Id"], "episode_id": row["EpisodeId"], "open_condition": row["OpenCondition"], "material_type": row["MaterialType"], "diff_name": language.get(str(row["DiffName"]), row["DiffName"])}
            for _, row in sorted(configtree.load_table("XLS/chapter/new_material_epi.lua").items())]


# The files and their parts: {file below gate/: {top-level key: reader}} ("" keeps the reader's result as the whole file); the quoted file names at the start of the lines are
# what build.py lists as this module's outputs.
FILES: Dict[str, Dict[str, Callable[[], Any]]] = {
    "battle_skill_list.json": {"": battle_skills},
    "default_skill_list.json": {"": default_skills},
    "skill_max_levels.json": {"skill_max_levels": skill_max_levels},
    "material_epi_data.json": {"episodes": material_episodes},
}


# Builds every file of FILES; returns how many were written.
def build() -> int:
    return filesbuild.write_files(FILES)


if __name__ == "__main__":
    print(build(), "skill files")
