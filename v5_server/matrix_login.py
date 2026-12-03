"""Assemble the permanent Matrix login pair from save rows."""

import json
import logging
import time

from schema_default import default_obj


COMMANDS = (48001, 48003)
NOT_STARTED = 1
WEEK = 7 * 86400
# The 229 and 227 captures both use Monday 05:00 UTC+8.
REFRESH_ANCHOR = 1786914000
DEFAULT_ROSTER = ((3031111, 1111), (3031011, 1011), (3031019, 1019),
                  (3031037, 1037), (3031039, 1039))
DEFAULT_AI = (5, 107, 109)
DEFAULT_AFFIX = (11063, 11064, 11065, 11072, 11073, 11074, 11093,
                 11094, 11095, 11108, 11109, 11110, 11111)
# The regular affix IDs in the two captures are absent from the bundled client tables.
UNAVAILABLE_AFFIX_IDS = frozenset((1066, 1069))
TIER_IDS = frozenset(base + stage for base in (1000, 2000, 3000, 4000)
                     for stage in range(1, 11))
logger = logging.getLogger(__name__)


def _saved_json(row, field, kind):
    raw = row.get(field)
    if not raw:
        return kind()
    value = json.loads(raw)
    if not isinstance(value, kind):
        raise ValueError(f"矩阵存档 {field} 格式无效")
    return value


def _positive_id(value):
    return type(value) is int and 0 < value <= 0xffffffff


def _difficulty(row):
    if not isinstance(row, dict):
        raise ValueError("矩阵难度格式无效")
    number = row.get("difficulty")
    price = row.get("price_template_id", row.get("price"))
    if type(number) is not int or number not in (1, 2, 3) or type(price) is not int or price not in (1, 2):
        raise ValueError("矩阵难度或价格模板无效")
    result = {"difficulty": number, "price_template_id": price}
    for field, legacy in (("regular_affix_list", "regular"), ("ai_chip_list", "ai"),
                          ("custom_affix_list", "custom")):
        values = row.get(field, row.get(legacy, []))
        if not isinstance(values, list) or not all(_positive_id(value) for value in values):
            raise ValueError(f"矩阵 {field} 格式无效")
        result[field] = (values if field == "ai_chip_list" else
                         [value for value in values if value not in UNAVAILABLE_AFFIX_IDS])
    return result


def _default_difficulties():
    return [dict(difficulty=number, price_template_id=2 if number == 3 else 1,
                 regular_affix_list=[],
                 ai_chip_list=list(DEFAULT_AI),
                 custom_affix_list=list(DEFAULT_AFFIX) if number > 1 else [])
            for number in (1, 2, 3)]


def _saved_roster(db, row):
    entries = _saved_json(row, "ready_hero_json", list)
    standards = _saved_json(row, "ready_hero_ids", list) if not entries else []
    if not entries and not standards:
        return DEFAULT_ROSTER
    heroes = {record["standard_id"]: record["hero_id"] for record in
              db.query("SELECT standard_id,hero_id FROM matrix_hero_standard")}
    if entries:
        if any(not isinstance(entry, dict) for entry in entries):
            raise ValueError("矩阵出战角色格式无效")
        pairs = [(entry.get("hero_standard_id", entry.get("standard_id")), entry.get("skin_id"))
                 for entry in entries]
    else:
        skins = _saved_json(row, "ready_hero_skins", list)
        if not skins:
            skins = [heroes.get(standard) for standard in standards if _positive_id(standard)]
        pairs = list(zip(standards, skins, strict=True))
    known = heroes.keys() | {standard for standard, _ in DEFAULT_ROSTER}
    if (len(pairs) != len(DEFAULT_ROSTER) or
            not all(_positive_id(standard) and standard in known and _positive_id(skin)
                    for standard, skin in pairs) or
            len({standard for standard, _ in pairs}) != len(pairs)):
        raise ValueError("矩阵出战阵容格式无效")
    return pairs


