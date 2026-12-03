"""Account-owned snapshots for the current return-player activity."""

import json
from functools import lru_cache
from pathlib import Path
from offline_minigame_rewards import TASK_IDS as PERMANENT_TASK_IDS

LOGIN_COMMANDS = (62019, 62011, 62015)
RECORDED_LOGIN_COMMANDS = frozenset((*LOGIN_COMMANDS, 62001))
LOGIN_DEPENDENCIES = frozenset((20007, 20009, 28001, 34031))
INACTIVE_FLAGS = {'other_sign': False, 'draw_over_sign': False}
RETURN_VERSION_IDS = frozenset(range(1, 13))  # ReturnRecommendCfg
TASK_TYPES = frozenset((201, 202, 203, 207, 208, 209, 210, 211))
RETRIEVE_TASK_ID = 60401
BASIC_TASK_IDS = (*range(60101, 60105), *range(60301, 60305), RETRIEVE_TASK_ID)
# ReturnCfg[3001].sign_id. The wire sends the position, but stores SignCfg IDs.
SIGN_IDS = (23001, 23002, 23003, 23004, 23005, 23006, 23007)
MAIN_INTEGER_FIELDS = ('return_vs_id', 'return_level', 'mul_times',
                       'receive_sign_index', 'left_day', 'find_time')
MAIN_BOOLEAN_FIELDS = ('open_draw_sign', 'pic_sign')


def activity_open(row, now_ts):
    return bool(row and row.get('return_vs_id') in RETURN_VERSION_IDS and (row.get('end_ts') or 0) > now_ts)


def received_sign_ids(row):
    return json.loads(row.get('received_sign_list') or '[]')


@lru_cache(maxsize=1)
def _sign_rewards():
    return json.loads(Path(__file__).with_name('sign_cfg.json').read_text('utf-8'))


def sign_reward(sign_id):
    return _sign_rewards()[str(sign_id)]


@lru_cache(maxsize=1)
def rules():
    return json.loads((Path(__file__).parent / 'data' / 'regression_rules.json').read_text('utf-8'))


def is_session_task(task_id, task_type):
    return task_id not in PERMANENT_TASK_IDS and (
        task_type in TASK_TYPES or task_id in BASIC_TASK_IDS or 60501 <= task_id <= 60548
    )


def session_task_ids(row):
    recommended = rules()['recommend_tasks'][str(row['return_vs_id'])]
    return frozenset((*BASIC_TASK_IDS, *recommended)).difference(PERMANENT_TASK_IDS)


def active_task_ids(row, now_ts):
    if activity_open(row, now_ts) and row.get('task_state_end_ts') == row['end_ts']:
        return session_task_ids(row)
    return frozenset()


def ensure_task_state(db, uid, now_ts, *, res_version=None):
    """Initialize tasks once per activity window, using the imported receipt if present."""
    row = db.get('regression', uid)
    if not activity_open(row, now_ts) or active_task_ids(row, now_ts):
        return row
    from activity_content_service import catalog, sync_catalogs

    with db.transaction():
        row = db.get('regression', uid)
        if not activity_open(row, now_ts) or active_task_ids(row, now_ts):
            return row
        sync_catalogs(db, res_version)
        definitions = catalog(res_version)['tasks']
        captured = {item['id']: item for item in json.loads(row.get('task_snapshot') or '[]')}
        end_ts = row['end_ts']
        for tid in sorted(session_task_ids(row)):
            cfg = definitions[str(tid)]
            source = captured.get(tid, {})
            claimed = bool(source.get('complete_flag'))
            db.upsert('task', uid, dict(
                task_id=tid, task_type=cfg['type'], name=cfg['name'],
                progress=min(cfg['need'], max(0, int(source.get('progress', 0)))),
                complete_flag=int(claimed), claimed_ts=(row['captured_at'] or now_ts) if claimed else 0,
                expired_ts=min(source.get('expired_timestamp') or end_ts, end_ts),
            ), keys=('uid', 'task_id'))
        db.upsert('regression', uid, dict(task_state_end_ts=end_ts))
        return dict(row, task_state_end_ts=end_ts)


