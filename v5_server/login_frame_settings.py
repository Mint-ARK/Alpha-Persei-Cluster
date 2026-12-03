"""Save-scoped settings for login frames that carry public configuration."""

from functools import lru_cache
import json
from pathlib import Path

from codec import encode
from transport import pack_down


FRAME_NAMES = {
    40035: "功能与活动暂停",
    12019: "客户端模块开关",
    40021: "运营入口",
    40033: "媒体关注入口",
    40031: "运营兼容 ID 列表",
    12097: "培养攻略推荐",
    30099: "游戏公告",
}
DEFAULTS = {
    40035: {"sys_supend_list": [{"type": 1, "id_list": [901, 902]}, {"type": 3}]},
    12019: {"gift_limit": False},
    40021: {"id_list": [15, 7, 6, 5, 3, 2, 1]},
    40033: {"media_list": [1, 2, 3]},
    40031: {"id_list": [902]},
    30099: {"announcement_list": []},
}
CONFIG_PREFIX = "login.frame."
RECOMMENDATION_PATH = Path(__file__).with_name("data") / "culture_gravure_12097.json"


@lru_cache(maxsize=1)
def _recommendation_defaults():
    return json.loads(RECOMMENDATION_PATH.read_text(encoding="utf-8"))


def _id_list(values, field, allowed=None):
    if not isinstance(values, list) or len(values) > 256:
        raise ValueError(f"{field} 必须是最多 256 项的 ID 列表")
    if any(type(value) is not int or not 0 < value <= 0xffffffff for value in values):
        raise ValueError(f"{field} 包含无效 ID")
    if len(set(values)) != len(values) or (allowed is not None and not set(values) <= allowed):
        raise ValueError(f"{field} 包含重复或未知 ID")


def _fields(obj, names):
    if not isinstance(obj, dict) or obj.keys() != set(names):
        raise ValueError("字段必须为 " + "、".join(names))


def _announcement_default(query, uid):
    records = query("SELECT ann_id,type,title,start_ts,end_ts,content_json FROM announcement "
                    "WHERE uid=? ORDER BY ann_id", (uid,))
    notices = []
    for row in records:
        try:
            stored = json.loads(row["content_json"] or "{}")
        except (TypeError, ValueError):
            continue
        if not isinstance(stored, dict):
            continue
        content = []
        if stored.get("img"):
            content.append({"content_type": 1, "image": stored["img"], "text": "",
                            "event_type": 1, "event_arg": stored.get("link") or ""})
        if stored.get("content"):
            content.append({"content_type": 2, "image": "", "text": stored["content"],
                            "event_type": 1, "event_arg": ""})
        kind = row["type"]
        if str(kind) in ("101", "102", "103", "104"):
            kind = int(kind)
        else:
            kind = 101 if kind == "版本PV" else 102
        notice = {"id": row["ann_id"], "title": row["title"], "type": kind,
                  "start_timestamp": row["start_ts"], "end_timestamp": row["end_ts"],
                  "index": stored.get("index", 0), "star": stored.get("star", 0), "content": content}
        try:
            _validate_announcements({"announcement_list": [notice]})
        except ValueError:
            continue
        notices.append(notice)
    return {"announcement_list": notices}


def _validate_announcements(data):
    _fields(data, ("announcement_list",))
    entries = data["announcement_list"]
    if not isinstance(entries, list):
        raise ValueError("announcement_list 必须为列表")
    seen = set()
    for entry in entries:
        _fields(entry, ("id", "type", "title", "start_timestamp", "end_timestamp", "index", "star", "content"))
        notice_id = entry["id"]
        if type(notice_id) is not int or not 0 < notice_id <= 0xffffffffffffffff or notice_id in seen:
            raise ValueError("公告 ID 必须为不重复的正整数")
        seen.add(notice_id)
        if (type(entry["type"]) is not int or entry["type"] not in (101, 102, 103, 104)
                or not isinstance(entry["title"], str) or not isinstance(entry["content"], list)):
            raise ValueError("公告类别、标题或内容无效")
        if any(type(entry[key]) is not int or not 0 <= entry[key] <= 0xffffffff
               for key in ("start_timestamp", "end_timestamp", "index", "star")):
            raise ValueError("公告时间、顺序或星标无效")
        for block in entry["content"]:
            _fields(block, ("content_type", "image", "text", "event_type", "event_arg"))
            if (type(block["content_type"]) is not int or block["content_type"] not in (1, 2)
                    or type(block["event_type"]) is not int or not 0 <= block["event_type"] <= 0xffffffff
                    or any(not isinstance(block[key], str) for key in ("image", "text", "event_arg"))):
                raise ValueError("公告图文内容无效")


