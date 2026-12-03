"""Convert an offline V3/V5 login capture into a new V5 test save."""

import argparse
from collections import Counter
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sys
import time

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))

from achievement_service import ACHIEVEMENT_STORIES, AchievementService
from tools.captured_account_extras import ACCOUNT_EXTRA_SNAPSHOTS, restore_account_extras
from tools.captured_activity_games import (
    ACTIVITY_GAME_SNAPSHOTS, restore_music_games, restore_pinball, restore_quanzhou, restore_sphero,
    restore_summer_pub, restore_vehicle_ball, restore_warchess,
)
from tools.captured_backhome import BACKHOME_SNAPSHOTS, restore_backhome
from tools.captured_gallery import restore_captured_gallery
from tools.captured_player_profile import restore_player_profile
from tools.captured_resident_modes import (
    RESIDENT_MODE_SNAPSHOTS, restore_admin_cat_explore, restore_ash_stages, restore_autochess, restore_autochess_collection,
    restore_osiris_study, restore_polyhedron, restore_resident_point_receipts, restore_tower,
)
from tools.captured_rewards import REWARD_SNAPSHOTS, restore_iteration_receipts, restore_reward_receipts, restore_signs
from tools.captured_stage_archives import restore_stage_archives
from tools.captured_tasks import restore_long_term_tasks, restore_newbie_rewards
from tools.captured_teams import restore_captured_teams
from codec import decode
from draw_service import DrawProbabilityRules, SLEEPING_CHILDREN, STANDARD_S_HEROES
from enchant_slots_util import normalize_enchant_slots
from hero_codec import is_hero_payload_candidate, normalize_relation_net
from lazy_timer import get_daily_5am_ts, get_weekly_mon_5am_ts
from login import load_login_push
from login_capture import BACKHOME_DETAIL_COMMAND, decode_backhome_detail, parse_login_stream, read_login_capture
from mail_service import MailService
from regression_service import LOGIN_COMMANDS as REGRESSION_SNAPSHOTS
from regression_service import MAIN_BOOLEAN_FIELDS, MAIN_INTEGER_FIELDS, RETURN_VERSION_IDS
from regression_service import TASK_TYPES as REGRESSION_TASK_TYPES
from save_generator import SaveOptions, build_save_workspace, validate_uid
from task_cycle_notifications import reset_activity_points, reset_task_progress
from transport import FrameParser, unpack_down
from trust_service import TrustService


SNAPSHOT_COMMANDS = {12009, 13009, 14009, 15009, 17009, 23009, 46011}
OPTIONAL_SNAPSHOTS = {
    11001, 12001, 16015, 28019, 30001, 30017, 32009, 34031, 50001, 52001, 52021, 52025, 53001,
    56001, 59011, 63005, 73001, 73007,
} | BACKHOME_SNAPSHOTS | ACCOUNT_EXTRA_SNAPSHOTS | set(REGRESSION_SNAPSHOTS) | RESIDENT_MODE_SNAPSHOTS | ACTIVITY_GAME_SNAPSHOTS | REWARD_SNAPSHOTS
RESOURCE_FAMILIES = {201: "DAILY", 203: "ENCHANT", 202: "EQUIP"}
# Native DrawPoolCfg pool types 1/2/3/6 that were verified against V5 groups.
# Legacy event pools can have separate guarantees even when they use the same ticket.
CAPTURE_DRAW_GROUPS = {
    10001: "hero_standard_70", 4080101: "hero_standard_70",
    10002: "weapon_servant_70",
    5000303: "hero_precision_70", 5020301: "hero_precision_70",
    5020302: "hero_precision_70", 5020303: "hero_precision_70",
    5020601: "hero_precision_90",
}
CAPTURE_DRAW_TARGETS = {4080101: STANDARD_S_HEROES, 10002: SLEEPING_CHILDREN}


def read_capture(path):
    if path.suffix.lower() != ".jsonl":
        return read_login_capture(path, allow_backhome=True)

    parser = FrameParser("down")
    login_started = False
    login_finished = False
    stream = bytearray()
    with path.open(encoding="utf-8-sig") as source:
        for line in source:
            if not line.strip():
                continue
            record = json.loads(line)
            if record["dir"] != "U->C":
                continue
            for frame in parser.feed(bytes.fromhex(record["hex"])):
                packet = unpack_down(frame)
                command = packet["cmd"]
                if command == 10043:
                    if login_started or decode(packet["payload"], "sc_10043").get("result") != 0:
                        raise ValueError("V3 记录须包含唯一一次成功的游戏登录")
                    login_started = True
                elif command == 10201:
                    if not login_started or login_finished:
                        raise ValueError("V3 记录中的登录结束帧无对应登录，或存在多次登录")
                    stream.extend(frame)
                    login_finished = True
                elif login_started and not login_finished:
                    stream.extend(frame)
    if not login_finished or parser.buf:
        raise ValueError("V3 记录的下行字节流不完整")
    raw = bytes(stream)
    return raw, parse_login_stream(raw)


def index_unique(rows, key, context):
    index = {}
    for row in rows:
        row_id = key(row)
        if row_id <= 0:
            raise ValueError(f"{context} 出现无效 ID {row_id}")
        if row_id in index and index[row_id] != row:
            raise ValueError(f"{context} 出现冲突记录 ID {row_id}")
        index[row_id] = row
    return index


