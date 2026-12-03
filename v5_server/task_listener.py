# -*- coding: utf-8 -*-
"""
task_listener.py — 任务系统事件总线订阅器 (Task Listener)
监听全局业务事件，安全驱动任务内部计数器并生成 sc_28007 增量差分下行帧。
"""

import json
import logging
import time
from codec import encode
from middleware import DownFrame
from event_bus import bus, Events
from lazy_timer import get_daily_5am_ts
from account_db import savepoint_transaction
from regression_service import active_task_ids, is_session_task

logger = logging.getLogger("task_listener")

_TASK_PROGRESS_UPSERT = """
    INSERT INTO task (uid, task_id, task_type, progress, expired_ts) VALUES (?, ?, ?, ?, ?)
    ON CONFLICT(uid, task_id) DO UPDATE SET
        progress = excluded.progress,
        task_type = excluded.task_type,
        expired_ts = CASE WHEN COALESCE(task.expired_ts,0)=0 THEN excluded.expired_ts ELSE task.expired_ts END
"""


def _task_parameter_values(raw_value):
    """Parse assignmentcfg additional_parameter into integer values."""
    if raw_value is None:
        return []
    if isinstance(raw_value, str):
        raw_value = raw_value.strip()
        if not raw_value:
            return []
        try:
            parsed = json.loads(raw_value)
        except Exception:
            parsed = [part.strip() for part in raw_value.split(",") if part.strip()]
    elif isinstance(raw_value, (list, tuple)):
        parsed = list(raw_value)
    else:
        parsed = [raw_value]
    if not isinstance(parsed, (list, tuple)):
        parsed = [parsed]
    values = []
    for value in parsed:
        try:
            values.append(int(value))
        except (TypeError, ValueError):
            continue
    return values


def _shop_task_matches(raw_value, shop_id):
    """Condition 600 uses [shop_ids, 0]; also accept legacy flat shop lists."""
    if raw_value is None or raw_value == "":
        return True
    try:
        if isinstance(raw_value, str):
            raw_value = raw_value.strip()
            if not raw_value:
                return True
            try:
                values = json.loads(raw_value)
            except ValueError:
                # Older task imports also stored comma-separated numbers.
                values = [int(value.strip()) for value in raw_value.split(',')]
        else:
            values = raw_value
        if not isinstance(values, (list, tuple)):
            values = [values]
        if values and isinstance(values[0], (list, tuple)):
            shops = values[0]
            # Current configs have no second restriction. Do not count an
            # unsupported restriction as a match without the required fact.
            if any(int(value) != 0 for value in values[1:]):
                return False
        else:
            shops = values
        shops = [int(value) for value in shops]
        if any(value < 0 for value in shops):
            return False
        restrictions = {value for value in shops if value > 0}
        return not restrictions or (shop_id is not None and int(shop_id) in restrictions)
    except (TypeError, ValueError):
        return False


def _task_condition_candidates(db, uid, condition, task_type_filter=None, activity_zero_only=False):
    # 以 task_cfg 为主表，LEFT JOIN task 表，按需激活老账号缺省任务
    extra_where = ""
    extra_params = []
    if task_type_filter is not None:
        extra_where += " AND c.task_type = ?"
        extra_params.append(int(task_type_filter))
    if activity_zero_only:
        extra_where += " AND COALESCE(c.activity_id, 0) = 0"
    return db.query(
        f"""
        SELECT c.task_id, t.task_id as in_task, COALESCE(t.progress, 0) as progress, 
               COALESCE(c.need, 1) as need, c.additional_parameter, c.task_type,
               COALESCE(t.claimed_ts, 0) as claimed_ts, COALESCE(t.complete_flag, 0) as complete_flag,
               COALESCE(t.expired_ts, 0) as expired_ts
        FROM task_cfg c
        LEFT JOIN task t ON t.task_id = c.task_id AND t.uid = ?
        WHERE COALESCE(c.condition, 0) = ? 
          AND NOT (c.condition = 401 AND COALESCE(c.task_type,0) = 801)
          AND (
              t.task_id IS NOT NULL
              OR c.condition IN (392001, 423002, 380001, 501, 400004, 160001, 160002, 160003, 160004, 160005, 160006, 160007, 160008, 422001, 422002, 422003, 422004, 50104, 350001, 411008)
              OR (c.condition = 401 AND c.task_type = 3 AND COALESCE(c.activity_id, 0) = 0)
          )
          AND COALESCE(t.claimed_ts, 0) = 0
          AND COALESCE(t.complete_flag, 0) = 0
          AND (
              c.task_type IN (5, 6, 7, 8, 901, 902, 903, 1101, 3001, 3002)
              OR (c.task_type IN (207,209,210,211) AND t.expired_ts > 0)
              OR (c.task_id BETWEEN 10000 AND 10015)
              OR NOT EXISTS (
                  SELECT 1 FROM claim_ledger cl 
                  WHERE cl.uid = ? 
                    AND cl.kind IN ('task', 'illustrated_task') 
                    AND cl.key_id = c.task_id
              )
          )
          {extra_where}
        """,
        (uid, condition, uid, *extra_params)
    )


