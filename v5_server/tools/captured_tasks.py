"""Restore task history and reward receipts from login snapshots."""

from collections import Counter
import json

from activity_content_service import (
    CAPTURED_ACTIVITY_TASK_TYPES, CAPTURED_TASK_ACTIVITY_KEY, activity_is_open,
)
from lazy_timer import get_daily_5am_ts
from new_player_service import CAPTURED_NEWBIE_CLOSED_TIME, CAPTURED_NEWBIE_REWARDS_KEY, config as new_player_config


LONG_TERM_TYPES = {3, 10, 801, 802, 803, 804, 903, 905}
RESIDENT_TYPES = {1006, 1007}
PERIODIC_TYPES = {5, 6}


def settle_earlier_plot_phases(db, uid, packet, source, plot_tasks, now_ts, gaps):
    phase = packet.get("newbie_phase", 0)
    visible = {tid: row for tid, row in source.items() if tid in plot_tasks}
    if not visible:
        return 0
    if (not any(plot_tasks[tid]["phase"] == phase and plot_tasks[tid]["condition"] == 500 for tid in visible)
            or any(plot_tasks[tid]["phase"] > phase
                   or (plot_tasks[tid]["phase"] < phase and not row.get("complete_flag"))
                   for tid, row in visible.items())):
        gaps["unconfirmed_plot_phase"] = phase
        return 0

    # The full snapshot only exposes the current chapter. Close prior phases
    # using that cursor, without synthesizing battle clears or granting rewards.
    settled = [tid for tid, task in plot_tasks.items() if task["phase"] < phase and tid not in visible]
    db.executemany("INSERT OR IGNORE INTO claim_ledger(uid,kind,key_id,claim_ts) VALUES (?,'task',?,?)",
                   [(uid, tid, now_ts) for tid in settled])
    existing = {row["task_id"] for row in db.query("SELECT task_id FROM task WHERE uid=? AND task_type=3", (uid,))}
    db.executemany("UPDATE task SET progress=MAX(progress,?),complete_flag=1,claimed_ts=? WHERE uid=? AND task_id=?",
                   [(plot_tasks[tid]["need"], now_ts, uid, tid) for tid in settled if tid in existing])
    return len(settled)


def restore_long_term_tasks(db, uid, task_packets, report, now_ts, *, activity_packet=None, res_version=None):
    full = [packet for packet in task_packets if packet.get("send_type", 0) == 0]
    if not full:
        return {}
    gaps = report["unmapped"]["tasks"] = {}
    if any(packet != full[0] for packet in full[1:]):
        gaps["conflicting_full_snapshots"] = len(full)
        return {}

    packet = full[0]
    if packet.get("_errors"):
        gaps["invalid_full_snapshot"] = True
        return {}
    rows = packet.get("assignment_list", [])
    appearances = Counter(row["id"] for row in rows)
    source = {row["id"]: row for row in rows if appearances[row["id"]] == 1}
    if repeated := sorted(tid for tid, count in appearances.items() if count > 1):
        gaps["repeated_tasks"] = repeated
    definitions = {row["task_id"]: row for row in db.query(
        "SELECT task_id,task_type,name,activity_id FROM task_cfg")}
    seeded = {row["task_id"] for row in db.query("SELECT task_id FROM task WHERE uid=?", (uid,))}
    config = new_player_config()
    native_tasks = {int(tid): task for tid, task in config["tasks"].items()}
    noob = config["noob"]
    noob_types = set(noob["noob_advance_task_type"])
    if db.get_system_config(CAPTURED_NEWBIE_REWARDS_KEY):
        noob_types.add(noob["noob_task_type"])
    # Official snapshots include progress in later tiers. Claim handlers enforce
    # the level and previous-tier requirements using live state.
    captured_at = report.get("capture_timestamp")
    daily_start = get_daily_5am_ts(now_ts)
    same_day = captured_at and get_daily_5am_ts(captured_at) == daily_start
    source_activities, local_activities = {}, {}
    if captured_at and activity_packet and not activity_packet.get("_errors"):
        from generator import get_activity_list
        activities = activity_packet.get("activity_list", [])
        activity_counts = Counter(a["activity_id"] for a in activities)
        source_activities = {a["activity_id"]: a for a in activities if activity_counts[a["activity_id"]] == 1}
        local_activities = {a["activity_id"]: a for a in get_activity_list(db, uid, res_version, now_ts=now_ts)}

    counts = Counter()
    deferred = Counter()
    scoped_activities = set()
    claimed = 0
    for tid, row in sorted(source.items()):
        definition = definitions.get(tid)
        kind = definition["task_type"] if definition else None
        if kind in PERIODIC_TYPES:
            continue
        progress = row.get("progress", 0)
        flag = row.get("complete_flag", 0)
        expiry = row.get("expired_timestamp", 0)
        if progress < 0 or flag < 0 or expiry < 0:
            gaps.setdefault("invalid_task_history", []).append(tid)
            continue
        allowed = not expiry and (kind in LONG_TERM_TYPES
                  or (kind in noob_types and native_tasks.get(tid, {}).get("type") == kind)
                  or (kind in RESIDENT_TYPES and tid in seeded))
        if kind in CAPTURED_ACTIVITY_TASK_TYPES and tid in seeded and (kind != 3001 or same_day):
            aid = definition["activity_id"]
            source_act, local_act = source_activities.get(aid), local_activities.get(aid)
            if (activity_is_open(source_act, captured_at) and activity_is_open(source_act, now_ts)
                    and activity_is_open(local_act, now_ts)
                    and source_act.get("template") == local_act.get("template")
                    and (not expiry or expiry > max(captured_at, now_ts))):
                deadlines = [ts for ts in (expiry, source_act.get("stop_time")) if ts]
                if kind == 3001:
                    deadlines.append(daily_start + 86400)
                # Preserve zero for a permanent receipt. Closed local activity
                # scope still blocks claims even when the record has no deadline.
                if deadlines:
                    if local_act.get("stop_time"):
                        deadlines.append(local_act["stop_time"])
                    expiry = min(deadlines)
                allowed = True
                scoped_activities.add(aid)
        if not allowed:
            deferred[kind if kind is not None else "unknown"] += 1
            continue
        db.upsert("task", uid, dict(task_id=tid, task_type=kind, name=definition["name"], progress=progress,
                  expired_ts=expiry, complete_flag=int(bool(flag)), claimed_ts=0), keys=("uid", "task_id"))
        if flag:
            db.claim_task(uid, tid, now_ts=now_ts)
            claimed += 1
        counts[kind] += 1

    plot_tasks = {tid: t for tid, t in native_tasks.items() if t["type"] == 3}
    settled = settle_earlier_plot_phases(db, uid, packet, source, plot_tasks, now_ts, gaps)
    if plot_tasks:
        from plot_progress_service import sync_plot_chapter
        phase, _ = sync_plot_chapter(db, uid)
        gaps["source_plot_phase"] = packet.get("newbie_phase")
        gaps["local_plot_phase"] = phase
    if deferred:
        gaps["deferred_task_types"] = dict(deferred)
    if scoped_activities:
        db.set_system_config(CAPTURED_TASK_ACTIVITY_KEY, json.dumps(sorted(scoped_activities)))
    if counts[3001]:
        db.upsert("game_user", uid, dict(last_daily_task_refresh_ts=daily_start))
        db.execute("UPDATE user_timer_watermark SET last_daily_5am_ts=? WHERE uid=?", (daily_start, uid))
    restored = sum(counts.values())
    report["unmapped"]["other_task_records"] -= restored
    return dict(long_term_tasks=restored, long_term_tasks_claimed=claimed,
                long_term_tasks_by_type=dict(counts), earlier_plot_tasks_settled=settled)