def restore_inventory(db, uid, snapshots, report):
    currencies = snapshots[15009].get("currency_list", [])
    materials = snapshots[17009].get("material_list", [])
    timed = [row for row in materials if row.get("time_valid")]
    report["unmapped"]["timed_material_entries"] = len(timed)
    if timed:
        report["unmapped"]["timed_materials"] = timed
    counts = {}
    for table, rows in (("currency", currencies), ("material", [r for r in materials if not r.get("time_valid")])):
        entries = index_unique(rows, lambda row: row["id"], table)
        expected_currency = table == "currency"
        if any(row["num"] < 0 or db.is_currency(item_id) != expected_currency
               for item_id, row in entries.items()):
            raise ValueError(f"{table} 的物品类型或数量与本地规则冲突")
        db.execute(f"DELETE FROM {table} WHERE uid=?", (uid,))
        save = db.set_currency if expected_currency else db.set_material
        for item_id, row in entries.items():
            save(uid, item_id, row["num"])
        counts[table] = len(entries)
    # Retain the amount at capture. A zero anchor starts recovery at the first
    # local settlement and prevents the capture-to-import gap from granting stamina.
    db.execute("UPDATE currency SET last_fatigue_recover_time=0 WHERE uid=? AND id=4", (uid,))
    return counts


def restore_heroes_and_gear(db, uid, snapshots, report):
    packet = snapshots[14009]
    heroes = index_unique(packet.get("hero_info_list", []), lambda row: row["hero_base_info"]["id"], "修正者")
    equips = index_unique(snapshots[13009].get("equip_list", []), lambda row: row["equip_id"], "刻印")
    servants = index_unique(snapshots[46011].get("servant_list", []), lambda row: row["uid"], "钥从")
    favorites = set(packet.get("favorites", []))
    unknown = sorted(hero_id for hero_id in heroes if not is_hero_payload_candidate(hero_id))
    report["unmapped"].update(unconfigured_hero_ids=unknown,
                              equip_proposals=len(packet.get("proposal_list", [])))
    if not any(row.get("unlock") and hero_id not in unknown for hero_id, row in heroes.items()):
        raise ValueError("抓包里没有当前 V5 可下发的已解锁修正者")
    db.execute("DELETE FROM hero WHERE uid=?", (uid,))
    for uid_in_capture, row in servants.items():
        db.upsert("servant", uid, dict(id=uid_in_capture, prefab_id=row["id"], stage=row["stage"],
                                     owned=1, is_locked=row.get("is_locked", 0)), keys=("uid", "id"))
    for equip_id, row in equips.items():
        columns = {key: row[key] for key in ("prefab_id", "exp", "hero_id", "is_lock", "now_break_level",
                                             "race", "race_preview") if key in row}
        db.upsert("equip", uid, dict(id=equip_id, **columns,
                                   enchant_slots=json.dumps(normalize_enchant_slots(row.get("enchant_slot_list")))),
                  keys=("uid", "id"))

    skin_ids = set()
    temporary_skins = 0
    mission_count = 0
    for hero_id, row in heroes.items():
        base = row["hero_base_info"]
        weapon = base.get("weapon", {})
        trust = row.get("trust", {})
        equipment_slots = index_unique(row.get("equip", []), lambda item: item["pos"], "刻印槽位")
        slots = {pos: item["equip_id"] for pos, item in equipment_slots.items()}
        if any(pos > 6 for pos in slots):
            raise ValueError(f"修正者 {hero_id} 的刻印槽位超出当前 V5 支持范围")
        if any(eid and (eid not in equips or equips[eid].get("hero_id") != hero_id)
               for eid in slots.values()) or (weapon.get("servant_uid") or 0) not in (servants.keys() | {0}):
            raise ValueError(f"修正者 {hero_id} 的刻印或钥从引用无法对账")
        columns = {key: base[key] for key in ("level", "star", "exp", "break_level", "using_skin",
                                              "battle_using_skin", "weapon_module_level") if key in base}
        for column, key in (("skill_list", "skill"), ("using_astrolabe", "using_astrolabe"),
                            ("unlock_astrolabe", "unlock_astrolabe"), ("exclusive_skill_list", "exclusive_skill_list")):
            columns[column] = json.dumps(base.get(key, []))
        columns["skill_intensify"] = json.dumps([
            [entry["index"], entry["level"]]
            for entry in base.get("skill_intensify_attribute_list", [])
        ])
        # Zero is the empty mission marker in captured records.
        missions = [mission_id for mission_id in row.get("clear_mission_list", []) if mission_id > 0]
        columns["clear_mission_list"] = json.dumps(missions)
        mission_count += len(missions)
        db.upsert("hero", uid, dict(id=hero_id, **columns, weapon_exp=weapon.get("exp", 0),
                  weapon_break=weapon.get("breakthrough", 0), weapon_servant_uid=weapon.get("servant_uid", 0),
                  equip_slot=json.dumps(slots), unlock=row.get("unlock", 0), clear_times=row.get("clear_times", 0),
                  module_assignment=row.get("weapon_module_assignment", 0), is_favorite=int(hero_id in favorites),
                  trust_level=trust.get("level", 0), trust_exp=trust.get("exp", 0), trust_mood=trust.get("mood", 1),
                  relation_net=json.dumps(normalize_relation_net(trust.get("relation")))), keys=("uid", "id"))
        for skin in row.get("unlocked_skin", []):
            if skin.get("time"):
                temporary_skins += 1
            else:
                skin_ids.add(skin["skin_id"])

    for skin_id in sorted(skin_ids):
        db.upsert("player_skin_unlocked", uid, dict(skin_id=skin_id), keys=("uid", "skin_id"))
    report["unmapped"]["temporary_hero_skins"] = temporary_skins
    pieces = index_unique(packet.get("piece_list", []), lambda row: row["id"], "角色碎片")
    for row in pieces.values():
        db.upsert("hero_piece", uid, dict(hero_id=row["id"], num=row["num"]), keys=("uid", "hero_id"))
    archives = list(index_unique(packet.get("archives", []), lambda row: row["archive_id"], "角色档案").values())
    for row in archives:
        columns = {key: json.dumps(row[key], ensure_ascii=False) for key in (
            "text_list", "video_list", "gift_list", "selected_picture", "super_heart_link_list", "hero_story_list")
                   if key in row}
        db.upsert("hero_archive", uid, dict(archive_id=row["archive_id"], exp=row.get("exp", 0), **columns),
                  keys=("uid", "archive_id"))
    visible = sorted(hero_id for hero_id, row in heroes.items() if row.get("unlock") and hero_id not in unknown)
    db.upsert("game_user", uid, dict(board_hero=visible[0], show_hero=json.dumps(visible[:1])))
    return dict(heroes=len(heroes), visible_heroes=len(visible), equips=len(equips), servants=len(servants),
                skins=len(skin_ids), archives=len(archives), hero_pieces=len(pieces), hero_missions=mission_count)