def _trigger_task_condition(db, uid, condition, delta=1, param=None, set_value=False,
                            task_type_filter=None, activity_zero_only=False,
                            param_candidates=None):
    """
    通用任务条件进度推进核心函数。
    1. 查询所有未领取的、匹配 condition 的任务；
    2. 匹配 additional_parameter（如有），候选参数任一匹配只推进一次；
    3. 计算 new_progress = min(need, old_progress + delta)；
    4. 若有真实变化，原子更新数据库并收集；
    5. 返回变化列表: [{id: tid, progress: new_prog, complete_flag: 0}]
    """
    cond_int = int(condition)
    rows = _task_condition_candidates(db, uid, cond_int, task_type_filter, activity_zero_only)
    if cond_int == 329001:
        return []  # Skuld projects persistent logical nodes.
    if 340001 <= cond_int <= 340009:
        return []  # Osiris projects configured stages and native records once.
    if 350001 <= cond_int <= 350005:
        return []  # SummerPub projects persistent facts through its required event.
    if cond_int == 300:
        # Ash film tasks project the authoritative balance, never add a generic PT delta.
        from ash_service import LIMITED_TASKS
        rows = [r for r in rows if int(r['task_id']) not in LIMITED_TASKS]
    if not rows:
        return []

    now_ts = int(time.time())
    active_return_tasks = frozenset()
    if any(is_session_task(row['task_id'], row['task_type']) for row in rows):
        active_return_tasks = active_task_ids(db.get('regression', uid), now_ts)
    changed = []
    seen_tasks = set()
    for r in rows:
        tid = r["task_id"]
        if is_session_task(tid, r['task_type']) and (tid not in active_return_tasks or r['expired_ts'] <= now_ts):
            continue
        if tid in seen_tasks:
            continue
        seen_tasks.add(tid)
        old_prog = int(r["progress"] or 0)
        need = int(r["need"] or 1)

        # Cond 401 is a stage-clear fact. Its Lua config always identifies the stage;
        # empty or malformed parameters must never act as a wildcard.
        param_str = r.get("additional_parameter")
        if cond_int == 401:
            try:
                stage_id = int(param)
            except Exception:
                continue
            stage_ids = _task_parameter_values(param_str)
            if stage_id <= 0 or stage_id not in stage_ids:
                continue
        elif cond_int == 600:
            if not _shop_task_matches(param_str, param):
                continue
        # 校验 additional_parameter（如体力/金币/特定关卡类型等）
        elif param_str:
            try:
                if isinstance(param_str, str):
                    if param_str.startswith("["):
                        p_list = json.loads(param_str)
                    else:
                        p_list = [int(x.strip()) for x in param_str.split(",") if x.strip().isdigit()]
                elif isinstance(param_str, (list, tuple)):
                    p_list = list(param_str)
                else:
                    p_list = [int(param_str)]
                # 过滤有效限制项（0 表示通配/不限类型）
                effective_restrictions = [x for x in p_list if x != 0]
                if effective_restrictions:
                    candidates = (param,) if param_candidates is None else param_candidates
                    if not any(p is not None and int(p) in p_list for p in candidates):
                        continue
            except Exception:
                pass

        if set_value:
            new_prog = min(need, int(delta))
        else:
            new_prog = min(need, old_prog + int(delta))

        if new_prog > old_prog:
            task_type = int(r.get('task_type') or 0)
            expiry = 0
            if r['in_task'] is None and task_type in (5, 6, 7, 8, 901, 902, 1101, 3001):
                from task_cycle_notifications import task_expiry_for_type
                expiry = task_expiry_for_type(task_type)
            db.execute(_TASK_PROGRESS_UPSERT, (uid, tid, task_type, new_prog, expiry))
            change = {
                "id": tid,
                "progress": new_prog,
                "complete_flag": 0
            }
            if expiry:
                change['expired_timestamp'] = expiry
            changed.append(change)

    return changed