def grant_retrieve_credit(db, uid, now_ts):
    updated = db.execute('UPDATE regression SET find_time=COALESCE(find_time,0)+1,update_ts=? WHERE uid=?',
                         (now_ts, uid))
    if updated.rowcount != 1:
        raise ValueError('回归找回额度写入失败')


def retrieve_rewards(level):
    tiers = rules()['retrieve_rewards']
    levels = sorted(map(int, tiers))
    tier = max((start for start in levels if start <= level), default=levels[0])
    data = tiers[str(tier)]
    return data['dundun_supply'] + data['challenge_supply']


def credit_sign_day(db, uid, now_ts, day_start):
    """One new chance on the first play of a later game day, capped at the seven rewards."""
    from lazy_timer import get_daily_5am_ts

    if not activity_open(db.get('regression', uid), now_ts):
        return False
    with db.transaction():
        row = db.get('regression', uid)
        if not activity_open(row, now_ts):
            return False
        # A captured quota already includes the day that produced the snapshot.
        anchor = row.get('last_sign_credit_day') or get_daily_5am_ts(row.get('captured_at') or now_ts)
        if day_start <= anchor:
            if not (row.get('last_sign_credit_day') or row.get('captured_at')):
                db.upsert('regression', uid, dict(last_sign_credit_day=anchor))
            return False
        claimed_count = len(set(received_sign_ids(row)).intersection(SIGN_IDS))
        available = int(row.get('receive_sign_index') or 0)
        increased = available + claimed_count < len(SIGN_IDS)
        db.upsert('regression', uid, dict(receive_sign_index=available + int(increased),
                                         last_sign_credit_day=day_start, update_ts=now_ts))
        return increased


def snapshots(db, uid, now_ts, *, include_inactive_flags=True):
    """Project one row to the wire at a single instant."""
    row = db.get('regression', uid)
    if not activity_open(row, now_ts):
        return {62019: dict(INACTIVE_FLAGS)} if include_inactive_flags else {}

    main = dict(end_timestamps=row['end_ts'], return_vs_id=row['return_vs_id'],
                return_level=int(row.get('return_level') or 0), mul_times=int(row.get('mul_times') or 0),
                receive_sign_index=int(row.get('receive_sign_index') or 0), received_sign_list=received_sign_ids(row),
                left_day=int(row.get('left_day') or 0), find_time=int(row.get('find_time') or 0),
                open_draw_sign=bool(row.get('open_draw_sign')), pic_sign=bool(row.get('pic_sign')))
    flags = {field: bool(row.get(field)) for field in ('other_sign', 'draw_over_sign')}
    result = {62019: flags, 62011: main}
    if row.get('discount_json'):
        discount = json.loads(row['discount_json'])
        if discount.get('discount_end_timestamps', 0) > now_ts and 'vs' in discount:
            result[62015] = dict(discount_end_timestamps=discount['discount_end_timestamps'],
                                 vs=discount['vs'], good_list=discount.get('good_list', []))
    return result


def has_return_shop(data):
    return any(shop['shop_id'] == 308 and any(good['goods_id'] == 200010000
                                            for good in shop.get('goods_list', ()))
               for shop in data.get('shop_item_list', ()))


def project_task_frames(db, uid, now_ts, assignments, definitions):
    """Expose only the current session's task rows and independent resident tasks."""
    row = db.get('regression', uid)
    active = active_task_ids(row, now_ts)
    visible = [task for task in assignments
               if not is_session_task(task['id'], definitions.get(task['id'], (0,))[0])
               or (task['id'] in active and now_ts < task.get('expired_timestamp', 0) <= row['end_ts'])]
    if active:
        ids = {task['id'] for task in visible}
        visible.extend(dict(id=tid, progress=0, complete_flag=0, expired_timestamp=row['end_ts'])
                       for tid in (60101, RETRIEVE_TASK_ID) if tid not in ids)
    return visible