def restore_trust_progress(db, uid, snapshots, report, now_ts):
    trust = TrustService.get_instance()
    counts = {}
    if 73001 in snapshots:
        skills = index_unique(snapshots[73001].get("info", {}).get("skill_list", []), lambda row: row["id"], "连携技能")
        unsupported_skills = []
        unsupported_conditions = set()
        counts.update(combo_skills=0, combo_conditions=0)
        for skill_id, row in skills.items():
            cfg = trust.combo_skill_cfg.get(skill_id)
            level = row.get("level", 0)
            if not cfg or not 1 <= level <= cfg["max_level"]:
                unsupported_skills.append(skill_id)
                continue
            progress = {}
            conditions = index_unique(row.get("progress_list", []), lambda item: item["id"], "连携条件")
            for condition_id, item in conditions.items():
                times = item.get("times", 0)
                if condition_id not in trust.combo_skill_level_cfg or times < 0:
                    unsupported_conditions.add(condition_id)
                elif times:
                    progress[condition_id] = times
            db.upsert("combo_skill_state", uid, dict(skill_id=skill_id, level=level,
                      progress_json=json.dumps(progress), update_ts=now_ts), keys=("uid", "skill_id"))
            counts["combo_skills"] += 1
            counts["combo_conditions"] += len(progress)
        if unsupported_skills or unsupported_conditions:
            report["unmapped"].update(combo_skill_ids=sorted(unsupported_skills),
                                      combo_condition_ids=sorted(unsupported_conditions))
    if 73007 in snapshots:
        recorded = set(snapshots[73007].get("got_reward_id_list", []))
        compatible = recorded & trust.current_relation_stories.keys()
        for story_id in sorted(compatible):
            db.mark_claimed(uid, "relation_story", story_id, now_ts)
        counts["relation_story_rewards_claimed"] = len(compatible)
        if recorded - compatible:
            report["unmapped"]["relation_story_reward_ids"] = sorted(recorded - compatible)
    return counts


def restore_chapters(db, uid, frames, report, catalog):
    entries = [row for frame in frames if frame["cmd"] == 24009
               for row in decode(frame["payload"], "sc_24009").get("user_chapter_list", [])]
    latest = index_unique(entries, lambda row: row["id"], "剧情进度")
    unknown = sorted(stage_id for stage_id in latest if str(stage_id) not in catalog)
    report["unmapped"]["unconfigured_chapter_stage_ids"] = unknown
    for stage_id, row in latest.items():
        if stage_id in unknown:
            continue
        meta = catalog[str(stage_id)]
        table = "stage_sub" if meta["category"] in ("SUB_PLOT", "CHESS_STORY") else "chapter"
        db.upsert(table, uid, dict(id=stage_id, chapter_id=meta["chapter_id"], name=meta["name"],
                  category=meta["category"], max_star=meta["max_star"], stamina_need=meta.get("stamina_need", 0),
                  clear_times=row["clear_times"], star_list=json.dumps(row.get("star_list", []))), keys=("uid", "id"))
        if row["clear_times"] > 0 and (meta.get("is_story") or table == "stage_sub"):
            db.upsert("story_unlock", uid, dict(story_id=stage_id, name=meta["name"], unlock_flag=1),
                      keys=("uid", "story_id"))
    return len(latest) - len(unknown)


def restore_resource_stages(db, uid, frames, report, catalog):
    rows = [row for frame in frames if frame["cmd"] == 25009
            for row in decode(frame["payload"], "sc_25009").get("daily_battle_list", [])]
    by_id = index_unique(rows, lambda row: row["id"], "资源关卡进度")
    batches = dict.fromkeys(RESOURCE_FAMILIES, 0)
    unsupported = []
    for stage_id, row in sorted(by_id.items()):
        family = stage_id // 10000
        meta = catalog.get(str(stage_id))
        if family not in RESOURCE_FAMILIES or not meta or meta["category"] != RESOURCE_FAMILIES[family]:
            unsupported.append(stage_id)
            continue
        db.upsert("chapter", uid, dict(id=stage_id, chapter_id=meta["chapter_id"], name=meta["name"],
                  category=meta["category"], max_star=meta["max_star"], stamina_need=meta.get("stamina_need", 0),
                  clear_times=row["clear_times"]), keys=("uid", "id"))
        batches[family] += 1
    report["unmapped"]["unconfigured_resource_stage_ids"] = unsupported
    report["resource_stage_batches"] = batches
    return sum(batches.values())


