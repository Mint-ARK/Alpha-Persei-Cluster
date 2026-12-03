"""Login snapshots for activities enabled in the current directory."""

from collections import defaultdict
import json


COMMANDS = (11035, 11071, 11097, 64031, 83401)
FIRST_INSTANCE = {11071: 3941101, 64031: 9}
SEVEN_DAY_SKIN_ACTIVITY = 4300102
# Both official captures use these two batches of HeroStandardSystemCfg IDs.
TRIAL_BATCHES = (
    ((3941101,), (124805, 115608, 113703)),
    ((4324401, 4314603, 4324301), (116602, 109502, 108502)),
)


def hero_trial_progress(db, uid):
    from new_player_service import config

    initial = config()["hero_trial_initial"]
    activity_id = initial["activity_id"]
    row = db.get("hero_trial", uid, "AND activity_id=?", (activity_id,)) or {}
    entries = json.loads(row.get("activity_info_json") or "[]")
    valid = set(initial["trial_ids"])
    if not isinstance(entries, list) or any(
            not isinstance(entry, dict) or type(entry.get("id")) is not int
            or entry["id"] not in valid or type(entry.get("challenge_state")) is not int
            or entry["challenge_state"] not in (0, 1, 2) for entry in entries):
        raise ValueError("角色试用进度格式无效")
    return {"activity_id": activity_id, "activity_info": entries}


def seven_day_skin_snapshot(db, uid, activity_id):
    row = db.get("seven_day_skin_new", uid, "AND activity_id=?", (activity_id,)) or {}
    body = dict(activity_id=activity_id, unlock_times=int(row.get("unlock_times") or 0),
                gift_reward=int(row.get("gift_reward") or 0))
    for field in ("unlock_reward", "gain_reward"):
        values = json.loads(row.get(field) or "[]")
        if not isinstance(values, list) or any(type(value) is not int or value <= 0 for value in values):
            raise ValueError(f"七日皮肤签到 {field} 格式无效")
        body[field] = values
    return body


def snapshots(db, uid, activities, *, now_ts, allowed, recorded_monster=None):
    from login_account_snapshots import MONSTER_ACTIVITY, monster_cosplay_snapshot

    active = {row["activity_id"] for row in activities
              if row.get("state") == 1 and row.get("start_time", 0) <= now_ts < row.get("stop_time", 0)}
    if allowed(11035):
        from new_player_service import config
        root = config()["hero_trial_initial"]["activity_id"]
        if root in active:
            yield 11035, root, hero_trial_progress(db, uid)
    if allowed(11071):
        for activity_ids, lineup in TRIAL_BATCHES:
            trials = [dict(activity_id=activity, template_hero_list=list(lineup))
                      for activity in activity_ids if activity in active]
            if trials:
                yield 11071, activity_ids[0], {"hero_trial_list": trials}
    if SEVEN_DAY_SKIN_ACTIVITY in active and allowed(11097):
        yield 11097, SEVEN_DAY_SKIN_ACTIVITY, seven_day_skin_snapshot(db, uid, SEVEN_DAY_SKIN_ACTIVITY)
    if MONSTER_ACTIVITY in active and allowed(83401):
        payload = monster_cosplay_snapshot(db, recorded_monster)
        if payload is not None:
            yield 83401, MONSTER_ACTIVITY, payload

    if active and allowed(64031):
        by_activity = defaultdict(list)
        rows = db.query(
            "SELECT activity_id,refresh_time FROM activity_refresh_time "
            "WHERE uid=? AND activity_id>0 AND refresh_time>0 ORDER BY activity_id,refresh_time",
            (uid,))
        for row in rows:
            if row["activity_id"] in active:
                by_activity[row["activity_id"]].append(row["refresh_time"])
        for activity, times in by_activity.items():
            yield 64031, activity, {"activity_id": activity, "refresh_time": times}
