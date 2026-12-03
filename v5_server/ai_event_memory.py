"""Recent committed gameplay observations, isolated by save and player."""

import json
import os
import re
import threading
import time
from collections import OrderedDict, deque

from event_bus import Events, bus


_EVENT_FIELDS = {
    Events.STAGE_PASS: ("stage_id", "stage_type", "times"),
    Events.STAGE_FIRST_CLEAR: ("stage_id", "stage_type"),
    Events.STAGE_FAIL: ("stage_id",),
    Events.HERO_UPGRADE: ("hero_id", "new_level", "oper"),
    Events.TRUST_LEVEL_UP: ("hero_id", "new_level"),
    Events.DRAW_TEN_RESULT: ("pool_id",),
    Events.HERO_UNLOCK: ("hero_id", "race", "source"),
    Events.SKIN_UNLOCK: ("skin_id", "hero_id", "source"),
    Events.OATH_UNLOCK: ("hero_id",),
    Events.MAIN_INTERACT: ("hero_id", "daily_count"),
    Events.DORM_ACTION: ("action_type", "times"),
    Events.DORM_GIFT: ("hero_id", "furniture_id", "archive_id"),
    Events.PROFILE_UPDATE: ("kind",),
    Events.DRAW_PERFORM: ("pool_id", "draw_count"),
}
_LABELS = dict(zip(_EVENT_FIELDS, (
    "通过关卡", "首次通关", "战斗失败", "角色养成", "好感提升", "十连探测", "解锁修正者", "解锁换装",
    "缔结誓约", "大厅互动", "后宅活动", "后宅赠礼", "更新个性化设置", "单次探测",
)))
_DRAW_EVENTS = (Events.DRAW_PERFORM, Events.DRAW_TEN_RESULT)
_TTL = 30 * 60
_memories = OrderedDict()
_lock = threading.Lock()


def player_key(db, uid):
    path = str(getattr(db, "path", ""))
    scope = os.path.normcase(os.path.abspath(path)) if path and not path.startswith((":", "file:")) else id(db)
    return scope, int(uid)


def _positive_int(value):
    return type(value) is int and 0 < value <= 2_147_483_647


def _bounded_fields(event, payload):
    values = {}
    for field in _EVENT_FIELDS[event]:
        val = payload.get(field)
        if type(val) is int and 0 <= val <= 2_147_483_647:
            values[field] = val
        elif isinstance(val, str) and re.fullmatch(r"[a-zA-Z0-9_\-]{1,32}", val):
            values[field] = val
    if event in _DRAW_EVENTS and isinstance(payload.get("items"), list):
        rolls = []
        for item in payload["items"][:10]:
            if not isinstance(item, dict) or not _positive_int(item.get("id")):
                continue
            source = item.get("convert_from")
            original_id = source.get("id") if isinstance(source, dict) else None
            count = item.get("num")
            rolls.append((item["id"], original_id if _positive_int(original_id) else None,
                          count if _positive_int(count) else None))
        values["_rolls"] = rolls
        values["item_ids"] = [award_id for award_id, _, _ in rolls]
    if event == Events.PROFILE_UPDATE and values.get("kind") in ("hero_skin", "poster_girl_skin"):
        value = payload.get("value")
        if isinstance(value, dict):
            values.update({k: value[k] for k in ("hero_id", "skin_id") if type(value.get(k)) is int})
    return values


def _record(db, uid, event, values):
    milestone = None
    if event in _DRAW_EVENTS:
        rolls = values.pop("_rolls", ())
        milestone = _draw_milestone(db, event, values, rolls)
        # Ordinary single draws do not displace more useful memories.
        if event == Events.DRAW_PERFORM and not milestone:
            return
        if milestone:
            values.update(name=milestone["name"], s_rank_results=milestone["s_rank_results"])
    now = time.monotonic()
    key = player_key(db, uid)
    with _lock:
        history = _memories.setdefault(key, deque(maxlen=24))
        history.append((now, event, {**values, "timestamp": int(time.time())}))
        _memories.move_to_end(key)
        if len(_memories) > 256:
            _memories.popitem(last=False)
        recent = tuple(entry for entry in history if now - entry[0] <= _TTL)
    if event not in _DRAW_EVENTS:
        milestone = _milestone(event, values, recent)
    if milestone:
        from ai_proactive_service import submit_event_greeting
        submit_event_greeting(uid, db, milestone)