def restore_daily_weekly_tasks(db, uid, packets, report, now_ts, activity_packet=None):
    rows = [row for packet in packets for row in packet.get("assignment_list", [])]
    definitions = {row["task_id"]: row for row in db.query(
        "SELECT task_id, task_type, name FROM task_cfg WHERE task_type IN (5,6)")}
    snapshots = [row for row in rows if row["id"] in definitions]
    report["unmapped"]["other_task_records"] = len(rows) - len(snapshots)
    daily_start = get_daily_5am_ts(now_ts)
    weekly_start = get_weekly_mon_5am_ts(now_ts)
    expiry = {6: daily_start + 86400, 5: weekly_start + 7 * 86400}
    captured_at = report.get("capture_timestamp")
    has_capture_clock = captured_at is not None and 0 < captured_at <= now_ts
    current = {
        6: has_capture_clock and get_daily_5am_ts(captured_at) == daily_start,
        5: has_capture_clock and get_weekly_mon_5am_ts(captured_at) == weekly_start,
    }
    if not current[6]:
        reset_task_progress(db, uid, "task_type=6", expiry[6], (6001,))
    if not current[5]:
        reset_task_progress(db, uid, "task_type=5", expiry[5])
    activity_points = restore_activity_points(db, uid, activity_packet, report, current)
    retained = [row for row in snapshots if current[definitions[row["id"]]["task_type"]]
                and (not row.get("expired_timestamp") or row["expired_timestamp"] > now_ts)]
    tasks = index_unique(({key: row[key] for key in ("id", "progress", "complete_flag")} for row in retained),
                         lambda row: row["id"], "日常周常任务")
    counts = Counter({5: 0, 6: 0})
    for task_id, row in tasks.items():
        if row["progress"] < 0 or row["complete_flag"] < 0:
            raise ValueError(f"任务 {task_id} 的进度或领取标记无效")
        definition = definitions[task_id]
        task_type = definition["task_type"]
        claimed = bool(row["complete_flag"])
        db.upsert("task", uid, dict(task_id=task_id, name=definition["name"], task_type=task_type,
                  progress=row["progress"], complete_flag=int(claimed), expired_ts=expiry[task_type],
                  claimed_ts=now_ts if claimed else 0), keys=("uid", "task_id"))
        counts[task_type] += 1

    # Both restored and reset state belong to the current local cycle. The timer
    # inherits these anchors when no watermark exists yet.
    if not current[6] or counts[6] or 1 in activity_points:
        db.upsert("game_user", uid, dict(last_daily_task_refresh_ts=daily_start))
        db.execute("UPDATE user_timer_watermark SET last_daily_5am_ts=? WHERE uid=?", (daily_start, uid))
    if not current[5] or counts[5] or 3 in activity_points:
        db.upsert("game_user", uid, dict(last_weekly_task_refresh_ts=weekly_start))
        db.execute("UPDATE user_timer_watermark SET last_weekly_mon_ts=? WHERE uid=?", (weekly_start, uid))
    report["periodic_tasks"] = dict(capture_clock_valid=has_capture_clock, same_game_day=current[6],
                                    same_game_week=current[5], skipped_task_records=len(snapshots) - len(retained))
    return dict(daily_tasks=counts[6], weekly_tasks=counts[5], activity_point_types=len(activity_points))


def restore_activity_points(db, uid, packet, report, current):
    cfg = json.loads((SERVER / "activity_pt_cfg.json").read_text(encoding="utf-8"))
    rows = (packet or {}).get("pt_list", [])
    points = index_unique(rows, lambda row: row["activity_pt_id"], "活跃度")
    periods = {1: 6, 3: 5}
    report["unmapped"]["other_activity_point_ids"] = sorted(points.keys() - periods.keys())
    unknown_thresholds = {}
    restored = set()
    for pt_id, task_type in periods.items():
        config = cfg[str(pt_id)]
        if not current[task_type]:
            # The score currency is also present in the inventory snapshot.
            reset_activity_points(db, uid, pt_id, config["item_id"])
            continue
        if pt_id not in points:
            continue
        row = points[pt_id]
        total = row["active_point"]
        claimed = set(row.get("get_id_list", []))
        if total < 0 or any(value <= 0 for value in claimed):
            raise ValueError(f"活跃度 {pt_id} 的积分或已领档位无效")
        eligible = set(config["target"])
        if claimed - eligible:
            unknown_thresholds[pt_id] = sorted(claimed - eligible)
        db.upsert("activity_pt", uid, dict(activity_pt_id=pt_id, active_point=total,
                  get_id_list=json.dumps(sorted(claimed & eligible))), keys=("uid", "activity_pt_id"))
        db.set_currency(uid, config["item_id"], total)
        restored.add(pt_id)
    report["unmapped"]["unknown_activity_point_thresholds"] = unknown_thresholds
    return restored