def _push_task_diff(ctx, uid, changed_list):
    """将变更的任务打包为 sc_28007 并塞入 ctx 的待发队列"""
    if not changed_list:
        return
    try:
        payload = encode("sc_28007", {"progress_list": changed_list})
        if payload:
            frame = DownFrame(28007, payload)
            if hasattr(ctx, "append_frame"):
                ctx.append_frame(frame)
            else:
                if not hasattr(ctx, "pending_frames"):
                    ctx.pending_frames = []
                ctx.pending_frames.append(frame)
            if hasattr(ctx, "log"):
                ctx.log(f"[TaskListener] sc_28007 推送 {len(changed_list)} 个任务进度更新: {[(x['id'], x['progress']) for x in changed_list]}")
    except Exception as e:
        if hasattr(ctx, "log"):
            ctx.log(f"[TaskListener ERROR] 构造 sc_28007 失败: {e}")


def _push_accumulate_sign_diff(ctx, uid, login_days, version=2):
    """时迹馈赠全量状态 sc_17027 下行帧推送"""
    try:
        from sign_service import accumulate_payload
        data = accumulate_payload(ctx.db, uid)
        if data is None:
            raise ValueError('Missing cumulative login state')
        payload = encode('sc_17027', data)
        if payload:
            frame = DownFrame(17027, payload)
            if hasattr(ctx, "append_frame"):
                ctx.append_frame(frame)
            else:
                if not hasattr(ctx, "pending_frames"):
                    ctx.pending_frames = []
                ctx.pending_frames.append(frame)
            if hasattr(ctx, "log"):
                ctx.log(f"[TaskListener] sc_17027 时迹馈赠推送：累计登录 {login_days} 天")
    except Exception as e:
        if hasattr(ctx, "log"):
            ctx.log(f"[TaskListener ERROR] 构造 sc_17027 失败: {e}")


# ==================== 事件订阅注册 ====================

@bus.subscribe(Events.STAGE_PASS)
def on_stage_pass(ctx, uid, times=1, stage_id=0, stage_type=None, **kwargs):
    """关卡/战斗通关 (times 次)"""
    db = getattr(ctx, "db", None) if ctx else None
    if not db:
        from account_db import get_db
        db = get_db()
    # 1. 通关主线指定关卡 (cond=401; Lua additional_parameter contains stage_id).
    # set_value makes repeated clears idempotent and uses the successful stage-pass event.
    c0 = []
    if stage_id:
        c0 = _trigger_task_condition(db, uid, condition=401, delta=1,
                                     param=stage_id, set_value=True)
    # 2. 通关任意关卡 (cond=402: 6002 需1次, 6004 需5次)
    c1 = _trigger_task_condition(db, uid, condition=402, delta=times)
    # Condition 405 uses chapter IDs, while 1014 uses the 联防作战 category.
    c2 = []
    stage_kind = kwargs.get('stage_kind')
    if stage_kind in ('dream_normal', 'dream_advance'):
        c2 = _trigger_task_condition(db, uid, condition=405, delta=times, param=301)
    elif isinstance(stage_id, int) and stage_id // 10000 == 203:
        c2 = _trigger_task_condition(db, uid, condition=405, delta=times, param=203)
    elif stage_type == "regular" or (isinstance(stage_id, int) and 100000 <= stage_id < 200000):
        c2 += _trigger_task_condition(db, uid, condition=405, delta=times)
    if kwargs.get('stage_type_id') == 8:
        c2 += _trigger_task_condition(db, uid, condition=1014, delta=times, param=8)
    # 4. 黑区净化 (cond=453)
    c3 = []
    if stage_type == "black_zone" or (isinstance(stage_id, int) and 200000 <= stage_id < 300000):
        c3 = _trigger_task_condition(ctx.db, uid, condition=453, delta=times)

    # Native battle common_info preserves team order; the first hero is captain.
    captain = (kwargs.get('heroes') or [0])[0]
    captain_tasks = _trigger_task_condition(db, uid, condition=1001, delta=times, param=captain) if captain else []
    if c0:
        from plot_progress_service import visible_plot_tasks
        c0 = visible_plot_tasks(db, uid, c0)
    _push_task_diff(ctx, uid, c0 + c1 + c2 + c3 + captain_tasks)


