"""Save-scoped game tools available to an AI chat turn."""

import json
import logging
import re
import unicodedata
from functools import lru_cache
from itertools import chain
from pathlib import Path

from ai_activity import mail_record
from inventory_service import InventoryService, ItemType
from mail_service import MailService, gm_mail_attachment_restriction


logger = logging.getLogger(__name__)
_ROOT = Path(__file__).resolve().parent
_MAX_STACK = 2_147_483_647
_UNIQUE = {ItemType.HERO, ItemType.SKIN, ItemType.SCENE, ItemType.COSMETIC, ItemType.FURNITURE_SUIT}
# Inventory.tsx hides these entries before users can add attachments to a draft.
# Mail-specific exclusions, including historical items, are checked by the GM rule.
_HIDDEN_INVENTORY_IDS = frozenset({
    3, 7, 8, 9, 10, 11, 13, 48, 49, 50, 51, 52, 58, 59,
    62, 63, 64, 65, 66, 67, 68, 69, 78, 81, 83, 84, 85,
    4002, 6000, 53004, 53005, 53009, 53018,
})
_HIDDEN_INVENTORY_RANGES = (
    (31100, 31199), (31500, 31599), (32001, 32018), (33101, 33105),
    (34001, 34099), (34100, 34153), (34501, 34517),
    (35002, 35005), (35101, 35106), (36434, 36443),
)
_HERO_EXP = (40101, 40102, 40103, 40104)
_SIGIL_EXP = (40801, 40802, 40803)
_WEAPON_EXP = (40201, 40202, 40203)
_HERO_BREAK = (40411, 40412, 40413, 40414, 40415)
_WEAPON_BREAK = (40501, 40502, 40503, 40504)
_TRANSITION = (41301, 41302, 41303)
_SEARCH_ALIASES = {
    "体力": (20001, 20002, 20003), "体力药": (20001, 20002, 20003),
    "抽卡券": (5, 38, 19), "金币": (2,),
    "狗粮": _HERO_EXP + _SIGIL_EXP, "经验": _HERO_EXP + _SIGIL_EXP,
    "高级狗粮": (40103, 40803, 40104, 40102, 40802, 40101, 40801),
    "角色经验": _HERO_EXP, "角色狗粮": _HERO_EXP,
    "刻印经验": _SIGIL_EXP, "刻印狗粮": _SIGIL_EXP,
    "武器经验": _WEAPON_EXP, "武器狗粮": _WEAPON_EXP,
    "公会经验": (), "精确经验包": (),
    "突破": _HERO_BREAK + _WEAPON_BREAK + _TRANSITION,
    "角色突破": _HERO_BREAK, "武器突破": _WEAPON_BREAK, "跃迁": _TRANSITION,
}
_OVERRIDE_ALIASES = {
    1: ("辉",), 2: ("金币",), 20001: ("小号体力药", "小号冷却剂"),
    20002: ("中号体力药", "中号冷却剂"), 20003: ("大号体力药", "大号冷却剂"),
}
_SEARCH_ALIASES.update({alias: (item_id,) for item_id, aliases in _OVERRIDE_ALIASES.items() for alias in aliases})
_NUMBER = r"[0-9]+[万亿]?|[零〇一二两三四五六七八九十百千万亿]+"
_NUMBER_TAIL = r"(?![0-9零〇一二两三四五六七八九十百千万亿.])"
_MARKERS = r"[个份瓶张件本盒枚组支]"
_DIGITS = dict(zip("零一二三四五六七八九", range(10))) | {"两": 2, "〇": 0}
_UNITS = {"十": 10, "百": 100, "千": 1000}
_NON_REQUEST = re.compile(r"不要|不用|别发|别送|别给|无需|不必|示例|比如|如果|假设|引用|怎么|怎样|如何|提到|说明格式")
_REQUEST = re.compile(r"给我|寄给我|发我|发给我|送我|我(?:想)?要|请(?:发|寄|送|给)|(?:发|寄|送).{0,8}邮件|来.{0,8}[个张瓶份]")
_CONTINUE = re.compile(r"^(?:确认(?:发送|寄出)?|就是这个数量|按刚才(?:说的)?(?:发|寄|送|给我)?)[。！!\s]*$")