def restore_achievements(db, uid, packet, report):
    AchievementService(db).init_user_achievements(uid)
    known = {row["achievement_id"] for row in db.query(
        "SELECT achievement_id FROM achievement WHERE uid=?", (uid,))}
    entries = index_unique(packet.get("achievement_list", []), lambda row: row["id"], "成就")
    updates = []
    for achievement_id in sorted(entries.keys() & known):
        row = entries[achievement_id]
        progress, claimed, achieved_at = row["progress"], row["complete_flag"], row.get("achieve_time", 0)
        if min(progress, claimed, achieved_at) < 0:
            raise ValueError(f"成就 {achievement_id} 的进度、领取标记或完成时间无效")
        updates.append((progress, int(bool(claimed)), achieved_at, uid, achievement_id))
    db.executemany("UPDATE achievement SET progress=?,complete_flag=?,achieve_time=? "
                   "WHERE uid=? AND achievement_id=?", updates)
    stories = list(dict.fromkeys(packet.get("story_line", [])))
    read_ids = [story_id for story_id in stories if story_id in ACHIEVEMENT_STORIES]
    extra = json.loads(db.get("users", uid)["extra"] or "{}")
    extra["achievement_story_read"] = read_ids
    db.upsert("users", uid, dict(extra=json.dumps(extra, ensure_ascii=False)))
    report["unmapped"]["unknown_achievement_ids"] = sorted(entries.keys() - known)
    report["unmapped"]["unknown_achievement_story_ids"] = sorted(set(stories) - ACHIEVEMENT_STORIES.keys())
    return dict(achievements=len(updates), read_achievement_stories=len(read_ids))


def restore_special_letters(db, uid, packet, report, now_ts):
    entries = index_unique(packet.get("letter_list", []), lambda row: row["id"], "修正者信件")
    catalog = MailService()._LETTER_BY_ID
    rows = [(uid, lid, int(catalog[lid].get("hero_id") or 0), int(letter.get("is_viewed", False)), now_ts)
            for lid, letter in entries.items() if lid in catalog]
    # Preserve per-letter flags without the interactive same-hero read cascade.
    db.executemany("INSERT INTO letter_special (uid,letter_id,hero_id,is_viewed,update_ts) "
                   "VALUES (?,?,?,?,?) ON CONFLICT(uid,letter_id) DO UPDATE SET "
                   "hero_id=excluded.hero_id,is_viewed=excluded.is_viewed,update_ts=excluded.update_ts", rows)
    report["unmapped"]["unknown_special_letter_ids"] = sorted(entries.keys() - catalog.keys())
    return dict(special_letters=len(rows), read_special_letters=sum(row[3] for row in rows))


def restore_draw_state(db, uid, packet, report, now_ts):
    entries = index_unique(packet.get("draw_info_list", []), lambda row: row["id"], "卡池")
    catalog = {row["pool_id"] for row in db.query("SELECT pool_id FROM draw_pool")}
    counters_by_group = {}
    unmapped = report["unmapped"]["draw_state"] = dict(
        unmapped_pool_ids=[], invalid_group_counters={}, conflicting_group_counters={},
        unrestored_up_ids={}, up_change_counts={}, new_pool_ids=[],
        account_flags={key: value for key, value in packet.items() if key != "draw_info_list"},
    )
    targets = 0
    for pid, entry in sorted(entries.items()):
        group = CAPTURE_DRAW_GROUPS.get(pid) if pid in catalog else None
        if group is None:
            unmapped["unmapped_pool_ids"].append(pid)
        else:
            counters_by_group.setdefault(group, {})[pid] = entry.get("ssr_draw_times", 0)
        target = entry.get("up", 0)
        if group and pid in CAPTURE_DRAW_TARGETS and (target == 0 or target in CAPTURE_DRAW_TARGETS[pid]):
            db.upsert("draw_state", uid, dict(pool_id=pid, pool_group=group, up_id=target),
                      keys=("uid", "pool_id"))
            targets += int(target != 0)
        elif target:
            unmapped["unrestored_up_ids"][pid] = target
        if entry.get("up_times"):
            unmapped["up_change_counts"][pid] = entry["up_times"]
        if entry.get("is_new"):
            unmapped["new_pool_ids"].append(pid)

    groups = 0
    for group, counters in sorted(counters_by_group.items()):
        limit = DrawProbabilityRules.default_for(group).validate_for(group)
        if any(not 0 <= value < limit for value in counters.values()):
            unmapped["invalid_group_counters"][group] = counters
            continue
        values = set(counters.values())
        if len(values) != 1:
            unmapped["conflicting_group_counters"][group] = counters
            continue
        since_ssr = values.pop()
        db.upsert("draw_group_state", uid, dict(pool_group=group, since_ssr=since_ssr, update_ts=now_ts),
                  keys=("uid", "pool_group"))
        groups += 1
    return dict(draw_pity_groups=groups, draw_selected_targets=targets)