@bus.subscribe(Events.STORY_READ)
def on_story_read(ctx, uid, story_id=0, **kwargs):
    if story_id:
        changed = _trigger_task_condition(ctx.db, uid, condition=800, delta=1,
                                          param=int(story_id), set_value=True)
        from activity_content_service import reconcile_story_tasks
        changed += reconcile_story_tasks(ctx.db, uid)
        _push_task_diff(ctx, uid, changed)


@bus.subscribe(Events.STAMINA_COST)
def on_stamina_cost(ctx, uid, amount=1, **kwargs):
    """消耗体力/吨吨值 (cond=350, param=4: 6007 需100, 6009 需300, 100012 需1000)"""
    if amount <= 0:
        return
    c = _trigger_task_condition(ctx.db, uid, condition=350, delta=amount, param=4)
    _push_task_diff(ctx, uid, c)


@bus.subscribe(Events.DRAW_PERFORM)
def on_return_draw(ctx, uid, draw_count=0, **kwargs):
    if draw_count > 0:
        changes = _trigger_task_condition(ctx.db, uid, condition=700, delta=draw_count, task_type_filter=207)
        _push_task_diff(ctx, uid, changes)


@bus.subscribe(Events.DAILY_RESET_5AM)
def on_return_sign_day(ctx, uid, cycle_start_ts, now_ts=None, **kwargs):
    from regression_service import credit_sign_day, snapshots

    now = int(time.time() if now_ts is None else now_ts)
    if not credit_sign_day(ctx.db, uid, now, cycle_start_ts) or not getattr(ctx, 'regression_activity_loaded', False):
        return
    main = snapshots(ctx.db, uid, now).get(62011)
    encoder = getattr(ctx, 'codec_encode', None) or encode
    payload = encoder('sc_62011', main) if main else None
    if not payload:
        raise ValueError('回归签到跨日状态编码失败')
    ctx.append_frame(DownFrame(62011, payload))


@bus.subscribe(Events.GOLD_COST)
def on_gold_cost(ctx, uid, amount=1, **kwargs):
    """消耗金币 (cond=350, param=2: 100014 需50000)"""
    if amount <= 0:
        return
    c = _trigger_task_condition(ctx.db, uid, condition=350, delta=amount, param=2)
    _push_task_diff(ctx, uid, c)


@bus.subscribe(Events.SHOP_BUY)
def on_shop_buy(ctx, uid, count=1, shop_id=None, furniture_count=0, **kwargs):
    """商店购买物品 (cond=600: 6005 需1次)"""
    c = _trigger_task_condition(ctx.db, uid, condition=600, delta=count, param=shop_id)
    _push_task_diff(ctx, uid, c)
    if furniture_count > 0:
        on_dorm_action(ctx, uid, action_type="furniture_purchase", times=furniture_count)


@bus.subscribe(Events.BUY_FATIGUE)
def on_buy_fatigue(ctx, uid, times=1, **kwargs):
    """移转之辉买体力 (cond=3: 6006 需1次)"""
    c = _trigger_task_condition(ctx.db, uid, condition=3, delta=times)
    _push_task_diff(ctx, uid, c)


@bus.subscribe(Events.MAIN_INTERACT)
def on_main_interact(ctx, uid, hero_id=0, **kwargs):
    """大厅看板交互一次 (cond=8: 6013)，不由角色养成/战斗熟练度代替。"""
    if not hero_id:
        return
    c = _trigger_task_condition(ctx.db, uid, condition=8, delta=1, param=hero_id)
    _push_task_diff(ctx, uid, c)


@bus.subscribe(Events.ITEM_COST)
def on_item_cost(ctx, uid, item_id, amount, **kwargs):
    if amount <= 0:
        return
    changed = _trigger_task_condition(ctx.db, uid, condition=350, delta=amount, param=item_id)
    _push_task_diff(ctx, uid, changed)


@bus.subscribe(Events.EQUIP_SEIZURE_SCORE)
def on_equip_seizure_score(ctx, uid, amount, **kwargs):
    if amount <= 0:
        return
    # Config's extra parameter is the score threshold, not a mode or item ID.
    changed = _trigger_task_condition(
        ctx.db, uid, condition=1012, delta=amount,
        param_candidates=(15000, 20000), activity_zero_only=True,
    )
    _push_task_diff(ctx, uid, changed)