def restore_newbie_rewards(db, uid, snapshot, report, now_ts):
    """Restore the original window and earned receipts independently of recharge."""
    cfg = new_player_config()
    captured_at = report["capture_timestamp"] or 0
    snapshot = snapshot or {}
    version = snapshot.get("version_id")
    trigger = snapshot.get("trigger_time", 0)
    deadline = snapshot.get("completed_time", 0)
    phase = snapshot.get("max_phase", 0)
    sign = snapshot.get("newbie_sign", {})
    sign_count = sign.get("now_sign_times", 0)
    last_sign = sign.get("last_sign_timestamp", 0)
    noob = cfg["noob"]
    phases = [task["phase"] for task in cfg["tasks"].values() if task["type"] == noob["noob_task_type"]]
    if (snapshot.get("_errors") or version != cfg["noob_version"]
            or not 0 < trigger <= captured_at <= now_ts or deadline and deadline <= trigger
            or not 0 <= phase <= max(phases) or not 0 <= sign_count <= len(noob["noob_sign"])
            or sign_count and (not trigger or not trigger <= last_sign <= min(captured_at, deadline or captured_at))
            or not sign_count and last_sign):
        if snapshot and (trigger or snapshot.get("_errors")):
            report["unmapped"]["newbie_reward_snapshot"] = "unsupported_or_invalid"
        # The Lua home view expects a versioned initializer. A zero deadline
        # means unfinished, so an unrecorded activity needs an elapsed deadline.
        db.upsert("newbie_activity", uid, dict(completed_time=CAPTURED_NEWBIE_CLOSED_TIME, trigger_time=0,
                  version_id=cfg["noob_version"], max_phase=0, now_sign_times=0, last_sign_ts=0, update_ts=now_ts))
        db.execute("DELETE FROM task WHERE uid=? AND task_type=?", (uid, noob["noob_task_type"]))
        report["newbie_activity"] = dict(state="not_recorded")
        return {}

    db.upsert("newbie_activity", uid, dict(version_id=version, trigger_time=trigger, completed_time=deadline,
              max_phase=phase, now_sign_times=sign_count, last_sign_ts=last_sign, update_ts=now_ts))
    db.set_system_config(CAPTURED_NEWBIE_REWARDS_KEY, "1")
    report["newbie_activity"] = dict(state="closed" if deadline and deadline <= now_ts else "open",
                                    trigger_time=trigger, completed_time=deadline)
    levels = set(snapshot.get("newbie_level_reward", {}).get("received_level_list", []))
    points = set(snapshot.get("got_pt_id_list", []))
    known_levels = {row[0] for row in cfg["settings"]["levelup_reward"]}
    known_points = set(range(1, len(noob["noob_task_progress_reward"]) + 1))
    db.executemany("INSERT OR IGNORE INTO newbie_level_reward(uid,level,update_ts) VALUES (?,?,?)",
                   [(uid, level, now_ts) for level in sorted(levels & known_levels)])
    db.executemany("INSERT OR IGNORE INTO newbie_pt_reward(uid,pt_id,update_ts) VALUES (?,?,?)",
                   [(uid, point, now_ts) for point in sorted(points & known_points)])
    if levels - known_levels or points - known_points:
        report["unmapped"]["newbie_reward_ids"] = dict(levels=sorted(levels - known_levels),
                                                       points=sorted(points - known_points))
    return dict(newbie_sign_days=sign_count, newbie_level_rewards_claimed=len(levels & known_levels),
                newbie_point_rewards_claimed=len(points & known_points))