def restore_battlepass(db, uid, packet, report, now_ts, res_version):
    from operations import _get_battlepass_cfg
    from paid_entitlement_service import project_battlepass_claims
    from res_version_manager import get_version_config

    pay_level = packet.get("pay_level", 0)
    if pay_level not in (0, 201, 202):
        raise ValueError(f"战令开通档位无效：{pay_level}")
    source_id = packet.get("battlepass_list_id", 0)
    target_id = int(get_version_config(res_version)["battlepass_list_id"])
    cfg = _get_battlepass_cfg()
    lists = cfg.get("lists", {})
    types = cfg.get("types", {})
    source_tiers = types.get(str(lists.get(str(source_id), {}).get("battlepass_type")), [])
    target_tiers = types.get(str(lists.get(str(target_id), {}).get("battlepass_type")), [])
    if not target_tiers:
        raise ValueError(f"V5 战令 {target_id} 缺少奖励配置")
    supported = {tier["id"] for tier in source_tiers[:len(target_tiers)]}
    recorded = {(row["id"], row.get("is_pay", 0)) for row in packet.get("receive_info", [])}
    accepted = {(entry_id, track) for entry_id, track in recorded if entry_id in supported and track in (0, 1)}
    received = project_battlepass_claims([dict(id=i, is_pay=track) for i, track in sorted(accepted)], source_id, target_id)
    week = get_weekly_mon_5am_ts(now_ts)
    next_week = week + 7 * 86400
    db.upsert("battlepass", uid, dict(battlepass_list_id=target_id, pay_level=pay_level, is_start=1,
              weekly_gain_exp=0, start_timestamp=week, end_timestamp=next_week, next_refresh_timestamp=next_week,
              receive_info=json.dumps(received), update_ts=now_ts))
    report["battlepass"] = dict(source_list_id=source_id, local_list_id=target_id, pay_level=pay_level,
                               experience=db.get_item_num(uid, 14), source_weekly_exp=packet.get("weekly_gain_exp", 0))
    if recorded - accepted:
        report["unmapped"]["battlepass_reward_flags"] = sorted(recorded - accepted)
    return len(received)


def restore_regression(db, uid, snapshots, task_packets, report, now_ts):
    """Retain the captured activity window and receipts without granting anything."""
    main = snapshots.get(62011, {})
    flags = snapshots.get(62019, {})
    discount = snapshots.get(62015)
    captured_at = report['capture_timestamp']
    end_ts = main.get('end_timestamps', 0)
    if not end_ts or not main.get('return_vs_id') or not captured_at:
        if main or discount or any(flags.values()):
            report['unmapped']['regression'] = 'missing_confirmed_activity_window'
        return {}

    definitions = {row['task_id']: row['task_type'] for row in db.query(
        'SELECT task_id,task_type FROM task_cfg') if row['task_type'] in REGRESSION_TASK_TYPES}
    tasks = {}
    conflicting = set()
    for packet in task_packets:
        for row in packet.get('assignment_list', ()):
            task_id = row['id']
            if task_id not in definitions:
                continue
            snapshot = dict(id=task_id, task_type=definitions[task_id], progress=row.get('progress', 0),
                            complete_flag=row.get('complete_flag', 0), expired_timestamp=row.get('expired_timestamp', 0))
            if task_id in tasks and tasks[task_id] != snapshot:
                conflicting.add(task_id)
            tasks[task_id] = snapshot
    for task_id in conflicting:
        tasks.pop(task_id)

    state = {field: main.get(field, 0) for field in MAIN_INTEGER_FIELDS}
    state.update({field: int(bool(main.get(field))) for field in MAIN_BOOLEAN_FIELDS})
    state.update({field: int(bool(flags.get(field))) for field in ('other_sign', 'draw_over_sign')})
    state.update(end_ts=end_ts, received_sign_list=json.dumps(main.get('received_sign_list', [])),
                 discount_json=json.dumps(discount) if discount else None,
                 task_snapshot=json.dumps([tasks[tid] for tid in sorted(tasks)]),
                 captured_at=captured_at, update_ts=now_ts)
    db.upsert('regression', uid, state)
    report['regression'] = dict(end_timestamps=end_ts, active_at_capture=end_ts > captured_at,
                                active_at_import=end_ts > now_ts, supported_version=state['return_vs_id'] in RETURN_VERSION_IDS,
                                captured_task_rows=len(tasks),
                                conflicting_task_ids=sorted(conflicting))
    return dict(regression_snapshots=1, regression_task_snapshots=len(tasks))