@bus.subscribe(Events.ADMIN_CAT_EXPLORE_START)
def on_admin_cat_explore_start(ctx, uid, **kwargs):
    from admin_cat_dispatch_progress import notify
    notify(ctx, uid)


@bus.subscribe(Events.DISPATCH_FINISH)
def on_dispatch_finish(ctx, uid, times=1, **kwargs):
    """修正者派遣 (cond=10: 6015 需1次)。"""
    c1 = _trigger_task_condition(ctx.db, uid, condition=10, delta=times)
    _push_task_diff(ctx, uid, c1)


@bus.subscribe(Events.DORM_ACTION)
def on_dorm_action(ctx, uid, action_type="visit", times=1, attribute_index=None, personality=None, **kwargs):
    """
    后宅/游园街交互任务条件推进：
    - feed: 进餐/投喂 (cond=2003: 6016 进餐1次, 10012 进餐10次)
    - commission / commission_dispatch: 委托接取/派遣 (cond=2007: 6018 接取1次委托)
    - commission_submit: 委托完成结算 (cond=2002: 10011 完成6次食材委托)
    - canteen_award: 领取餐厅营收 (cond=2020: 10000 领营收1次)
    - game: 小游戏参与/结算 (cond=2008: 6017 参与1次, 10010 完成3次)
    - train: 训练室培养 (cond=2009: 6019 培养1次, 10001 培养1次, 10003 培养12次, 10004 培养18次, 30701012~30701015 挑战)
             若传 attribute_index 则同步推进 cond=2017; 若传 personality 则同步推进 cond=2016
    - battle: 挑战其他玩家 (cond=2011: 10002 挑战1次, 10005 挑战3次, 10006 挑战6次, 150197)
    - battle_win: 对战胜利 (cond=2010: 10007 胜利3次)
    - furniture: 家具库存图鉴更新
    - furniture_purchase: 实际购买的家具（cond=601 的原版参数为 15）
    """
    changed = []
    if action_type in ("feed", "dine"):
        changed += _trigger_task_condition(ctx.db, uid, condition=2003, delta=times)
    elif action_type in ("commission", "commission_dispatch"):
        changed += _trigger_task_condition(ctx.db, uid, condition=2007, delta=times)
    elif action_type == "commission_submit":
        changed += _trigger_task_condition(ctx.db, uid, condition=2002, delta=times)
    elif action_type == "canteen_award":
        changed += _trigger_task_condition(ctx.db, uid, condition=2020, delta=times)
    elif action_type == "game":
        changed += _trigger_task_condition(ctx.db, uid, condition=2008, delta=times)
    elif action_type == "train":
        changed += _trigger_task_condition(ctx.db, uid, condition=2009, delta=times)
        if attribute_index is not None:
            changed += _trigger_task_condition(ctx.db, uid, condition=2017, delta=times, param=attribute_index)
        if personality is not None:
            changed += _trigger_task_condition(ctx.db, uid, condition=2016, delta=times, param=personality)
    elif action_type in ("battle", "pve_battle"):
        changed += _trigger_task_condition(ctx.db, uid, condition=2011, delta=times)
        changed += _trigger_task_condition(ctx.db, uid, condition=2010, delta=times)
    elif action_type == "battle_win":
        changed += _trigger_task_condition(ctx.db, uid, condition=2010, delta=times)
    elif action_type in ("furniture", "furniture_purchase"):
        if action_type == "furniture_purchase":
            changed += _trigger_task_condition(ctx.db, uid, condition=601, delta=times, param=15)
        try:
            changed += sync_dorm_illu_tasks(ctx.db, uid)
        except Exception:
            pass
    elif action_type == "visit":
        # 兼容旧代码
        pass

    _push_task_diff(ctx, uid, changed)


@bus.subscribe(Events.POLYHEDRON_PASS)
def on_polyhedron_pass(ctx, uid, times=1, **kwargs):
    """多维变量 (cond=423: 100007 需1次)"""
    db = getattr(ctx, "db", None)
    if db is None:
        return
    c = _trigger_task_condition(db, uid, condition=423, delta=times)
    _push_task_diff(ctx, uid, c)