def _tool(name, description, properties, required):
    return {"name": name, "description": description, "parameters": {
        "type": "object", "properties": properties, "required": required, "additionalProperties": False,
    }}


STRING = {"type": "string"}
INTEGER = {"type": "integer"}
TOOLS = [
    _tool("search_mail_catalog", "从当前存档按物品名、ID、角色或换装描述查询可邮寄物品。返回正式名称、物品 ID 和默认数量上限。",
          {"query": STRING, "category": {"type": "string", "description": "可选，例如 material、skin、hero、currency。"}}, ["query"]),
    _tool("get_self_character_assets", "查询你在当前存档对应的角色形态、解锁状态、当前换装及可邮寄换装。玩家说‘你’或‘你的衣服’时使用。",
          {}, []),
    _tool("get_cultivation_guide", "查询当前角色的养成状态与实际规则，用于计算玩家需要的材料。",
          {"topic": {"type": "string", "enum": ["hero_breakthrough", "hero_level", "hero_skill", "weapon", "sigils"]}}, ["topic"]),
    _tool("send_game_mail", "给本轮玩家实际寄一封游戏邮件。自由拟写标题和正文。文字信附件为空；道具使用已核实的 ID，并采用玩家明确指定的数量。仅在明确指定且数量超默认上限时填写放行标记和原话。等待工具结果确认后再自然回复。",
          {"title": STRING, "content": STRING, "attachments": {"type": "array", "items": {
              "type": "object", "properties": {"id": INTEGER, "number": INTEGER,
                  "player_specified": {"type": "boolean"}, "user_specified_reason": STRING},
              "required": ["id", "number"], "additionalProperties": False,
          }}}, ["title", "content", "attachments"]),
]


@lru_cache(maxsize=1)
def _catalog_metadata():
    def load(name, key):
        rows = json.loads((_ROOT / name).read_text(encoding="utf-8-sig"))
        return {int(row[key]): row for row in rows}
    return load("all_skins_data.json", "sid"), load("data/heroes_catalog.json", "id")


def _default_limit(item_id, kind, name):
    if kind in _UNIQUE:
        return 1
    if item_id in (5, 19, 38) or "探测凭证" in name or "探测券" in name:
        return 10
    return {1: 2000, 2: 500_000, 20001: 20, 20002: 20, 20003: 20, 40301: 2000}.get(item_id, 100)


def _allowed_row(db, row):
    item_id = int(row["id"])
    item_type = row.get("type")
    catalog_name = (row.get("name") or "").strip()
    if type(item_type) is not int or item_type == 17 or item_id in _HIDDEN_INVENTORY_IDS:
        return None
    if any(start <= item_id <= end for start, end in _HIDDEN_INVENTORY_RANGES):
        return None
    if "道具" in catalog_name or (item_type == 5 and "测试" in catalog_name):
        return None
    if (200000 <= item_id <= 600000 and item_type != 7) or gm_mail_attachment_restriction(db, item_id):
        return None
    skins, heroes = _catalog_metadata()
    skin, hero = skins.get(item_id, {}), heroes.get(item_id, {})
    name = (skin.get("name") or hero.get("official_name") or catalog_name).strip()
    if not name or "底片" in catalog_name or "底片" in name:
        return None
    kind = InventoryService.classify_item(db, item_id)
    result = {"id": item_id, "name": name, "category": kind, "default_max": _default_limit(item_id, kind, name)}
    if skin:
        result.update(hero_id=skin.get("hero_id"), hero_name=skin.get("hero_name"), desc=skin.get("desc"))
    return result


def _lookup(db, item_id):
    rows = db.query("SELECT id,name,type FROM item_catalog WHERE id=?", (item_id,))
    return _allowed_row(db, rows[0]) if rows else None


def _normal(text):
    return unicodedata.normalize("NFKC", text).casefold().strip()


def _search_alias_ids(term):
    matches = [alias for alias in _SEARCH_ALIASES if alias == term or (len(alias) > 1 and alias in term)]
    # A specific alias such as 武器经验 takes precedence over the contained 经验.
    return [item_id for alias in matches if not any(alias != other and alias in other for other in matches)
            for item_id in _SEARCH_ALIASES[alias]]


