"""Restore the account-owned portion of a captured sc_32009 profile."""

import json

from peripheral_service import PeripheralService, skin_to_hero_id
from profile_rules import project_pure_mode, validate_modules
from sticker_wall_rules import load_rules, load_suits, owned_assets, projected_pages, read_extra


CARD_LISTS = (
    ("icon_list", "portrait", "portraits"),
    ("icon_frame_list", "icon_frame", "frames"),
    ("chat_bubble_list", "bubble", "bubbles"),
    ("information_background_list", "card_bg", "card_bgs"),
    ("tag_info_list", "title", "tags"),
)
STICKER_LISTS = (
    ("all_sticker_list", "sticker", "stickers"),
    ("all_background_list", "sticker_bg", "backgrounds"),
    ("all_foreground_list", "sticker_fg", "foregrounds"),
)
SELECTIONS = (
    ("icon", "cur_portrait", "portrait"),
    ("icon_frame", "cur_icon_frame", "icon_frame"),
    ("chat_bubble", "cur_bubble", "bubble"),
    ("information_background_id", "cur_card_bg", "card_bg"),
    ("poster_background_id", "cur_scene", "scene"),
    ("sticker_background", "cur_sticker_bg", "sticker_bg"),
)
# PlayerTools.MakeRandomModeData encodes the mode in tens and enable in units.
RANDOM_MODES = {0, 1, 10, 11, 20, 21}


def permanent_entries(entries, known, field, gaps):
    result = {}
    for entry in entries:
        item_id = entry["id"]
        if item_id not in known:
            gaps["unknown_assets"].setdefault(field, []).append(item_id)
        elif entry.get("lasted_time"):
            gaps["timed_assets"].setdefault(field, []).append(item_id)
        else:
            obtained = entry.get("obtain_time", 0)
            result[item_id] = max(obtained, result.get(item_id, 0))
    return result


def restore_random_preferences(entries, heroes_and_skins, scenes, extra, gaps):
    valid_targets = {1: heroes_and_skins, 2: scenes}
    seen = set()
    for entry in entries:
        kind = entry["random_type"]
        mode = entry.get("random_model", 0)
        if kind not in valid_targets or kind in seen or mode not in RANDOM_MODES:
            gaps.setdefault("invalid_random_settings", []).append(kind)
            continue
        seen.add(kind)
        source = list(dict.fromkeys(entry.get("random_list", [])))
        selected = [item for item in source if item in valid_targets[kind]]
        if selected != source or (mode % 10 and not selected):
            gaps.setdefault("adjusted_random_lists", []).append(kind)
        settings = dict(random_model=mode if selected else mode - mode % 10, random_list=selected)
        for flag in ("show_hero_dressing_scene", "routine_hero_dressing_scene"):
            settings[flag] = int(bool(entry.get(flag)))
        for key, value in settings.items():
            extra.setdefault(key, {})[str(kind)] = value