@bus.subscribe(Events.USER_LOGIN)
def on_user_login(ctx, uid, is_first_login=True, now_ts=None, **kwargs):
    """
    每日登录 / 签到：
    1. 接入 05:00 周期幂等锁（cur_daily_5am）：
       同一游戏日（当日05:00~次日05:00）内，无论触发多少次 USER_LOGIN 广播，绝对仅推进 1 次！
    2. 推进 cond=1 任务：
       - 6001 每日首次登录 (1/1)
       - 100009 每周累计登录5天 (+1)
       - 战令/活动累计登录任务 (+1)
    3. 联动推进【时迹馈赠】(accumulate_sign.login_days + 1):
       - 累计登录天数 +1
       - 构造 sc_17027 下行帧推送给客户端
    """
    if not is_first_login or not uid or not hasattr(ctx, 'db') or ctx.db is None:
        return

    if now_ts is None:
        now_ts = int(time.time())
    cur_cycle = get_daily_5am_ts(now_ts)

    # Activity login tasks must exist before this day's one-time login event.
    import new_player_service as fresh
    if fresh.enabled(ctx.db, uid):
        fresh.ensure_tasks(ctx.db, uid, now_ts)

    # 周期占位、任务和时迹计数共同确认；总线隔离异常时也不能留下半批。
    with savepoint_transaction(ctx.db):
        user = ctx.db.get("game_user", uid)
        if not user:
            raise ValueError("登录任务缺少game_user记录")
        last_cycle = int(user.get("last_login_task_cycle_ts") or 0)
        if last_cycle >= cur_cycle:
            return
        claimed = ctx.db.execute(
            "UPDATE game_user SET last_login_task_cycle_ts=? WHERE uid=? "
            "AND COALESCE(last_login_task_cycle_ts, 0)=?",
            (cur_cycle, uid, last_cycle)
        )
        if claimed.rowcount != 1:
            raise ValueError("登录任务周期占位发生变化")

        c = _trigger_task_condition(ctx.db, uid, condition=1, delta=1)
        acc = ctx.db.get("accumulate_sign", uid)
        if acc:
            new_days = int(acc.get("login_days") or 0) + 1
            ver = int(acc.get("version") or 2)
            from sign_service import claimable_accumulate_ids
            open_sign = bool(claimable_accumulate_ids(ctx.db, uid, ver, new_days))
            changed = ctx.db.execute(
                "UPDATE accumulate_sign SET login_days = ?, open_sign = ?, update_ts = ? WHERE uid = ?",
                (new_days, int(open_sign), now_ts, uid)
            )
        else:
            new_days = 1
            ver = 2
            changed = ctx.db.execute(
                "INSERT INTO accumulate_sign (uid, version, open_sign, login_days, update_ts) VALUES (?, ?, 0, 1, ?)",
                (uid, ver, now_ts)
            )
        if changed.rowcount != 1:
            raise ValueError("时迹馈赠登录计数未唯一确认")

    # 只在必要SQL成功后生成通知；显示编码失败沿原可选通知合同记录，
    # 不通过重新计天或重发签到奖励补通知。
    _push_task_diff(ctx, uid, c)
    _push_accumulate_sign_diff(ctx, uid, new_days, version=ver)

    # 4. 家园图鉴任务全量自愈与校准 (Type 905)
    try:
        illu_c = sync_dorm_illu_tasks(ctx.db, uid)
        if illu_c:
            _push_task_diff(ctx, uid, illu_c)
    except Exception as e:
        if hasattr(ctx, 'log'):
            ctx.log(f"[TaskListener] 图鉴收集任务自愈异常: {e}", "WARN")


@bus.subscribe(Events.ACTIVITY_POINT_GAIN)
def on_activity_point_gain(ctx, uid, pt_id=1, amount=0, item_id=22, **kwargs):
    """获得活跃度/活动PT (cond=300: 71002 战令每日活跃度达到100, 100016 乐园印戳20000; cond=2021: 10008/10009 领营收10000/40000)"""
    if amount <= 0:
        return
    # 道具ID与PT类型是同一次收益的候选标识，通配任务也只写入一次。
    changed = _trigger_task_condition(ctx.db, uid, condition=300, delta=amount,
                                      param_candidates=(item_id, pt_id))
    changed += _trigger_task_condition(ctx.db, uid, condition=2021, delta=amount, param=item_id)
    _push_task_diff(ctx, uid, changed)


