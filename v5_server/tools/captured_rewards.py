"""Restore captured calendar state and earned receipts without issuing rewards."""

from calendar import monthrange
from collections import Counter
import json

from generator import get_game_time, seven_day_reward
from lazy_timer import get_daily_5am_ts
from minigame_point_service import CATALOG, EVENT_CLAIM_ACTIVITIES
from sign_service import accumulate_rewards
from core_verification_cycle import period as iteration_period
from weekly_challenge_service import get_core_verification_cl_catalog, get_core_verification_rewards_catalog


REWARD_SNAPSHOTS = {11013, 12023, 17027, 75009, 85101, 89021}


def restore_signs(db, uid, snapshots, seven_day_packets, report, now_ts, res_version):
    captured_at = report['capture_timestamp'] or 0
    counts = {}
    calendar = snapshots.get(11013, {})
    if calendar and not calendar.get('_errors') and 0 < captured_at <= now_ts:
        day = get_game_time(captured_at)
        if (calendar.get('year'), calendar.get('month')) == (day.tm_year, day.tm_mon):
            limit = monthrange(day.tm_year, day.tm_mon)[1]
            signed = sorted({i for i in calendar.get('sign_list', []) if 1 <= i <= limit})
            db.upsert('sign', uid, dict(activity_id=3, year=day.tm_year, month=day.tm_mon, day=day.tm_mday,
                      sign_list=json.dumps(signed), sign_count=len(signed)), keys=('uid', 'activity_id'))
            counts['calendar_sign_days'] = len(signed)

    seven_day = {}
    conflicts = set()
    for packet in seven_day_packets:
        aid = packet.get('activity_id', 0)
        count, last = packet.get('sign_count', 0), packet.get('last_sign_time', 0)
        if (not aid or packet.get('_errors') or count < 0 or last < 0
                or not seven_day_reward(aid, max(1, count), res_version=res_version)
                or count and not 0 < last <= captured_at <= now_ts):
            continue
        if aid in seven_day and seven_day[aid] != (count, last):
            conflicts.add(aid)
        seven_day[aid] = (count, last)
    if conflicts:
        report['unmapped']['conflicting_seven_day_signs'] = sorted(conflicts)
    for aid in seven_day.keys() - conflicts:
        count, last = seven_day[aid]
        db.upsert('sign', uid, dict(activity_id=aid, sign_count=count, last_sign_ts=last), keys=('uid', 'activity_id'))
    if seven_day:
        counts['seven_day_sign_activities'] = len(seven_day) - len(conflicts)

    cumulative = snapshots.get(17027, {})
    if cumulative and not cumulative.get('_errors'):
        version, days = cumulative.get('version', 0), cumulative.get('login_days', 0)
        rewards = {int(i): r for i, r in accumulate_rewards().items() if int(r['version']) == version}
        if rewards and days >= 0:
            awards = {i for i in cumulative.get('award_ids', []) if i in rewards and rewards[i]['num'] <= days}
            db.upsert('accumulate_sign', uid, dict(version=version, login_days=days,
                      open_sign=int(bool(cumulative.get('open_sign'))), update_ts=now_ts))
            db.executemany('INSERT OR IGNORE INTO accumulate_sign_award(uid,award_id,update_ts) VALUES(?,?,?)',
                           [(uid, i, now_ts) for i in sorted(awards)])
            if days and 0 < captured_at <= now_ts:
                # That day's login is already included in the upstream total.
                db.upsert('game_user', uid, dict(last_login_task_cycle_ts=get_daily_5am_ts(captured_at)))
            counts.update(accumulate_sign_days=days, accumulate_sign_awards=len(awards))
    return counts


def restore_reward_receipts(db, uid, snapshots, report, now_ts):
    counts = {}
    pending = snapshots.get(12023, {})
    if pending and not pending.get('_errors'):
        items = {r['id']: r.get('stage', 0) for r in pending.get('reward', [])
                 if 1 <= r['id'] <= 5 and r.get('stage', 0) >= 0}
        db.executemany('INSERT OR IGNORE INTO unclaimed(uid,unclaimed_id,stage) VALUES(?,?,?)',
                       [(uid, kind, stage) for kind, stage in sorted(items.items())])
        counts['pending_challenge_notices'] = len(items)
    events = snapshots.get(85101, {})
    if events and not events.get('_errors'):
        awards = set(events.get('reward_list', []))
        accepted = {i: CATALOG.get(str(i), {}).get('activity_id') for i in awards}
        accepted = {i: owner for i, owner in accepted.items() if owner in EVENT_CLAIM_ACTIVITIES}
        db.executemany('INSERT OR IGNORE INTO activity_point_reward(uid,activity_id,reward_id,update_ts) VALUES(?,?,?,?)',
                       [(uid, owner, i, now_ts) for i, owner in sorted(accepted.items())])
        if unknown := sorted(awards - accepted.keys()):
            report['unmapped']['event_point_reward_ids'] = unknown
        counts['event_point_rewards_claimed'] = len(accepted)
    return counts


def restore_iteration_receipts(db, uid, snapshots, report, now_ts):
    counts = {}
    gaps = report['unmapped']
    captured_at = report['capture_timestamp'] or 0
    periodic = snapshots.get(75009, {})
    if periodic and not periodic.get('_errors'):
        week, refresh, rotation = iteration_period(now_ts)
        same_cycle = (0 < captured_at <= now_ts and iteration_period(captured_at)[0] == week
                      and periodic.get('refresh_timestamp') == refresh and periodic.get('now_cycle') == rotation)
        config = get_core_verification_rewards_catalog()
        claims = []
        for key in sorted(set(periodic.get('reward_list', []))):
            cfg = config.get(str(key), {})
            kind = cfg.get('reward_type')
            if kind == 4:
                claims.append((uid, key, 0, now_ts))
            elif same_cycle and (kind == 3 or kind in (1, 2) and cfg.get('cycle') == rotation):
                claims.append((uid, key, week, now_ts))
            else:
                gaps.setdefault('iteration_unmapped_reward_ids', []).append(key)
        db.executemany('INSERT OR IGNORE INTO core_verification_claimed_tasks(uid,task_id,cycle,update_ts) VALUES(?,?,?,?)', claims)
        counts['iteration_permanent_rewards_claimed'] = sum(row[2] == 0 for row in claims)
        counts['iteration_weekly_rewards_claimed'] = sum(row[2] != 0 for row in claims)
        if not same_cycle and periodic.get('stage_info'):
            gaps['iteration_foreign_rotation_stage_records'] = len(periodic['stage_info'])

    packet = snapshots.get(89021, {})
    if packet and not packet.get('_errors'):
        badges = packet.get('illustrated', [])
        config = get_core_verification_cl_catalog()['badges']
        seen = Counter(row['illustrated_id'] for row in badges)
        recorded = [(uid, row['illustrated_id'], row['time']) for row in badges
                    if (seen[row['illustrated_id']] == 1 and str(row['illustrated_id']) in config
                        and 0 <= row['time'] <= (captured_at or now_ts))]
        db.executemany('INSERT OR IGNORE INTO core_verification_cl_badge_unlocked(uid,badge_id,unlock_ts) VALUES(?,?,?)', recorded)
        counts['iteration_badges'] = len(recorded)
        if len(recorded) != len(badges):
            gaps['iteration_unmapped_badges'] = len(badges) - len(recorded)
    return counts
