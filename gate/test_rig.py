# Test settings that force choices the server would otherwise make at random.

import os
import gamedata

_RIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_rig.json")


def _load():
    try:
        return gamedata.read_json(_RIG_PATH)
    except FileNotFoundError:
        return {}
    except Exception as e:
        print(f"[rig] could not read {_RIG_PATH}: {e}")
        return {}


def forced_event_for_card(card_id):
    cfg = _load()
    if not cfg.get("enabled"):
        return None
    forced = (cfg.get("event_by_card") or {}).get(str(card_id))
    return int(forced) if forced is not None else None


def forced_ornament_offer_for_card(card_id):
    cfg = _load()
    if not cfg.get("enabled"):
        return None
    forced = (cfg.get("ornament_offer_by_card") or {}).get(str(card_id))
    return [int(x) for x in forced] if forced else None


def forced_shop_goods_for_card(card_id):
    cfg = _load()
    if not cfg.get("enabled"):
        return None
    forced = (cfg.get("shop_goods_by_card") or {}).get(str(card_id))
    return [dict(x) for x in forced] if forced else None


def forced_ability_offer_for_card(card_id):
    cfg = _load()
    if not cfg.get("enabled"):
        return None
    forced = (cfg.get("ability_offer_by_card") or {}).get(str(card_id))
    return [int(x) for x in forced] if forced else None


def break_chance_override():
    cfg = _load()
    if not cfg.get("enabled"):
        return None
    v = cfg.get("break_chance")
    return float(v) if v is not None else None


def forced_cast_magics():
    cfg = _load()
    if not cfg.get("enabled"):
        return []
    return [int(x) for x in (cfg.get("force_cast_magics") or [])]


def minesweeper_all_strategies():
    return bool(_load().get("minesweeper_all_strategies"))


def minesweeper_combo_energy():
    return max(0, min(1000, int(_load().get("minesweeper_combo_energy") or 0)))


def minesweeper_only_magics():
    return {int(k): int(v) for k, v in (_load().get("minesweeper_only_magics") or {}).items()}


def minesweeper_skip_magics():
    return [int(x) for x in (_load().get("minesweeper_skip_magics") or [])]


def minesweeper_all_strategies_level():
    return int(_load().get("minesweeper_all_strategies_level") or 1)


def fragment_start_level():
    cfg = _load()
    if not cfg.get("enabled"):
        return None
    v = cfg.get("fragment_start_level")
    return int(v) if v else None


def fragment_path_index():
    cfg = _load()
    if not cfg.get("enabled"):
        return None
    v = cfg.get("fragment_path_index")
    return int(v) if v else None


def forced_segment_group():
    cfg = _load()
    if not cfg.get("enabled"):
        return None
    v = cfg.get("fragment_group")
    return int(v) if v else None


def unlock_all_curse_rings():
    return bool(_load().get("unlock_all_curse_rings"))


def combo_energy_max():
    cfg = _load()
    if not cfg.get("enabled"):
        return False
    return bool(cfg.get("combo_energy_max"))


def assist_counter_probe():
    probe = _load().get("assist_counter_probe")
    return dict(probe) if isinstance(probe, dict) and probe else None