@bus.subscribe(Events.MONSTER_KILL)
def on_monster_kill(ctx, uid, monster_id=0, count=1, race=0, monster_type=0, **kwargs):
    """击杀怪物/视骸/精英/Boss (cond=403 击杀精英; cond=404 击杀Boss; cond=406 击杀指定种族)"""
    if count <= 0:
        return
    # Cond 401 means completing a configured stage (assignmentcfg.lua), never a kill.
    c2 = _trigger_task_condition(ctx.db, uid, condition=406, delta=count, param=race)
    c3 = []
    if monster_type == 1: # 精英怪
        c3 = _trigger_task_condition(ctx.db, uid, condition=403, delta=count)
    elif monster_type == 2: # 首领 Boss
        c3 = _trigger_task_condition(ctx.db, uid, condition=404, delta=count)
    _push_task_diff(ctx, uid, c2 + c3)


@bus.subscribe(Events.STAGE_FIRST_CLEAR)
def on_stage_first_clear(ctx, uid, stage_id=0, **kwargs):
    """首通关卡专属任务推进 (cond=400 首次通关指定关卡)"""
    if stage_id:
        c = _trigger_task_condition(ctx.db, uid, condition=400, delta=1, param=stage_id)
        _push_task_diff(ctx, uid, c)


@bus.subscribe(Events.PLAYER_LEVEL_UP)
def on_player_level_up(ctx, uid, old_lv=1, new_lv=1, stamina_gain=0, **kwargs):
    """
    账号升级事件订阅：
    1. 推进等级相关任务/成就 (如 cond=2 达到指定管理员等级)；
    2. 记录审计日志。
    """
    if hasattr(ctx, "log"):
        ctx.log(f"[TaskListener] 玩家 UID={uid} 等级提升: {old_lv} -> {new_lv}, 奖励体力={stamina_gain}")
    changed = []
    db = getattr(ctx, "db", None)
    if db:
        changed += _trigger_task_condition(db, uid, condition=2, delta=new_lv, set_value=True)
    if changed:
        _push_task_diff(ctx, uid, changed)


# ==================== 家园图鉴全量自愈服务 ====================

def _sync_main_story_stage_tasks(db, uid):
    with savepoint_transaction(db):
        cleared_stages = set()
        chapter_rows = db.query(
            "SELECT id FROM chapter WHERE uid=? AND COALESCE(clear_times, 0) > 0 ORDER BY id",
            (uid,)
        )
        for row in chapter_rows:
            try:
                stage_id = int(row.get("id") or 0)
            except (TypeError, ValueError):
                continue
            if stage_id > 0:
                cleared_stages.add(stage_id)
        if not cleared_stages:
            return []

        pending = []
        rows = _task_condition_candidates(db, uid, 401, task_type_filter=3, activity_zero_only=True)
        for row in rows:
            progress = min(int(row["need"] or 1), 1)
            if progress <= int(row["progress"] or 0):
                continue
            first_match = min(
                (stage_id for stage_id in _task_parameter_values(row["additional_parameter"])
                 if stage_id in cleared_stages),
                default=None,
            )
            if first_match is not None:
                pending.append((first_match, row["task_id"], progress))

        if pending:
            # Preserve the original first-matching-stage order, including ties.
            pending.sort(key=lambda change: change[0])
            db.executemany(_TASK_PROGRESS_UPSERT, (
                (uid, task_id, 3, progress, 0) for _, task_id, progress in pending
            ))

    return [dict(id=task_id, progress=progress, complete_flag=0) for _, task_id, progress in pending]


def sync_cleared_stage_tasks(db, uid):
    """Idempotently restore missing main-story cond=401 progress from chapter clear facts.

    Only task_type=3, activity_id=0 rows are eligible for auto-creation. Existing
    activity tasks are deliberately excluded from this historical backfill.
    """
    if not db or not uid:
        return []
    changed = []
    try:
        changed = _sync_main_story_stage_tasks(db, uid)
    except Exception as exc:
        logger.warning("sync_cleared_stage_tasks failed for uid=%s: %s", uid, exc)
    # Chapter19 completion is a dedicated permanent task counter, including old
    # accounts whose plot stages were completed through the all-clear preset.
    from plot_progress_service import sync_chapter19_tasks
    changed.extend(sync_chapter19_tasks(db, uid))
    return changed