def _validate_recommendations(data):
    reference = _recommendation_defaults()
    _fields(data, reference)
    for section, values in data.items():
        if not isinstance(values, list):
            raise ValueError(f"{section} 必须是角色列表")
        choices = {entry["id"]: {tuple(row["id_list"]) for row in entry["rate_list"]}
                   for entry in reference[section]}
        if len(values) != len(choices):
            raise ValueError(f"{section} 必须保留全部已知角色")
        for entry in values:
            _fields(entry, ("id", "rate_list"))
            hero_id = entry["id"]
            valid = choices.pop(hero_id, None) if type(hero_id) is int else None
            if not valid:
                raise ValueError(f"{section} 包含未知或重复角色")
            rates = entry["rate_list"]
            if not isinstance(rates, list) or not 1 <= len(rates) <= len(valid):
                raise ValueError(f"{section} 的角色 {hero_id} 必须保留有效推荐")
            for row in rates:
                _fields(row, ("rate", "id_list"))
                _id_list(row["id_list"], "id_list")
                combo = tuple(row["id_list"])
                if combo not in valid or type(row["rate"]) is not int or not 0 <= row["rate"] <= 10000:
                    raise ValueError(f"{section} 的角色 {hero_id} 有未知组合或无效推荐率")
                valid.remove(combo)


def _validate(cmd, data):
    if cmd == 12097:
        _validate_recommendations(data)
    elif cmd == 30099:
        _validate_announcements(data)
    elif cmd == 40031:
        _fields(data, ("id_list",))
        _id_list(data["id_list"], "id_list", set(DEFAULTS[cmd]["id_list"]))
    elif cmd == 40035:
        _fields(data, ("sys_supend_list",))
        groups = data["sys_supend_list"]
        if not isinstance(groups, list) or len(groups) > 3:
            raise ValueError("sys_supend_list 最多包含三组")
        types = {1, 2, 3}
        for group in groups:
            if not isinstance(group, dict) or not {"type"} <= group.keys() <= {"type", "id_list"}:
                raise ValueError("暂停组必须包含 type，可选 id_list")
            kind = group["type"]
            if type(kind) is not int or kind not in types:
                raise ValueError("暂停组类型未知或重复")
            types.remove(kind)
            _id_list(group.get("id_list", []), "id_list")
    elif cmd == 12019:
        _fields(data, ("gift_limit",))
        if type(data["gift_limit"]) is not bool:
            raise ValueError("gift_limit 必须是布尔值")
    else:
        field, allowed = ("id_list", set(range(1, 12)) | {13, 14, 15, 16}) if cmd == 40021 else ("media_list", set(range(1, 8)))
        _fields(data, (field,))
        _id_list(data[field], field, allowed)


@lru_cache(maxsize=16)
def _compile(cmd, raw):
    if raw:
        data = json.loads(raw)
        _validate(cmd, data)
    else:
        data = _recommendation_defaults() if cmd == 12097 else DEFAULTS[cmd]
    payload = encode(f"sc_{cmd}", data)
    if not isinstance(payload, bytes):
        raise ValueError(f"sc_{cmd} 无法编码")
    pack_down(cmd, payload)
    return data, payload


def encode_override(cmd, data):
    raw = json.dumps(data, separators=(",", ":"))
    _compile(cmd, raw)
    return raw


def load_overrides(query, commands):
    keys = {f"{CONFIG_PREFIX}{cmd}": cmd for cmd in commands}
    if not keys:
        return {}
    slots = ",".join("?" for _ in keys)
    rows = query(f"SELECT key,value FROM server_global_config WHERE key IN ({slots})", tuple(keys))
    return {keys[row["key"]]: row["value"] for row in rows if row["value"]}


def _current(cmd, raw, query, uid):
    if cmd == 30099 and not raw and uid is not None:
        return _compile(cmd, json.dumps(_announcement_default(query, uid), ensure_ascii=False, separators=(",", ":")))
    return _compile(cmd, raw or None)


def build_payloads(db, commands, *, present=None, uid=None):
    commands = tuple(commands)
    overrides = load_overrides(db.query, commands)
    return {cmd: _current(cmd, overrides.get(cmd), db.query, uid)[1] for cmd in commands
            if present is None or cmd in present or cmd in overrides}


def describe(cmd, raw=None, *, query=None, uid=None):
    data, _ = _current(cmd, raw, query, uid)
    return {"cmd": cmd, "name": FRAME_NAMES[cmd], "overridden": bool(raw), "payload": data}


def save_override(db, cmd, raw, *, uid=None):
    result = describe(cmd, raw, query=db.query, uid=uid)
    db.set_system_config(f"{CONFIG_PREFIX}{cmd}", raw)
    return result