def search_mail_catalog(db, query, category=None):
    if not isinstance(query, str) or not query.strip() or len(query) > 96:
        raise ValueError("请提供物品名称、描述或 ID，最多 96 字")
    if category is not None and (not isinstance(category, str) or len(category) > 24):
        raise ValueError("分类无效")
    category = _normal(category) if category else None
    term = _normal(query)
    term = re.sub(r"^#(?=[0-9]+$)", "", term)
    by_id = term.isascii() and term.isdecimal()
    if by_id:
        ids = [int(term)] if len(term) <= 10 and int(term) <= _MAX_STACK else []
        rows = []
    else:
        ids = _search_alias_ids(term)
        # Static metadata supplies names for permanent skins missing them in item_catalog.
        skins, heroes = _catalog_metadata()
        parts = re.findall(r"[^\s,，、]+", term)
        if len(parts) == 1 and term.endswith("常服") and len(term) > 2:
            parts = [term[:-2], "常服"]
        for item_id, meta in (*skins.items(), *heroes.items()):
            labels = " ".join(str(meta.get(field) or "") for field in ("name", "title", "official_name", "hero_name", "desc"))
            if parts and all(part in _normal(labels) for part in parts):
                ids.append(item_id)
        literal = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        rows = db.query("SELECT id,name,type FROM item_catalog WHERE name LIKE ? ESCAPE '\\' "
                        "ORDER BY CASE WHEN name=? THEN 0 ELSE 1 END,id", (f"%{literal}%", term))
    matches = {}
    candidates = chain((_lookup(db, item_id) for item_id in dict.fromkeys(ids)),
                       (_allowed_row(db, row) for row in rows))
    for result in candidates:
        if not result or category not in (None, "all", result["category"]):
            continue
        item_id = result["id"]
        if not by_id and result["category"] == ItemType.EQUIP and item_id // 1000 % 10:
            continue
        matches.setdefault(item_id, result)
        if len(matches) > 12:
            break
    return {"items": list(matches.values())[:12], "has_more": len(matches) > 12}


def get_self_character_assets(db, uid, character):
    ids = [int(value) for value in str(character.get("hero_ids") or "").split(",") if value.strip().isdecimal()]
    if not ids:
        return {"forms": [], "skins": []}
    marks = ",".join("?" for _ in ids)
    roster = {row["id"]: row for row in db.query(
        f"SELECT id,unlock,level,break_level,using_skin,weapon_exp,weapon_break FROM hero WHERE uid=? AND id IN ({marks})",
        (uid, *ids))}
    dorm = {row["hero_id"]: row["skin_id"] for row in db.query(
        f"SELECT hero_id,skin_id FROM backhome_hero WHERE uid=? AND hero_id IN ({marks})", (uid, *ids))}
    owned = {row["skin_id"] for row in db.query("SELECT skin_id FROM player_skin_unlocked WHERE uid=?", (uid,))}
    skins, heroes = _catalog_metadata()
    forms = []
    for hero_id in ids:
        state = roster.get(hero_id, {})
        forms.append({"id": hero_id, "name": heroes.get(hero_id, {}).get("official_name") or character.get("char_name"),
                      "unlocked": state.get("unlock") == 1, "level": state.get("level"), "break_level": state.get("break_level"),
                      "using_skin": state.get("using_skin"), "dorm_skin": dorm.get(hero_id),
                      "weapon_exp": state.get("weapon_exp"), "weapon_break": state.get("weapon_break"),
                      "mailable": _lookup(db, hero_id) is not None})
    forms.sort(key=lambda form: form["unlocked"])
    variants = []
    for skin_id, skin in skins.items():
        if skin.get("hero_id") in ids:
            item = _lookup(db, skin_id)
            if item:
                variants.append({**item, "owned": skin_id in owned})
    return {"forms": forms, "skins": variants}