def system_snapshot(db, uid, *, now_ts=None):
    now = int(time.time()) if now_ts is None else int(now_ts)
    row = db.get("matrix_system", uid) or {}
    try:
        roster = _saved_roster(db, row)
    except (TypeError, ValueError):
        logger.warning("uid=%s 矩阵出战阵容无效，使用基准阵容", uid)
        roster = DEFAULT_ROSTER
    try:
        difficulties = [_difficulty(value) for value in _saved_json(row, "difficulty_json", list)]
        if difficulties and sorted(entry["difficulty"] for entry in difficulties) != [1, 2, 3]:
            raise ValueError("矩阵难度档位不完整")
    except (TypeError, ValueError):
        logger.warning("uid=%s 矩阵难度无效，使用基准档位", uid)
        difficulties = []
    refresh = row.get("next_refresh_ts")
    if not _positive_id(refresh) or refresh <= now:
        refresh = now - (now - REFRESH_ANCHOR) % WEEK + WEEK
    return {"matrix_system": {
        "ready_hero_list": [dict(hero_standard_id=standard, skin_id=skin) for standard, skin in roster],
        "difficulty_list": difficulties or _default_difficulties(),
        "next_refresh_timestamp": refresh,
    }}


def _active_progress(row):
    progress = _saved_json(row, "current_progress_json", dict)
    phase = progress.get("phase")
    tier = progress.get("tier_id")
    if (type(tier) is not int or tier not in TIER_IDS or not isinstance(phase, dict)
            or not isinstance(progress.get("current_terminal"), dict)):
        raise ValueError("进行中矩阵快照不完整")
    number = phase.get("phase_id")
    if type(number) is not int or number not in (1, 2, 3):
        raise ValueError("矩阵阶段无效")
    event = phase.get("event", {"event_id": 0})
    reward = phase.get("reward", {})
    if (not isinstance(event, dict) or not isinstance(reward, dict)
            or (number == 2 and not _positive_id(event.get("event_id")))):
        raise ValueError("矩阵事件或奖励阶段无效")
    difficulty = _difficulty(progress.get("difficulty"))
    heroes = progress.get("hero_list", [])
    if not isinstance(heroes, list) or any(not isinstance(hero, dict) for hero in heroes):
        raise ValueError("矩阵出战成员格式无效")
    if difficulty["difficulty"] == 3:
        for hero in heroes:
            snapshot = hero.get("entry_snapshot")
            if not isinstance(snapshot, dict) or not isinstance(snapshot.get("weapon"), dict):
                raise ValueError("矩阵自有角色缺少武器快照")
    return default_obj("matrix_progress_net_rec", dict(
        progress, difficulty=difficulty,
        phase=default_obj("matrix_phase_net_rec", dict(
            phase, event=default_obj("matrix_event_net_rec", event),
            reward=default_obj("matrix_reward_net_rec", reward)))))


def user_snapshot(db, uid):
    row = db.get("matrix_user", uid) or {}
    state = row.get("game_state") or NOT_STARTED
    user = default_obj("sc_48003")["user_matrix"]
    if state != NOT_STARTED:
        try:
            if type(state) is not int or state not in (2, 3, 4):
                raise ValueError("矩阵状态无效")
            user["current_progress"] = _active_progress(row)
        except (TypeError, ValueError):
            logger.warning("uid=%s 矩阵局快照不完整，登录使用未开局状态", uid)
            state = NOT_STARTED
    claimed = set(_saved_json(row, "point_reward_got", list))
    rewards = db.query("SELECT rank,need_level,reward_json FROM matrix_point_reward ORDER BY rank DESC")
    user.update(
        game_state=state,
        terminal=_saved_json(row, "terminal_json", dict),
        unlocked_beacon_id_list=_saved_json(row, "beacon_json", list),
        point_reward_list=[
            dict(rank=reward["rank"], need_level=reward["need_level"],
                 is_got_reward=int(reward["rank"] in claimed),
                 item_list=[dict(id=item, num=count)
                            for item, count in _saved_json(reward, "reward_json", list)])
            for reward in rewards
        ],
    )
    return {"user_matrix": user}
