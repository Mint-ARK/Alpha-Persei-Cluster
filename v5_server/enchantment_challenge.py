"""Persist and refresh the three joint-training stage groups (42xxx)."""

import json
import random
import time

from core import OperationError
from inventory_service import InventoryService
from new_player_service import game_day


STATE_KIND = "enchantment_challenge"
STATE_ITEM = "0"
STAGE_GROUPS = tuple(range(1, 31))
FREE_LIMIT = 2
PAID_COSTS = (10, 20, 30, 40, 50, 60, 70, 80, 90, 100)
DIAMOND = 1
UNLOCK_LEVEL = 40


def valid_groups(groups):
    return (len(groups) == 3 and all(type(group) is int and group in STAGE_GROUPS for group in groups)
            and len(set(groups)) == 3)


def _draw_groups(uid, day, refresh_number=0, exclude=()):
    # The client exposes group membership and costs, with no official draw weights.
    pool = [group for group in STAGE_GROUPS if group not in exclude]
    return random.Random(f"{STATE_KIND}:{uid}:{day}:{refresh_number}").sample(pool, 3)


def _read_state(db, uid):
    rows = db.query("SELECT value_json FROM ops_common WHERE uid=? AND kind=? AND item_id=?",
                    (uid, STATE_KIND, STATE_ITEM))
    if not rows:
        return None
    state = json.loads(rows[0]["value_json"])
    if (type(state["day"]) is not int
            or type(state["free_left"]) is not int or not 0 <= state["free_left"] <= FREE_LIMIT
            or type(state["paid_used"]) is not int or not 0 <= state["paid_used"] <= len(PAID_COSTS)
            or not valid_groups(state["groups"])):
        raise ValueError("联合特勤刷新状态无效")
    return state


def _ensure_day(db, uid, day):
    state = dict(day=day, free_left=FREE_LIMIT, paid_used=0, groups=_draw_groups(uid, day))
    db.execute(
        "INSERT INTO ops_common(uid,kind,item_id,value_json) "
        "SELECT ?,?,?,? WHERE EXISTS(SELECT 1 FROM users WHERE uid=?) "
        "ON CONFLICT(uid,kind,item_id) DO UPDATE SET value_json=excluded.value_json "
        "WHERE json_extract(ops_common.value_json,'$.day') < ?",
        (uid, STATE_KIND, STATE_ITEM, json.dumps(state), uid, day),
    )
    state = _read_state(db, uid)
    if state is None:
        raise OperationError(2, "联合特勤找不到当前账号")
    return state


def snapshot(db, uid, *, now_ts=None):
    day = game_day(time.time() if now_ts is None else now_ts)
    state = _read_state(db, uid)
    if state is None or state["day"] < day:
        state = _ensure_day(db, uid, day)
    return dict(free_refreshed_times=state["free_left"], all_buy_refreshed_times=state["paid_used"],
                enchantment_battle_list=state["groups"])


def refresh(ctx, uid, refresh_type, *, now_ts=None):
    """Run in the operation transaction with its acknowledgement and asset delta."""
    if type(refresh_type) is not int or refresh_type not in (1, 2):
        raise OperationError(2, "联合特勤刷新类型无效")
    db = ctx.db
    day = game_day(time.time() if now_ts is None else now_ts)
    # Acquire the write reservation before reading attempts or charging currency.
    state = _ensure_day(db, uid, day)
    user = db.get("users", uid)
    if not user or InventoryService.calc_player_level(user["exp"]) < UNLOCK_LEVEL:
        raise OperationError(2, "联合特勤尚未解锁")

    if refresh_type == 1:
        if not state["free_left"]:
            raise OperationError(2, "联合特勤免费刷新次数已用尽")
        state["free_left"] -= 1
    else:
        if state["free_left"] or state["paid_used"] >= len(PAID_COSTS):
            raise OperationError(2, "联合特勤当前不可付费刷新")
        InventoryService.deduct_item(ctx, uid, DIAMOND, PAID_COSTS[state["paid_used"]])
        state["paid_used"] += 1

    refresh_number = FREE_LIMIT - state["free_left"] + state["paid_used"]
    state["groups"] = _draw_groups(uid, state["day"], refresh_number, exclude=state["groups"])
    db.execute("UPDATE ops_common SET value_json=? WHERE uid=? AND kind=? AND item_id=?",
               (json.dumps(state), uid, STATE_KIND, STATE_ITEM))
    return state["groups"]