def get_cultivation_guide(db, uid, character, topic):
    import equip_service
    import hero_service

    forms = get_self_character_assets(db, uid, character)["forms"]
    result = {"topic": topic, "forms": forms}
    if topic in ("hero_breakthrough", "hero_level"):
        races = {row["race"] for form in forms for row in db.query(
            "SELECT race FROM hero_cfg WHERE hero_id=?", (form["id"],))}
        result["breakthroughs"] = [row for race in sorted(races) for row in db.query(
            "SELECT race,break_times,user_level,max_level,cost_gold,cost FROM hero_break_cfg WHERE race=? ORDER BY break_times", (race,))]
        if topic == "hero_level":
            result["exp_items"] = hero_service.EXP_ITEMS
            result["level_exp"] = db.query("SELECT level,hero_exp_need FROM game_level_setting WHERE hero_exp_need>0 ORDER BY level")
    elif topic == "hero_skill":
        result.update(material_id=40301, costs=hero_service.SKILL_COSTS)
    elif topic == "weapon":
        result.update(exp_items=hero_service.WEAPON_MAT_EXP, growth=hero_service._get_weapon_growth_rules(),
                      transition_talent_costs=hero_service.TRANSITION_TALENT_COST)
    elif topic == "sigils":
        result.update(exp_items=equip_service.EQUIP_EXP_ITEMS, break_refunds=equip_service.BREAK_MAT_RETURN,
                      exp_gold_ratio=equip_service.EQUIP_STRENGTHEN_GOLD_RATIO,
                      enchant_by_tier=equip_service.ENCHANT_REFRESH_COSTS,
                      enchant_locked=equip_service.ENCHANT_LOCKED_COST,
                      enchant_directional=equip_service.ENCHANT_DIRECTIONAL_COST,
                      reconstruct=equip_service.RACE_REFRESH_COST)
    else:
        raise ValueError("养成主题无效")
    return result


def _number(value):
    if value[-1] in "万亿" and value[:-1].isascii() and value[:-1].isdecimal():
        return _number(value[:-1]) * (10_000 if value[-1] == "万" else 100_000_000)
    if value.isascii():
        return int(value) if len(value) <= 10 else 0
    if re.search(r"[百千万亿][一二两三四五六七八九]$", value):
        return 0
    total = section = digit = 0
    for char in value:
        if char in _DIGITS:
            digit = _DIGITS[char]
        elif char in _UNITS:
            section += (digit or 1) * _UNITS[char]
            digit = 0
        elif char == "万":
            total += (section + digit) * 10_000
            section = digit = 0
        elif char == "亿":
            total = (total + section + digit) * 100_000_000
            section = digit = 0
    return total + section + digit


def _player_quantity(text, item):
    request = re.split(r"正文|邮件内容|标题|主题|信里(?:写|说|提到)", _normal(text), maxsplit=1)[0]
    request = re.sub(r"(?<=[0-9]),(?=[0-9]{3}(?:[^0-9]|$))", "", request)
    if not _REQUEST.search(request) or _NON_REQUEST.search(request):
        return None
    name = _normal(item["name"])
    aliases = {str(item["id"]), name, name.replace("·", ""), *_OVERRIDE_ALIASES.get(item["id"], ())}
    counts = set()
    for alias in aliases:
        token = re.escape(alias)
        marker = rf"(?:{_MARKERS}|[×x*])"
        if alias.isdecimal():
            token = rf"(?<![0-9])(?:id\s*:?\s*)?{token}(?![0-9])"
        elif item["id"] in (1, 2):
            marker += "?"
        before = rf"(?<![0-9.\-+])({_NUMBER})\s*{marker}\s*{token}"
        after = rf"{token}\s*(?:[×x*:]|数量[:：]?)\s*({_NUMBER}){_NUMBER_TAIL}"
        inline = rf"{token}\s*({_NUMBER})\s*{_MARKERS}"
        for clause in re.split(r"[。！？!?，,；;\n]", request):
            if _REQUEST.search(clause) or re.search(r"附件", clause):
                for pattern in (before, after, inline):
                    counts.update(_number(value) for value in re.findall(pattern, clause))
    return next(iter(counts)) if len(counts) == 1 else None


