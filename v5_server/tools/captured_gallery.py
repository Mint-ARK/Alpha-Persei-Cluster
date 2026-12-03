"""Import gallery history while retaining V5's current unlock rules."""

from collections import Counter
import json

from illustrated_listener import (
    IllustratedSyncService, _get_collect_picture_cfg, _get_hero_race_cfg, _get_valid_monster_ids,
)
from illustrated_story_service import CAPTURE_GALLERY_KIND, filter_captured_gallery_access
from worldview_service import valid_ids as worldview_ids


GALLERY_FIELDS = {
    "enemy_info": "enemy", "servant_info": "servant", "equip_info": "equip",
    "plot_info": "plot", "inbetweening_info": "inbetweening", "affix_info": "affix",
}
RULE_GATED_KINDS = {"plot", "inbetweening"}
EQUIP_POSITIONS = set(range(1, 7))


def restore_gallery_entries(db, uid, packet, story_history, gaps):
    # Materialize the local unlocks first so story_unlock projections take
    # their normal path before recorded read and claim flags are overlaid.
    IllustratedSyncService.sync_all_from_db(db, uid)
    known = {kind: set() for kind in GALLERY_FIELDS.values()}
    for row in db.query("SELECT kind,item_id FROM illustrated_cfg"):
        if row["kind"] in known:
            known[row["kind"]].add(row["item_id"])
    picture_cfg = _get_collect_picture_cfg()
    known.update(enemy=_get_valid_monster_ids(), affix=worldview_ids(), inbetweening=picture_cfg.keys())
    completed_stories = set(story_history)
    possible_pictures = {pid for pid, cfg in picture_cfg.items()
                         if cfg['params'] and cfg['params'][0] in completed_stories}
    plots, pictures = filter_captured_gallery_access(completed_stories, possible_pictures, picture_cfg)
    confirmed = {'plot': plots, 'inbetweening': pictures}
    verified_access = {kind: [] for kind in confirmed}
    local = {(row["kind"], row["item_id"]): row for row in db.query(
        "SELECT kind,item_id,complete_flag,pos_list_json FROM illustrated WHERE uid=?", (uid,))}

    counts = Counter()
    recovered_access = Counter()
    claimed = 0
    updates = []
    for field, kind in GALLERY_FIELDS.items():
        id_field = "suit" if kind == "equip" else "id"
        unique = {}
        conflicted = set()
        for row in packet.get(field, []):
            item_id = row[id_field]
            if item_id in unique and unique[item_id] != row:
                conflicted.add(item_id)
            unique[item_id] = row
        if conflicted:
            gaps.setdefault("conflicting_entries", {})[kind] = sorted(conflicted)
        for item_id, row in sorted(unique.items()):
            if item_id in conflicted:
                continue
            if item_id not in known[kind]:
                gaps.setdefault("unknown_entries", {}).setdefault(kind, []).append(item_id)
                continue
            viewed, received, times = row.get("is_view", 0), row.get("is_receive", 0), row.get("times", 0)
            if viewed not in (0, 1) or received not in (0, 1) or times < 0:
                gaps.setdefault("invalid_entries", {}).setdefault(kind, []).append(item_id)
                continue
            current = local.get((kind, item_id), {})
            active = kind not in RULE_GATED_KINDS or current.get("complete_flag", 0) != 0
            if item_id in confirmed.get(kind, ()):
                verified_access[kind].append(item_id)
                if not active:
                    recovered_access[kind] += 1
                active = True
            if not active:
                gaps.setdefault("awaiting_local_unlock", {}).setdefault(kind, []).append(item_id)
            positions = set(row.get("pos_list", []))
            if positions - EQUIP_POSITIONS:
                gaps.setdefault("invalid_equip_positions", {})[item_id] = sorted(positions - EQUIP_POSITIONS)
            positions = (positions & EQUIP_POSITIONS) | set(json.loads(current.get("pos_list_json") or "[]"))
            updates.append((uid, kind, item_id, times, int(viewed), int(received), int(active), json.dumps(sorted(positions))))
            counts[kind] += 1
            if kind == "inbetweening":
                claimed += int(received)

    db.executemany("INSERT INTO illustrated(uid,kind,item_id,times,is_view,is_receive,complete_flag,pos_list_json) "
                   "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(uid,kind,item_id) DO UPDATE SET "
                   "times=excluded.times,is_view=excluded.is_view,is_receive=excluded.is_receive, "
                   "complete_flag=excluded.complete_flag,pos_list_json=excluded.pos_list_json", updates)
    if any(verified_access.values()):
        db.execute("INSERT INTO ops_common(uid,kind,item_id,value_json) VALUES (?,?,'v1',?) "
                   "ON CONFLICT(uid,kind,item_id) DO UPDATE SET value_json=excluded.value_json",
                   (uid, CAPTURE_GALLERY_KIND, json.dumps(verified_access)))
    if packet.get("intelligence_reward"):
        gaps["intelligence_reward_records"] = len(packet["intelligence_reward"])
    return dict(gallery_entries=dict(counts), gallery_illustration_rewards_claimed=claimed,
                gallery_access_restored=dict(recovered_access))


def restore_race_rewards(db, uid, packet, gaps):
    by_race = _get_hero_race_cfg().get("by_race", {})
    claimed = {}
    for row in packet.get("hero_race_collect", []):
        race = row["race_type"]
        thresholds = {int(task["need"]) for task in by_race.get(str(race), [])}
        source = set(row.get("cnt_list", []))
        if unknown := source - thresholds:
            gaps.setdefault("unknown_race_reward_thresholds", {}).setdefault(race, []).extend(sorted(unknown))
        if source & thresholds:
            claimed.setdefault(race, set()).update(source & thresholds)
    db.executemany("INSERT INTO hero_race_collect(uid,race_type,received_cnt_list) VALUES(?,?,?) "
                   "ON CONFLICT(uid,race_type) DO UPDATE SET received_cnt_list=excluded.received_cnt_list",
                   [(uid, race, json.dumps(sorted(thresholds))) for race, thresholds in claimed.items()])
    return sum(map(len, claimed.values()))


def restore_captured_gallery(db, uid, snapshots, report):
    gaps = report["unmapped"]["gallery"] = {}
    story_history = snapshots.get(12001, {}).get('story_list', [])
    counts = restore_gallery_entries(db, uid, snapshots[52001], story_history, gaps) if 52001 in snapshots else {}
    if 52025 in snapshots:
        counts["gallery_race_rewards_claimed"] = restore_race_rewards(db, uid, snapshots[52025], gaps)
    return counts