def restore_player_profile(db, uid, packet, report, now_ts):
    service = PeripheralService(db)
    rules = load_rules()
    gaps = report["unmapped"]["profile"] = dict(unknown_assets={}, timed_assets={}, selections={})
    catalogs = {kind: service.get_valid_decorations(category) for _, kind, category in CARD_LISTS}
    catalogs.update({kind: set(rules[category]) for _, kind, category in STICKER_LISTS})
    catalogs.update(game_icon=service.GAME_ICON_IDS, scene=service.get_valid_decorations("scenes"))
    cards = []
    for field, kind in [(f, k) for f, k, _ in CARD_LISTS] + [("game_icon", "game_icon")]:
        entries = permanent_entries(packet.get(field, []), catalogs[kind], field, gaps)
        cards.extend((uid, kind, item) for item in entries)
    for field, kind, _ in STICKER_LISTS:
        source = set(packet.get(field, []))
        if unknown := sorted(source - catalogs[kind]):
            gaps["unknown_assets"][field] = unknown
        cards.extend((uid, kind, item) for item in sorted(source & catalogs[kind]))
    db.executemany("INSERT INTO player_card(uid,kind,item_id,obtained) VALUES (?,?,?,1) "
                   "ON CONFLICT(uid,kind,item_id) DO UPDATE SET obtained=1", cards)

    scenes = permanent_entries(packet.get("poster_background_list", []), catalogs["scene"],
                               "poster_background_list", gaps)
    db.executemany("INSERT INTO user_scene(uid,scene_id,lasted_time,obtain_time,update_ts) VALUES(?,?,0,?,?) "
                   "ON CONFLICT(uid,scene_id) DO UPDATE SET lasted_time=0, "
                   "obtain_time=excluded.obtain_time, update_ts=excluded.update_ts",
                   [(uid, scene_id, obtained, now_ts) for scene_id, obtained in scenes.items()])
    visible_scenes = {row["id"] for row in service.get_scene_entries(uid)} & catalogs["scene"]
    extra = read_extra(db, uid)
    settings = {}
    for field, column, kind in SELECTIONS:
        value = packet.get(field, 0)
        if value and value in catalogs[kind] and service.check_asset_ownership(uid, kind, value):
            settings[column] = value
        elif value:
            gaps["selections"][field] = value
    if "cur_scene" in settings:
        extra["active_scene_id"] = settings["cur_scene"]
    if "cur_sticker_bg" in settings:
        extra["sticker_show_page"] = settings["cur_sticker_bg"]

    heroes = {row["id"]: row["using_skin"] for row in db.query(
        "SELECT id,using_skin FROM hero WHERE uid=? AND unlock=1", (uid,))}
    looks = set(heroes)
    looks.update(row["skin_id"] for row in db.query("SELECT skin_id FROM player_skin_unlocked WHERE uid=?", (uid,))
                 if skin_to_hero_id(row["skin_id"]) in heroes)
    board = packet.get("poster_girl", 0)
    if board in looks:
        hero = board if board in heroes else skin_to_hero_id(board)
        skin = board if board != hero else heroes[hero]
        settings["board_hero"] = hero
        extra.update(active_board_hero=hero, active_board_skin=skin if skin in looks else hero)
    elif board:
        gaps["selections"]["poster_girl"] = board
    show = list(dict.fromkeys(packet.get("heroes", [])))
    accepted_show = [hero for hero in show if hero in heroes][:3]
    settings["show_hero"] = json.dumps(accepted_show)
    if show != accepted_show:
        gaps["selections"]["heroes"] = [hero for hero in show if hero not in accepted_show]
    db.upsert("game_user", uid, settings)

    tags = list(dict.fromkeys(packet.get("used_tag_list", [])))
    extra["profile_tags"] = [tag for tag in tags if tag in catalogs["title"]
                            and service.check_asset_ownership(uid, "title", tag)][:3]
    if tags != extra["profile_tags"]:
        gaps["selections"]["used_tag_list"] = [tag for tag in tags if tag not in extra["profile_tags"]]
    wall = packet.get("sticker_show_info", [])
    owned = owned_assets(db.query("SELECT kind,item_id,obtained FROM player_card WHERE uid=?", (uid,)), rules)
    pages = projected_pages({"sticker_show_info": wall}, owned, rules)
    extra["sticker_show_info"] = pages
    if pages != wall:
        gaps["adjusted_sticker_pages"] = [row["page_id"] for row in wall if row not in pages]
    rewards = set(packet.get("admitted_suit_reaward_list", []))
    suits = load_suits()
    extra["sticker_suit_rewarded"] = sorted(rewards & suits.keys())
    if unknown_suits := sorted(rewards - suits.keys()):
        gaps["unknown_sticker_suits"] = unknown_suits

    if "table_setting" in packet:
        extra["pure_mode"] = project_pure_mode(packet["table_setting"])
        if extra["pure_mode"] != packet["table_setting"]:
            gaps["adjusted_pure_mode"] = True
    if "table_setting_module" in packet:
        try:
            extra["table_modules"] = validate_modules(packet["table_setting_module"])
        except ValueError:
            gaps["invalid_table_modules"] = True
    restore_random_preferences(packet.get("random_info", []), looks, visible_scenes, extra, gaps)
    gaps["ignored_social_fields"] = [key for key in ("likes", "info_list", "today_send_like") if packet.get(key)]
    user = dict(sign=packet.get("sign", ""), extra=json.dumps(extra, ensure_ascii=False))
    for column, field in (("portrait", "cur_portrait"), ("icon_frame", "cur_icon_frame")):
        if field in settings:
            user[column] = settings[field]
    db.upsert("users", uid, user)
    return dict(profile_decorations=len(cards), profile_scenes=len(scenes), profile_sticker_pages=len(pages),
                profile_sticker_suits_claimed=len(extra["sticker_suit_rewarded"]))