class ChatGameTools:
    def __init__(self, db, uid, character, user_msg_id, user_text, recent_user_texts=()):
        self.db, self.uid, self.character = db, uid, character
        self.user_msg_id = user_msg_id
        self.user_text, self.recent_user_texts = user_text, recent_user_texts
        self.mail_result = None
        self.tool_trace = []

    def run(self, name, arguments):
        try:
            if not isinstance(arguments, dict):
                raise ValueError("工具参数必须是 JSON 对象")
            if name == "search_mail_catalog":
                value = search_mail_catalog(self.db, **arguments)
            elif name == "get_self_character_assets" and not arguments:
                value = get_self_character_assets(self.db, self.uid, self.character)
            elif name == "get_cultivation_guide":
                value = get_cultivation_guide(self.db, self.uid, self.character, **arguments)
            elif name == "send_game_mail":
                value = self.send_mail(**arguments)
            else:
                raise ValueError("工具名称或参数不受支持")
            result = {"ok": True, **value}
        except (TypeError, ValueError) as exc:
            result = {"ok": False, "error": str(exc)}
        except Exception:
            logger.exception("AI 游戏工具失败 name=%s", name)
            result = {"ok": False, "error": "服务端未完成该操作"}
        self.tool_trace.append({"name": name[:64], "ok": result["ok"]})
        return result

    def send_mail(self, title, content, attachments):
        if self.mail_result:
            return {**self.mail_result, "already_sent": True}
        for field, value, limit in (("标题", title, 64), ("正文", content, 500)):
            if not isinstance(value, str) or not value.strip() or len(value) > limit or re.search(r"[<>\x00-\x08\x0b-\x1f\x7f]", value):
                raise ValueError(f"邮件{field}格式无效")
        if "\n" in title or not isinstance(attachments, list) or len(attachments) > 50:
            raise ValueError("邮件标题或附件数量无效")
        verified = {}
        evidence = self.user_text
        if _CONTINUE.fullmatch(_normal(evidence)) and self.recent_user_texts:
            evidence = self.recent_user_texts[-1]
        for row in attachments:
            if not isinstance(row, dict) or set(row) - {"id", "number", "player_specified", "user_specified_reason"}:
                raise ValueError("附件参数无效")
            item_id, count = row.get("id"), row.get("number")
            if (type(item_id) is not int or not 1 <= item_id <= _MAX_STACK or item_id in verified
                    or type(count) is not int or not 1 <= count <= _MAX_STACK):
                raise ValueError("附件 ID 重复，或数量超出可表示范围")
            item = _lookup(self.db, item_id)
            if not item:
                raise ValueError(f"物品 {item_id} 不在可邮寄目录")
            if item["category"] in _UNIQUE and count != 1:
                raise ValueError(f"{item['name']}只能发 1 个")
            explicit_count = _player_quantity(evidence, item)
            if explicit_count is not None and explicit_count != count:
                raise ValueError(f"{item['name']}的数量与玩家明确要求不符")
            if count > item["default_max"]:
                reason = row.get("user_specified_reason")
                if (row.get("player_specified") is not True or not isinstance(reason, str) or not reason.strip()
                        or explicit_count != count):
                    raise ValueError(f"{item['name']}默认最多 {item['default_max']} 个。仅在玩家明确指定该物品和数量时才可携带放行标记。")
            if item["category"] not in _UNIQUE and self.db.get_item_num(self.uid, item_id) + count > _MAX_STACK:
                raise ValueError(f"{item['name']}发放后将超出可表示范围")
            verified[item_id] = {
                "id": item_id, "number": count, "name": item["name"],
                "category": item["category"], "player_specified": explicit_count == count,
            }
        record, created = MailService.get_instance().send_ai_chat_mail(
            self.db, self.uid, self.character["char_id"], self.user_msg_id, title.strip(), content.strip(),
            list(verified.values()), self.character.get("char_name") or "修正者",
        )
        self.mail_result = {"status": "sent", **mail_record(record)}
        if created:
            try:
                from server_net import push_mail_notice
                push_mail_notice(self.uid, expected_db=self.db)
            except Exception:
                logger.warning("AI 邮件已入库，在线通知失败 uid=%s mail_id=%s", self.uid, record["mail_id"])
        return self.mail_result