def convert_capture(capture, master, uid, output=None):
    raw, frames = read_capture(capture)
    detail = None
    if frames[-1]["cmd"] == BACKHOME_DETAIL_COMMAND:
        detail = decode_backhome_detail(frames.pop()["payload"])
    occurrences = Counter(frame["cmd"] for frame in frames)
    invalid = sorted(cmd for cmd in SNAPSHOT_COMMANDS if occurrences[cmd] != 1)
    if invalid:
        raise ValueError(f"这些核心快照须各出现一次：{invalid}")
    snapshots = {}
    conflicting_optional = set()
    invalid_regression = set()
    for frame in frames:
        cmd = frame["cmd"]
        if cmd not in SNAPSHOT_COMMANDS | OPTIONAL_SNAPSHOTS or cmd in conflicting_optional or cmd in invalid_regression:
            continue
        try:
            data = decode(frame["payload"], f"sc_{cmd}")
            if cmd in REGRESSION_SNAPSHOTS and data.get("_errors"):
                raise ValueError("Malformed regression snapshot")
        except (ValueError, TypeError, IndexError):
            if cmd not in REGRESSION_SNAPSHOTS:
                raise
            invalid_regression.add(cmd)
            snapshots.pop(cmd, None)
            continue
        if cmd in snapshots and snapshots[cmd] != data:
            conflicting_optional.add(cmd)
            del snapshots[cmd]
        else:
            snapshots[cmd] = data
    profile = snapshots[23009]
    level = snapshots[12009]["user_level"]
    options = SaveOptions(level=level, skip_intro=True, skip_feature_guides=True)
    handled_commands = snapshots.keys() | {11015, 24009, 25009, 28001, 60201, 10201}
    if occurrences[24043]:
        handled_commands.update((24043, 24045))
    capture_timestamp = decode(frames[-1]["payload"], "sc_10201").get("timestamp") or None
    report = dict(scope="core_snapshot", frames=len(frames) + int(detail is not None), stream_sha256=hashlib.sha256(raw).hexdigest(),
                  capture_timestamp=capture_timestamp,
                  uid=uid, unmapped={"conflicting_optional_snapshots": sorted(conflicting_optional)},
                  unsupported_commands=sorted(occurrences.keys() - handled_commands))
    if invalid_regression:
        report["unmapped"]["invalid_regression_snapshots"] = sorted(invalid_regression)
    if 30001 in snapshots:
        report["unmapped"]["mail_inbox_summary"] = snapshots[30001]
    catalog = json.loads((SERVER / "stage_meta.json").read_text(encoding="utf-8"))["stages"]
    now_ts = int(time.time())
    workspace, save_plan = build_save_workspace(options, uid, master=master, now=now_ts)
    with closing(workspace) as db:
        template = Counter(row[1] for row in load_login_push(db))
        missing = sorted((SNAPSHOT_COMMANDS | {24009}) - template.keys())
        if missing or template[10201] != 1:
            raise ValueError(f"参考库需要唯一的登录结束帧及所有核心快照，缺少命令：{missing}")
        with db.transaction():
            counts = restore_inventory(db, uid, snapshots, report)
            if 34031 in snapshots:
                counts["battlepass_rewards_claimed"] = restore_battlepass(
                    db, uid, snapshots[34031], report, now_ts, save_plan["resource_version"])
            counts["support_mails"] = len(save_plan["mail_ids"])
            counts["collected_birthday_mails"] = MailService(db).seed_collected_birthday_mail(uid, now_ts)
            counts.update(restore_heroes_and_gear(db, uid, snapshots, report))
            if snapshots.keys() & {73001, 73007}:
                counts.update(restore_trust_progress(db, uid, snapshots, report, now_ts))
            if detail is not None or snapshots.keys() & BACKHOME_SNAPSHOTS:
                counts.update(restore_backhome(db, uid, snapshots, report, now_ts, detail=detail))
                missing_backhome_slots = sorted((snapshots.keys() & BACKHOME_SNAPSHOTS) - template.keys())
                if missing_backhome_slots:
                    report["unmapped"]["missing_backhome_login_slots"] = missing_backhome_slots
            if snapshots.keys() & ACCOUNT_EXTRA_SNAPSHOTS:
                counts.update(restore_account_extras(db, uid, snapshots, report, now_ts))
            if 50001 in snapshots or 63005 in snapshots:
                counts.update(restore_captured_teams(db, uid, snapshots, report))
                missing_team_slots = sorted((snapshots.keys() & {50001, 63005}) - template.keys())
                if missing_team_slots:
                    report["unmapped"]["missing_team_login_slots"] = missing_team_slots
            if 32009 in snapshots:
                counts.update(restore_player_profile(db, uid, snapshots[32009], report, now_ts))
                if not template[32009]:
                    report["unmapped"]["missing_profile_login_slot"] = True
            if 16015 in snapshots:
                counts.update(restore_draw_state(db, uid, snapshots[16015], report, now_ts))
            counts["chapter_stages"] = restore_chapters(db, uid, frames, report, catalog)
            counts["resource_stages"] = restore_resource_stages(db, uid, frames, report, catalog)
            gaps = report["unmapped"]
            if 41001 in snapshots:
                counts.update(restore_tower(db, uid, snapshots[41001], catalog, gaps))
            if 89201 in snapshots:
                counts.update(restore_autochess(db, uid, snapshots[89201], gaps, capture_timestamp))
            if 90051 in snapshots:
                counts.update(restore_autochess_collection(db, uid, snapshots[90051], gaps, now_ts))
            if 18001 in snapshots:
                counts.update(restore_polyhedron(db, uid, snapshots[18001], report, now_ts, save_plan["resource_version"]))
            if 67001 in snapshots:
                counts.update(restore_admin_cat_explore(db, uid, snapshots[67001], report, now_ts))
            if 68171 in snapshots:
                counts.update(restore_osiris_study(db, uid, snapshots[68171], gaps, now_ts))
            if 68181 in snapshots:
                counts.update(restore_ash_stages(db, uid, snapshots[68181], gaps, now_ts))
            point_packets = [decode(frame["payload"], "sc_60201") for frame in frames if frame["cmd"] == 60201]
            counts.update(restore_resident_point_receipts(db, uid, point_packets, gaps, now_ts))
            if 56001 in snapshots:
                finished = sorted({key for key in snapshots[56001].get("client_finished_red_dot", [])
                                   if 0 < key <= 0xffffffff})
                db.seed_red_dot_finished(uid, finished)
                counts["finished_red_points"] = len(finished)
            task_packets = [decode(frame["payload"], "sc_28001") for frame in frames if frame["cmd"] == 28001]
            counts.update(restore_daily_weekly_tasks(db, uid, task_packets, report, now_ts, snapshots.get(28019)))
            counts.update(restore_newbie_rewards(db, uid, snapshots.get(59011), report, now_ts))
            counts.update(restore_long_term_tasks(db, uid, task_packets, report, now_ts,
                          activity_packet=snapshots.get(11001), res_version=save_plan["resource_version"]))
            if snapshots.keys() & {83016, 83017, 83020}:
                histories = [decode(frame["payload"], "sc_51001") for frame in frames if frame["cmd"] == 51001]
                counts.update(restore_sphero(db, uid, snapshots, histories, report, now_ts))
            for cmd, restore in ((89011, restore_summer_pub), (89401, restore_pinball)):
                if cmd in snapshots and not snapshots[cmd].get("_errors"):
                    counts.update(restore(db, uid, snapshots[cmd]))
            if 89701 in snapshots and not snapshots[89701].get("_errors"):
                counts.update(restore_vehicle_ball(db, uid, snapshots[89701], now_ts))
            if snapshots.keys() & {61047, 83124}:
                counts.update(restore_music_games(db, uid, snapshots, gaps, now_ts))
            if 49001 in snapshots:
                counts.update(restore_warchess(db, uid, snapshots[49001], gaps))
            if snapshots.keys() & {28801, 28837, 79601}:
                counts.update(restore_quanzhou(db, uid, snapshots, gaps, now_ts))
            sign_packets = [decode(frame["payload"], "sc_11015") for frame in frames if frame["cmd"] == 11015]
            counts.update(restore_signs(db, uid, snapshots, sign_packets, report, now_ts, save_plan["resource_version"]))
            counts.update(restore_reward_receipts(db, uid, snapshots, report, now_ts))
            counts.update(restore_iteration_receipts(db, uid, snapshots, report, now_ts))
            counts.update(restore_regression(db, uid, snapshots, task_packets, report, now_ts))
            if 53001 in snapshots:
                counts.update(restore_achievements(db, uid, snapshots[53001], report))
            if 30017 in snapshots:
                counts.update(restore_special_letters(db, uid, snapshots[30017], report, now_ts))
                if not template[30017]:
                    report["unmapped"]["missing_special_letter_login_slot"] = True
            if 52021 in snapshots:
                illustrations = snapshots[52021].get("id_list", [])
                if any(value <= 0 for value in illustrations):
                    raise ValueError("过场图设置包含无效 ID")
                db.upsert("loading_set", uid, dict(id_list=json.dumps(illustrations), update_ts=now_ts))
                counts["loading_illustrations"] = len(illustrations)
            db.upsert("users", uid, dict(nick=profile["nick"], level=level, exp=profile["total_exp"],
                      hero_num=counts["visible_heroes"], plot_progress=profile.get("plot_progress", 0),
                      is_changed_nick=profile.get("is_changed_nick", 0),
                      change_nick_times=profile.get("system_change_nick_times", 0)))
            db.set_system_config("save.profile", "capture_import_v1")
            # V5 emits fresh gateway and game acknowledgements on their own connections.
            db.execute("DELETE FROM login_push WHERE cmd IN (10039, 10043)")
            # Archive red points come only from the captured account's state.
            db.execute("DELETE FROM login_push WHERE cmd=24045")
            if occurrences[24043]:
                report["stage_archives"] = restore_stage_archives(
                    db, uid, frames, report["stream_sha256"], imported_skuld="skuld_missions" in counts,
                )
            else:
                report["unmapped"]["missing_stage_archive_snapshot"] = True
            if 52001 in snapshots or 52025 in snapshots:
                counts.update(restore_captured_gallery(db, uid, snapshots, report))
                if 52025 in snapshots and not template[52025]:
                    report["unmapped"]["missing_race_rewards_login_slot"] = True
            # Completion must carry the local server clock even if the reference
            # template recorded this frame as static.
            # sc_12001 corroborates gallery access only. It has its own gameplay consumer.
            dynamic_commands = (snapshots.keys() - {11001, 12001, *REGRESSION_SNAPSHOTS}) | {10201, 11015, 28001, 28019, 30001, 30003, 30017, 30021, 32009, 50001, 52025, 63005}
            for command in sorted(dynamic_commands):
                db.execute("UPDATE login_push SET dynamic=1, payload=X'', payload_json=NULL WHERE cmd=?", (command,))
            db.execute("UPDATE login_push SET payload=X'', payload_json=NULL WHERE cmd=24009")
            report["restored_rows"] = counts
            db.set_system_config("save.capture_import", json.dumps(report, ensure_ascii=False))
        if db.query("PRAGMA integrity_check")[0]["integrity_check"] != "ok":
            raise ValueError("转换后的内存库完整性检查失败")
        report["integrity"] = "ok"
        if output is not None:
            report["backup"] = db.export_new_save(output)
            report["output"] = str(output.resolve())
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description="离线预览登录归档转库，或另存为独立 V5 测试档")
    parser.add_argument("capture", type=Path, help="V3 JSONL、旧版 hex JSON 或登录下行 BIN，可含同连接的后宅详情")
    parser.add_argument("--master", required=True, type=Path, help="只读 V5 参考库，提供目录及登录模板")
    parser.add_argument("--uid", required=True, type=validate_uid, help="新测试档使用的本地 UID")
    parser.add_argument("--output", type=Path, help="新的 DB 路径，省略时只做内存预览")
    args = parser.parse_args(argv)
    if args.output is not None and (args.output.suffix.lower() != ".db" or args.output.exists()):
        parser.error("请指定尚未使用的 DB 输出路径")
    try:
        result = convert_capture(args.capture, args.master, args.uid, args.output)
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"转库失败：{exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