def sync_dorm_illu_tasks(db, uid):
    """
    家园图鉴收集类任务全量自愈与校准 (Type 905):
    - cond=2013: 拥有修正者总数 (227001~227006, 227015, 227017, need: 10~80)
    - cond=2014: 拥有舞蹈总数 (227007, 227008, need: 35, 40)
    - cond=2015: 拥有家具种类数 (227009~227014, 227016, need: 50~350)
    返回变化的 changed diff 列表。
    """
    if not db or not uid:
        return []
    changed = []
    try:
        # 1. 修正者总数 (cond=2013)
        h_rows = db.query("SELECT COUNT(*) AS cnt FROM hero WHERE uid=? AND unlock=1", (uid,))
        h_cnt = int(h_rows[0]["cnt"]) if h_rows else 0
        if h_cnt > 0:
            changed += _trigger_task_condition(db, uid, condition=2013, delta=h_cnt, set_value=True)

        # 2. 舞蹈总数 (cond=2014)
        d_cnt = 0
        try:
            d_rows = db.query("SELECT COUNT(*) AS cnt FROM idol_dance_collection WHERE uid=?", (uid,))
            d_cnt = int(d_rows[0]["cnt"]) if d_rows else 0
        except Exception:
            pass
        if d_cnt > 0:
            changed += _trigger_task_condition(db, uid, condition=2014, delta=d_cnt, set_value=True)

        # 3. 家具种类数 (cond=2015，按持有数量>0的不同家具ID去重统计)
        f_rows = db.query("SELECT COUNT(DISTINCT furniture_id) AS cnt FROM backhome_furniture WHERE uid=? AND num>0", (uid,))
        f_cnt = int(f_rows[0]["cnt"]) if f_rows else 0
        if f_cnt > 0:
            changed += _trigger_task_condition(db, uid, condition=2015, delta=f_cnt, set_value=True)
    except Exception as e:
        pass
    return changed


@bus.subscribe(Events.SUMMER_PUB_PROGRESS)
def on_summer_pub_progress(ctx, uid, **kwargs):
    from summer_pub_service import notify_tasks
    notify_tasks(ctx, uid)


@bus.subscribe(Events.ROGUE_CARD_POST_FINISH)
def on_rogue_card_post_finish(ctx, uid, post_id=None, **kwargs):
    """诡谈夜话完成帖子：驱动 Condition 411008 (完成指定 post_id 帖子) 并原子下发差分帧"""
    if not uid or not post_id:
        return
    db = getattr(ctx, "db", None) if ctx else None
    if not db:
        from account_db import get_db
        db = get_db()
    changed = _trigger_task_condition(db, uid, condition=411008, delta=1, param=post_id)
    _push_task_diff(ctx, uid, changed)


@bus.subscribe(Events.ROGUE_CARD_PROGRESS)
def on_rogue_card_progress(ctx,uid,statistics=None,viewed_misc=0,**kwargs):
    from rogue_card_progress import notify_projection
    return notify_projection(ctx,uid,statistics or {},viewed_misc)


@bus.subscribe(Events.MUSIC_COMPLETE)
def on_music_complete(ctx, uid, **kwargs):
    from resident_music_service import notify_tasks
    return notify_tasks(ctx, uid)


@bus.subscribe(Events.PINBALL_CLEAR)
def on_pinball_clear(ctx, uid, **kwargs):
    from pinball_service import notify_tasks
    return notify_tasks(ctx, uid)


@bus.subscribe(Events.KADAS_PROGRESS)
def on_kadas_progress(ctx, uid, **kwargs):
    from kadas_race_service import notify_tasks
    return notify_tasks(ctx, uid)







@bus.subscribe(Events.VEHICLE_BALL_PROGRESS)
def on_vehicle_ball_progress(ctx, uid, **kwargs):
    from vehicle_ball_service import notify_tasks
    notify_tasks(ctx, uid)


@bus.subscribe(Events.HODUR_PROGRESS)
def on_hodur_progress(ctx, uid, **kwargs):
    from hodur_service import notify_tasks
    notify_tasks(ctx, uid)


@bus.subscribe(Events.ASH_PROGRESS)
def on_ash_progress(ctx, uid, **kwargs):
    from ash_service import notify_tasks
    notify_tasks(ctx, uid)


@bus.subscribe(Events.OSIRIS_STUDY_PROGRESS)
def on_osiris_study_progress(ctx, uid, **kwargs):
    from osiris_service import notify_tasks
    notify_tasks(ctx, uid)


@bus.subscribe(Events.SKULD_PROGRESS)
def on_skuld_progress(ctx, uid, **kwargs):
    from skuld_service import notify_tasks
    notify_tasks(ctx, uid)