def _draw_milestone(db, event, values, rolls):
    ids = tuple(dict.fromkeys(original_id or award_id for award_id, original_id, _ in rolls))
    if not ids:
        return None
    marks = ",".join("?" for _ in ids)
    heroes = {row["id"]: row["name"] for row in db.query(
        f"SELECT id,name FROM item_catalog WHERE type=2 AND rare=5 AND id IN ({marks})", ids)}
    results = []
    for award_id, original_id, count in rolls:
        hero_id = original_id or award_id
        if hero_id not in heroes:
            continue
        hit = {"hero_id": hero_id, "hero_name": heroes[hero_id], "duplicate": original_id is not None}
        if original_id is not None:
            hit.update(shard_id=award_id, shard_count=count)
        results.append(hit)
    if not results:
        return None
    first_new = next((hit for hit in results if not hit["duplicate"]), None)
    if first_new:
        detail = "获得新的 S 级修正者"
        if any(hit["duplicate"] for hit in results):
            detail += "，另有重复 S 级转碎片"
    else:
        detail = "重复抽出 S 级修正者，已转碎片"
    prefix = "十连" if event == Events.DRAW_TEN_RESULT else "单抽"
    return {"kind": event, "name": prefix + detail, "hero_id": (first_new or results[0])["hero_id"],
            "pool_id": values.get("pool_id"), "s_rank_results": results}


def _milestone(event, values, recent):
    if event == Events.STAGE_FAIL and values.get("stage_id"):
        failures = 0
        for _, previous, other in reversed(recent):
            if previous == Events.STAGE_FAIL and other.get("stage_id") == values["stage_id"]:
                failures += 1
            elif previous in (Events.STAGE_PASS, Events.STAGE_FIRST_CLEAR, Events.STAGE_FAIL):
                break
        return {"kind": event, "name": "同一关卡连续三次失败", **values} if failures == 3 else None
    target_field = {Events.STAGE_FIRST_CLEAR: "stage_id", Events.TRUST_LEVEL_UP: "hero_id",
                    Events.OATH_UNLOCK: "hero_id", Events.SKIN_UNLOCK: "skin_id"}.get(event)
    if target_field and values.get(target_field):
        return {"kind": event, "name": _LABELS[event], **values}
    if event == Events.PROFILE_UPDATE and values.get("kind") == "hero_skin" and values.get("hero_id"):
        return {**values, "kind": "hero_skin", "name": "切换角色换装"}
    return None


def recent_events(db, uid, limit=5):
    if db is None:
        return []
    now = time.monotonic()
    with _lock:
        history = _memories.get(player_key(db, uid), ())
        return [{"type": event, "name": _LABELS[event], **values}
                for ts, event, values in history if now - ts <= _TTL][-limit:]


def prompt_fragment(db, uid):
    entries = recent_events(db, uid, limit=6)
    if not entries:
        return ""
    return ("近期已提交的游戏事件，仅供理解玩家刚才的经历。没有细节时无需推断或声称你参与了操作。\n"
            + json.dumps(entries, ensure_ascii=False, separators=(",", ":")))


def _subscribe(event):
    def receive(ctx, uid, **payload):
        db = getattr(ctx, "db", None)
        if db is None or not uid:
            return
        if event == Events.DRAW_PERFORM and payload.get("draw_count") != 1:
            return  # Ten draws already emit DRAW_TEN_RESULT.
        values = _bounded_fields(event, payload)
        if hasattr(db, "after_commit"):
            db.after_commit(lambda: _record(db, uid, event, values))
        else:
            _record(db, uid, event, values)
    bus.subscribe(event, receive)


for _event in _EVENT_FIELDS:
    _subscribe(_event)
