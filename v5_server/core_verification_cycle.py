"""回归测试的 UTC+8 周四时钟、关卡身份和旧档周期兼容。"""

from boss_challenge_cycle import LEGACY_ANCHOR, WEEK, bounds

FIRST_WEEK = bounds(LEGACY_ANCHOR)[1]
ROTATIONS = 16
# 原生同一首领的地图变体：奥利海姆、苍梅、弥诺陶洛斯雕像。
BOSS_STAGE_ALIASES = {3091010: 3091001, 3091014: 3091004, 3091015: 3091006}


def period(now_ts=None):
    start, end, _ = bounds(now_ts)
    return start, end, (start - FIRST_WEEK) // WEEK % ROTATIONS + 1


def weekly_rows(week):
    """新记录按绝对周保存，旧轮换号仅在时间确属本周时读入。"""
    if week <= ROTATIONS:
        return "cycle=?", (week,)
    _, end, rotation = period(week)
    return "(cycle=? OR (cycle=? AND update_ts>=? AND update_ts<?))", (week, rotation, week, end)


def read_stage_records(query, uid, cycle):
    """按关卡返回本期战绩，新周期记录优先于兼容的旧轮换记录。"""
    where, args = weekly_rows(int(cycle))
    rows = query(f"SELECT * FROM core_verification_stage_record WHERE uid=? AND {where} ORDER BY cycle",
                 (int(uid), *args))
    records = {}
    for row in rows:
        info_id = int(row["info_id"])
        records[info_id] = {
            "id": info_id,
            "boss_type": int(row["boss_type"]),
            "difficult": int(row["difficult"]),
            "sign": int(row["sign"]),
            "min_time": int(row["min_time"]),
            "score": int(row["score"]),
        }
    return records


def read_claimed_tasks(query, uid, current_cycle=None):
    """返回已领任务 ID，指定周期时纳入永久首通和本期记录。"""
    if current_cycle is not None and int(current_cycle) > 0:
        where, args = weekly_rows(int(current_cycle))
        rows = query(
            f"SELECT task_id FROM core_verification_claimed_tasks WHERE uid=? AND (cycle=0 OR {where})",
            (int(uid), *args))
    else:
        rows = query("SELECT task_id FROM core_verification_claimed_tasks WHERE uid=?", (int(uid),))
    return [int(row["task_id"]) for row in rows]


def boss_key(stage_id):
    return BOSS_STAGE_ALIASES.get(stage_id, stage_id)


def is_regression_battle(stage_type, dest):
    from weekly_challenge_service import get_core_verification_catalog

    if stage_type == 67:
        return True
    if 10101 <= dest <= 16208:
        return str(dest) in get_core_verification_catalog().get('cycle_info', {})
    return 3090001 <= dest <= 3091999


class IterationPeriodError(ValueError):
    pass


def battle_stage(dest, rotation):
    from weekly_challenge_service import get_core_verification_stages

    alpha, beta = get_core_verification_stages(rotation)
    for row in alpha + beta:
        if row['id'] == dest:
            return row
    # 旧地图号形式只有首个难度有确定含义；原生入口始终发送难度记录 ID。
    candidates = [row for row in alpha + beta if row.get('stage_id') == dest and row['difficult'] == 1]
    if len(candidates) == 1:
        return candidates[0]
    raise IterationPeriodError('回归测试关卡不属于当前轮换')
