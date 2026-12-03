# -*- coding: utf-8 -*-
"""
weekly_challenge_service.py — 四大高难周常玩法（梦境再构/黑区净化/多维变量/迭代校验）
核心服务：惰性时间戳周期刷新、本地配置驱动的怪物/BOSS/词缀轮换、Protobuf 响应构建
"""
import os
import json
import time
import datetime
import random

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ----------------- 1. 周期与时间戳计算引擎（周四 05:00 / 周一与周四 05:00） -----------------

def get_next_thursday_5am(now_ts=None):
    """
    计算下一个周四 05:00:00（东八区/本地时间）的时间戳。
    用于：梦境再构 (Boss Challenge)、迭代校验 (Core Verification) 等周常。
    """
    if now_ts is None:
        now_ts = int(time.time())
    dt = datetime.datetime.fromtimestamp(now_ts)
    target_weekday = 3 # Thursday (0=Mon, ..., 3=Thu, ..., 6=Sun)
    days_ahead = target_weekday - dt.weekday()
    target_dt = dt.replace(hour=5, minute=0, second=0, microsecond=0) + datetime.timedelta(days=days_ahead)
    if target_dt.timestamp() <= now_ts:
        target_dt += datetime.timedelta(days=7)
    return int(target_dt.timestamp())

def get_next_monday_5am(now_ts=None):
    """
    计算下一个周一 05:00:00（东八区/本地时间）的时间戳。
    用于：多维变量 (Polyhedron) 周期轮换。
    """
    if now_ts is None:
        now_ts = int(time.time())
    dt = datetime.datetime.fromtimestamp(now_ts)
    target_weekday = 0 # Monday (0=Mon, ..., 6=Sun)
    days_ahead = target_weekday - dt.weekday()
    target_dt = dt.replace(hour=5, minute=0, second=0, microsecond=0) + datetime.timedelta(days=days_ahead)
    if target_dt.timestamp() <= now_ts:
        target_dt += datetime.timedelta(days=7)
    return int(target_dt.timestamp())

def get_next_semiweekly_5am(now_ts=None):
    """
    计算半周刷新（周一 05:00 或 周四 05:00）的下一个时间戳。
    用于：黑区净化 (Mythic / Hazard Zone) 失序深区周期轮换。
    """
    from mythic_cycle import bounds
    return bounds(now_ts)[1]

def get_weekly_cycle_id(now_ts=None, base_anchor=1700000000):
    if now_ts is None:
        now_ts = int(time.time())
    return int((now_ts - base_anchor) // 604800)


# ----------------- 2. 配置资产加载器 -----------------

_CATALOGS = {}


POLYHEDRON_POLICY_EXP = (60, 120, 180, 240, 300, 400, 500, 600, 700, 800,
                         920, 1040, 1160, 1280, 1400, 1520, 1640, 1760, 1880, 2000)


def get_polyhedron_cycle(now_ts=None):
    """多维历程统一按东八区周一05:00轮换，与宿主机时区无关。"""
    now_ts = int(time.time() if now_ts is None else now_ts)
    zone = datetime.timezone(datetime.timedelta(hours=8))
    now = datetime.datetime.fromtimestamp(now_ts, zone)
    start = (now - datetime.timedelta(days=now.weekday())).replace(
        hour=5, minute=0, second=0, microsecond=0)
    if start.timestamp() > now_ts:
        start -= datetime.timedelta(days=7)
    return int(start.timestamp()), int(start.timestamp()) + 604800


def get_polyhedron_activity(res_version=None, now_ts=None):
    import res_version_manager
    cfg = res_version_manager.get_version_config(res_version)
    start, end = get_polyhedron_cycle(now_ts)
    return dict(activity_id=int(cfg['polyhedron_activity_id']), start_time=start,
                stop_time=end, state=1, theme=int(cfg['theme_id']), template=73)

def _load_catalog(filename):
    if filename not in _CATALOGS:
        p = os.path.join(BASE_DIR, filename)
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                _CATALOGS[filename] = json.load(f)
        else:
            _CATALOGS[filename] = {}
    return _CATALOGS[filename]

def get_boss_catalog():
    data = _load_catalog("boss_challenge_data_complete.json")
    if not data:
        data = _load_catalog("boss_challenge_catalog.json")
    return data

def get_last_thursday_5am(now_ts=None):
    if now_ts is None:
        now_ts = int(time.time())
    next_thu = get_next_thursday_5am(now_ts)
    return next_thu - 7 * 86400

def get_daily_5am(now_ts=None):
    if now_ts is None:
        now_ts = int(time.time())
    dt = datetime.datetime.fromtimestamp(now_ts)
    today_5am = dt.replace(hour=5, minute=0, second=0, microsecond=0)
    if today_5am.timestamp() > now_ts:
        today_5am -= datetime.timedelta(days=1)
    return int(today_5am.timestamp())


# ----------------- 3. 梦境再构 (Boss Challenge) 数据构建 -----------------

def calc_boss_advance_score(diff_idx, time_idx_list, affix_idx_list, mode_id=101):
    """
    计算进阶梦境单首领得分：
    Score = 难度基础分(7000~14000) + 限时条件分(300~1000) + 自选词缀分之和(100~500/个)
    """
    cat = get_boss_catalog()
    modes = cat.get("advance_modes", {})
    m_info = modes.get(str(mode_id), modes.get(mode_id, {}))
    diff_points = m_info.get("difficult_point", [7000, 8500, 10000, 11000, 12000, 13000, 14000])
    
    score = 7000
    if 1 <= int(diff_idx) <= len(diff_points):
        score = diff_points[int(diff_idx) - 1]
        
    cond_pool = cat.get("condition_pool", {
        "1": {"point": 600}, "2": {"point": 500}, "3": {"point": 400},
        "4": {"point": 800}, "5": {"point": 1000}, "6": {"point": 300}
    })
    for tid in (time_idx_list or []):
        c_obj = cond_pool.get(str(tid), cond_pool.get(int(tid) if str(tid).isdigit() else 0, {}))
        score += int(c_obj.get("point") or 0)
        
    aff_pool = cat.get("affix_pool", {})
    for aid in (affix_idx_list or []):
        a_obj = aff_pool.get(str(aid), aff_pool.get(int(aid) if str(aid).isdigit() else 0, {}))
        score += int(a_obj.get("point") or 0)
        
    return int(score)


def get_boss_challenge_reward_items(reward_type, reward_val, area_id=4, mode_id=102):
    """
    根据 reward_type (1=星级 star, 2=积分 point) 和档位值，从 boss_challenge_data_complete 中提取真实道具掉落列表。
    """
    cat = get_boss_catalog()
    items = []
    if int(reward_type) == 1:
        areas = cat.get("normal_areas", {})
        area_obj = areas.get(str(area_id), areas.get(area_id, {}))
        for rew in area_obj.get("rewards", []):
            if int(rew.get("star", 0)) == int(reward_val):
                for d in rew.get("drops", []):
                    items.append({"id": int(d[0]), "num": int(d[1])})
                break
    elif int(reward_type) == 2:
        modes = cat.get("advance_modes", {})
        mode_obj = modes.get(str(mode_id), modes.get(mode_id, {}))
        for rew in mode_obj.get("rewards", []):
            if int(rew.get("point", 0)) == int(reward_val):
                for d in rew.get("drops", []):
                    items.append({"id": int(d[0]), "num": int(d[1])})
                break
    return items


def get_boss_challenge_data(uid, db, *, strict=False, now_ts=None, selection=None):
    """
    返回梦境再构当期动态数据：
    - sc_45201: mode, next_refresh_time, difficulty_list
    - sc_45001: 普通梦境 (boss_challenge_list, use_times, receive_star_list, area_id)
    - sc_45101: 进阶梦境 (advance_id, boss_list, receive_point_list)
    """
    now = int(time.time() if now_ts is None else now_ts)
    from boss_challenge_cycle import ADVANCE_GROUP_ROTATION_START, WEEK, bounds, seed_at
    cycle_start, next_rf, _ = bounds(now)
    cycle = seed_at(cycle_start)
    cat = get_boss_catalog()
    
    if selection is None and db and hasattr(db, "check_and_lazy_refresh_boss_challenge"):
        try:
            db.check_and_lazy_refresh_boss_challenge(uid, now)
        except Exception:
            if strict:
                raise
            pass

    # 1. 读取玩家梦境再构进度与模式
    user_saved_affixes = {}
    user_points = {}
    adv_heroes_map = {}
    adv_presets_map = {}
    
    normal_db_map = {}
    claimed_points = []
    claimed_stars = []
    user_mode = 0
    use_times = 0
    area_id = 4 # 默认异相层 (Lv80-100)
    advance_id = 101 # 默认扭曲梦境Ⅰ
    
    if db or selection:
        try:
            prog = selection
            if prog is None and hasattr(db, "get_boss_challenge_progress"):
                prog = db.get_boss_challenge_progress(uid)
            if prog is None and db:
                rows = db.query("SELECT * FROM boss_challenge_progress WHERE uid=?", (uid,))
                prog = rows[0] if rows else {}
            if prog:
                # 数据库保存本期有效种子；旧档首次采用时保留当时列表，
                # 周三不再重新按物理时间计算种子。
                if int(prog.get('last_weekly_ts') or 0) >= cycle_start:
                    cycle = int(prog.get('cycle_id') or cycle)
                if int(prog.get('last_weekly_ts') or 0) >= next_rf:
                    next_rf = int(prog['last_weekly_ts']) + 604800
                raw_mode = int(prog.get("mode") or 0)
                use_times = int(prog.get("use_times") or 0)
                area_id = int(prog.get("area_id") or 4)
                advance_id = int(prog.get("advance_id") or 101)
                if raw_mode in (3, 4):
                    area_id = raw_mode
                    user_mode = 1
                elif raw_mode in (101, 102):
                    advance_id = raw_mode
                    user_mode = 2
                elif raw_mode in (1, 2):
                    user_mode = raw_mode
                else:
                    user_mode = 0
        except Exception:
            if strict:
                raise
            pass
            
    if db:
        try:
            aff_rows = db.query("SELECT * FROM boss_challenge_affixes WHERE uid=?", (uid,))
            for r in aff_rows:
                user_saved_affixes[int(r["boss_id"])] = {
                    "affix_list": json.loads(r.get("affix_index_list") or "[]"),
                    "time_list": json.loads(r.get("time_index_list") or "[]"),
                    "diff_idx": int(r.get("diffculty_index") or 1)
                }
        except Exception:
            if strict:
                raise
            pass
            
        try:
            adv_rows = db.query("SELECT * FROM boss_challenge_advance WHERE uid=?", (uid,))
            for r in adv_rows:
                bid = int(r["boss_id"])
                user_points[bid] = int(r.get("score") or 0)
                adv_heroes_map[bid] = json.loads(r.get("used_heroes") or "[]")
                adv_presets_map[bid] = json.loads(r.get("last_heroes_cfg") or "[]")
        except Exception:
            if strict:
                raise
            pass
            
        try:
            score_rows = db.query("SELECT * FROM boss_challenge_scores WHERE uid=?", (uid,))
            for r in score_rows:
                bid = int(r["boss_id"])
                if bid not in user_points or user_points[bid] == 0:
                    user_points[bid] = int(r.get("score") or 0)
        except Exception:
            if strict:
                raise
            pass

        try:
            norm_rows = db.query("SELECT * FROM boss_challenge_normal WHERE uid=?", (uid,))
            for r in norm_rows:
                gid = int(r["group_id"])
                normal_db_map[gid] = {
                    "finish_stage": int(r.get("finish_stage") or 0),
                    "used_heroes": json.loads(r.get("used_heroes") or "[]"),
                    "last_heroes_cfg": json.loads(r.get("last_heroes_cfg") or "[]"),
                    "star_info": json.loads(r.get("star_info") or "[]")
                }
        except Exception:
            if strict:
                raise
            pass
            
        try:
            reward_rows = db.query("SELECT * FROM boss_challenge_claimed_rewards WHERE uid=?", (uid,))
            for r in reward_rows:
                if r.get("reward_type") == 1:
                    claimed_stars.append(int(r["reward_id"]))
                elif r.get("reward_type") == 2:
                    claimed_points.append(int(r["reward_id"]))
        except Exception:
            if strict:
                raise
            pass

    # 2. 扭曲梦境按周轮换。每组首位是特化首领，梦境Ⅰ只启用三位副首领。
    adv_pool = cat.get("advance_pool") or cat.get("advance_boss_pool", {})
    groups = cat.get("advance_rotation_groups", [])
    if groups and cycle_start >= ADVANCE_GROUP_ROTATION_START:
        week_index = (cycle_start - ADVANCE_GROUP_ROTATION_START) // WEEK
        group = groups[week_index % len(groups)]
        selected_pool_ids = group if advance_id == 102 else group[1:]
    else:
        # 保留生效前的周内名单，也兼容没有分组配置的旧目录。
        pool_keys = sorted(int(k) for k in adv_pool if str(k).isdigit()) or [20001, 20002, 20003, 20004]
        boss_count = 4 if advance_id == 102 else 3
        rnd_adv = random.Random(cycle * 10007 + 45101)
        selected_pool_ids = rnd_adv.sample(pool_keys, min(boss_count, len(pool_keys)))

    adv_boss_list = []
    for bid in selected_pool_ids:
        aff_conf = user_saved_affixes.get(bid, {
            "affix_list": [],
            "time_list": [],
            "diff_idx": 1
        })
        adv_boss_list.append({
            "id": int(bid),
            "unlock_timestamp": now - 86400,
            "max_point": user_points.get(bid, 0),
            "used_heroes": adv_heroes_map.get(bid, []),
            "last_heroes_cfg": adv_presets_map.get(bid, [0, 0, 0]),
            "affix_index_list": aff_conf.get("affix_list", []),
            "time_index_list": aff_conf.get("time_list", []),
            "diffculty_index": aff_conf.get("diff_idx", 1)
        })

    # 3. 普通梦境首领抽取（Area 3/4 3位首领）
    norm_areas = cat.get("normal_areas", {})
    cur_area = norm_areas.get(str(area_id), norm_areas.get(area_id, {}))
    area_groups = cur_area.get("boss_groups") or [5009, 5010, 5023, 5024, 5025, 5026]
    area_boss_nums = cur_area.get("boss_nums") or 3
    
    rnd_norm = random.Random(cycle * 10007 + 45001)
    selected_groups = rnd_norm.sample(area_groups, min(area_boss_nums, len(area_groups)))
    
    from boss_battle_identity import normal_boss_stages
    normal_boss_list = []
    for gid in selected_groups:
        nd = normal_db_map.get(gid, {})
        g_stages = normal_boss_stages(cat, area_id, gid)
        finish_stg = nd.get("finish_stage") or 0
        star_inf = nd.get("star_info") or []
        # 兼容曾直接存入结算明细的旧档；45001 和领奖都需要 0/1 星标。
        for row in star_inf:
            row["star_list"] = [
                star.get("is_achieve", 0) if isinstance(star, dict) else star
                for star in row.get("star_list", [])
            ]
        if area_id in (1, 2):
            star_inf = [row for row in star_inf if row.get("stage_id") in g_stages]
            if finish_stg not in g_stages:
                finish_stg = max((row["stage_id"] for row in star_inf), default=0)
        if not star_inf and finish_stg > 0 and g_stages:
            star_inf = [{"stage_id": finish_stg, "star_list": [1, 1, 1]}]
            
        normal_boss_list.append({
            "group_id": int(gid),
            "finish_stage": finish_stg,
            "used_heroes": nd.get("used_heroes", []),
            "last_heroes_cfg": nd.get("last_heroes_cfg", [0, 0, 0]),
            "star_info": star_inf,
            "unlock_timestamp": now - 86400
        })

    sc_45201_obj = {
        "mode": int(user_mode),
        "next_refresh_time": next_rf,
        "difficulty_list": [] if area_id in (1, 2) else [3, 4, 101, 102]
    }
    
    sc_45001_obj = {
        "use_times": use_times,
        "boss_challenge_list": normal_boss_list,
        "receive_star_list": claimed_stars,
        "area_id": int(area_id)
    }
    
    sc_45101_obj = {
        "advance_id": int(advance_id),
        "boss_list": adv_boss_list,
        "receive_point_list": claimed_points
    }
    
    return sc_45201_obj, sc_45001_obj, sc_45101_obj


# ----------------- 4. 黑区净化 (Mythic) 数据构建 -----------------

def get_mythic_data(uid, db):
    """
    返回黑区净化当期动态数据：
    - sc_44007: difficulty_list, superiority_affix_list, inferiority_affix_list, mythic_ultimate_affix_list, next_refresh_timestamp, recommend_team
    - sc_44009: clear_partition_id_list, main_partition_star_list, star_reward_provide_list
    - sc_44019: open_difficulty_list, difficulty, is_new_difficulty
    - sc_44021: stage_list
    - sc_44023: difficulty_id_can_choose, now_difficulty, receive_reward, clear_list, is_new_difficulty, challenge_info
    """
    import mythic_affix_cfg
    now = int(time.time())
    rot = mythic_affix_cfg.get_mythic_rotation(now)
    
    # 完整 13 档常规难度与真实分区 stage_id
    diff_list = []
    for d in range(1, 14):
        diff_list.append({
            "difficulty": d,
            "main_partition": {"partition": d, "stage_id": 3026000 + d},
            "sub_partition_list": [
                {"partition": d * 100 + 1, "stage_id": 3027000 + (d - 1) * 3 + 1},
                {"partition": d * 100 + 2, "stage_id": 3027000 + (d - 1) * 3 + 2},
                {"partition": d * 100 + 3, "stage_id": 3027000 + (d - 1) * 3 + 3}
            ]
        })
        
    user_diff = 10 # 默认选中难度 10 (可自由切换 1~13 档)
    
    if db:
        try:
            pub_rows = db.query("SELECT * FROM mythic_public WHERE uid=?", (uid,))
            if pub_rows and pub_rows[0].get("current_difficulty") is not None and pub_rows[0].get("current_difficulty") > 0:
                user_diff = pub_rows[0].get("current_difficulty")
        except Exception:
            pass
            
    # sc_44007: 全量词条与半周轮换数据
    sc_44007_obj = {
        "difficulty_list": diff_list,
        "superiority_affix_list": rot["superiority_affixes"],
        "inferiority_affix_list": rot["inferiority_affixes"],
        "mythic_ultimate_affix_list": rot["ultimate_affixes"],
        "next_refresh_timestamp": rot["next_refresh_timestamp"],
        "recommend_team": rot["recommend_team"]
    }
    
    # sc_44009: 常规黑区通关分区、星数与已领奖励
    from mythic_normal_service import payload as normal_payload
    sc_44009_obj = normal_payload(db, uid)
    
    # sc_44019: 已开放难度与当前选中难度
    sc_44019_obj = {
        "open_difficulty_list": [1001, 13, 12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1],
        "difficulty": user_diff,
        "is_new_difficulty": False
    }
    
    # sc_44021: 30 档最终失序深区关卡列表 (1~19 档单关，20~30 档双关)
    from mythic_final_service import catalog as final_catalog, profile as final_profile
    final_rows = final_catalog()[final_profile()]['difficulties']
    stage_list = [dict(difficulty_id=int(d), stage_id=final_rows[d]['stages'][rot['cycle_id'] % len(final_rows[d]['stages'])])
                  for d in sorted(final_rows,key=int)]
        
    sc_44021_obj = {
        "stage_list": stage_list
    }
    
    # sc_44023: 失序深区进度、可选档位、已通关、奖励领取与多队挑战状态
    final_prog = {
        "now_difficulty": 30,
        "can_choose_list": list(range(1, 31)),
        "receive_reward": [],
        "clear_list": [],
        "challenge_info": [],
        "is_new_difficulty": False
    }
    if db and hasattr(db, "get_mythic_final_progress"):
        try:
            final_prog = db.get_mythic_final_progress(uid)
        except Exception:
            pass
            
    sc_44023_obj = {
        "difficulty_id_can_choose": final_prog.get("can_choose_list", list(range(1, 31))),
        "now_difficulty": final_prog.get("now_difficulty", 30),
        "receive_reward": final_prog.get("receive_reward", []),
        "clear_list": final_prog.get("clear_list", []),
        "is_new_difficulty": final_prog.get("is_new_difficulty", False),
        "challenge_info": final_prog.get("challenge_info", [])
    }
    
    from new_player_service import enabled, payload
    if enabled(db,uid):
        sc_44009_obj=payload(db,uid,44009)
        sc_44019_obj=payload(db,uid,44019)
        sc_44023_obj=payload(db,uid,44023)
    return sc_44007_obj, sc_44009_obj, sc_44019_obj, sc_44021_obj, sc_44023_obj


# ----------------- 5. 多维变量 (Polyhedron) 数据构建 -----------------

def get_polyhedron_data(uid, db, res_version=None, *, now_ts=None):
    """
    返回多维变量当期动态数据：
    - sc_18001: 完整多维变量大厅与终端数据（由 account.db 动态驱动）
    """
    now = int(time.time() if now_ts is None else now_ts)
    import res_version_manager
    activity_id = int(res_version_manager.get_version_config(res_version)["polyhedron_activity_id"])
    
    # 1. 玩家已解锁英雄及星盘配置（从 polyhedron_hero 表读取）
    hero_rows = db.query("SELECT hero_id, astrolabe_1, astrolabe_2, astrolabe_3 FROM polyhedron_hero WHERE uid = ?", (uid,))
    unlocked_heroes = []
    for hr in hero_rows:
        astros = [x for x in [hr.get("astrolabe_1"), hr.get("astrolabe_2"), hr.get("astrolabe_3")] if x and x > 0]
        unlocked_heroes.append({
            "hero_id": hr["hero_id"],
            "astrolabe_id_list": astros
        })
    from new_player_service import enabled
    fresh_save=enabled(db,uid)
    if not unlocked_heroes:
        default_init_heroes = ([r['id'] for r in db.query('SELECT id FROM hero WHERE uid=? AND unlock=1',(uid,))]
                               if fresh_save else [1084,1094,1284])
        for hid in default_init_heroes:
            unlocked_heroes.append({"hero_id": hid, "astrolabe_id_list": []})
            db.upsert("polyhedron_hero", uid, {
                "hero_id": hid,
                "astrolabe_1": 0,
                "astrolabe_2": 0,
                "astrolabe_3": 0,
                "update_ts": now
            }, keys=("uid", "hero_id"))
    if fresh_save:
        owned={r['id'] for r in db.query('SELECT id FROM hero WHERE uid=? AND unlock=1',(uid,))}
        unlocked_heroes=[item for item in unlocked_heroes if item['hero_id'] in owned]

    # Empty persisted sets are authoritative, including a deliberate terminal reset.
    beacon_rows = db.query("SELECT beacon_id FROM polyhedron_beacon WHERE uid=?", (uid,))
    beacon_id_list = [r['beacon_id'] for r in beacon_rows]
    term_rows = db.query("SELECT terminal_id FROM polyhedron_terminal WHERE uid=?", (uid,))
    terminal_upgrades = [r['terminal_id'] for r in term_rows]
    diff_rows = db.query("SELECT difficulty_id FROM polyhedron_difficulty WHERE uid=? ORDER BY difficulty_id DESC", (uid,))
    clear_difficulties = [r['difficulty_id'] for r in diff_rows]
    art_rows = db.query("SELECT artifact_id,state FROM polyhedron_artifact WHERE uid=?", (uid,))
    manual_samples = [dict(id=r['artifact_id'],state=r['state']) for r in art_rows]

    # 6. 历程周期性刷新检测（仅重置维度偏移 Currency 45 与已领取记录）
    from polyhedron_service import PolyhedronRunManager
    PolyhedronRunManager.check_and_refresh_policy_cycle(uid, db, activity_id=activity_id, now_ts=now)

    # 7. Meta 元数据（游戏局内状态、重置次数、红点等）
    meta = db.get("polyhedron_meta", uid, "AND activity_id=?", (activity_id,))
    if not meta:
        meta = {
            "game_state": 1,
            "reset_times": 1,
            "already_challenge_times": 0,
            "is_new": 0
        }
        db.upsert("polyhedron_meta", uid, {
            "activity_id": activity_id,
            "game_state": 1,
            "reset_times": 1,
            "already_challenge_times": 0,
            "is_new": 0,
            "update_ts": now
        }, keys=("uid", "activity_id"))

    # 7. 历程已领取等级列表
    policy_rows = db.query("SELECT DISTINCT level FROM polyhedron_policy_claimed WHERE uid=?", (uid,))
    apply_id_list = [r["level"] for r in policy_rows] if policy_rows else []

    # 8. 局内进行中的对局状态恢复
    game_state = meta.get("game_state", 1)
    game_obj = {
        "state": game_state
    }
    from polyhedron_service import PolyhedronRunManager
    active_run = PolyhedronRunManager.load_run(uid, db)
    if active_run and active_run.get("state") in (2, 3):
        game_obj["state"] = active_run.get("state")
        game_obj["start_info"] = active_run.get("start_info", {})
        game_obj["progress"] = PolyhedronRunManager.build_progress_obj(active_run)

    sc_18001_obj = {
        "game": game_obj,
        "decision": {
            "apply_id_list": apply_id_list
        },
        "terminal": {
            "reset_times": meta.get("reset_times", 1),
            "upgrade_id_list": terminal_upgrades
        },
        "beacon_id_list": beacon_id_list,
        "unlocked_hero_list": unlocked_heroes,
        "activity_id": activity_id,
        "clear_difficulty_list": clear_difficulties,
        "manual": {
            "sample_list": manual_samples
        },
        "already_challenge_times": meta.get("already_challenge_times", 0),
        "is_new": meta.get("is_new", 0)
    }
    
    return sc_18001_obj


# ----------------- 6. 迭代校验 (Core Verification) 数据构建 -----------------

def get_core_verification_catalog():
    return _load_catalog("core_verification_catalog.json")

def get_core_verification_cl_catalog():
    return _load_catalog("core_verification_cl_catalog.json")

def get_core_verification_rewards_catalog():
    return _load_catalog("core_verification_rewards_complete.json")

def get_core_verification_custom_affix_catalog():
    """获取迭代校验自定义词条库（常规与特殊）"""
    return _load_catalog("core_verification_affix_custom.json")

def get_core_verification_cycle(now_ts=None):
    """迭代校验按东八区周四 05:00 轮换原生编号 1–16。"""
    from core_verification_cycle import period
    return period(now_ts)[2]

def calc_core_verification_super_score(info_id, diff=8, battle_time_ms=0, affix_list=None):
    """
    核算极值挑战得分：
    基础通关分（10000）+ 词条加权（每个+800）+ 时间加成（最高3000）。
    """
    affix_list = affix_list or []
    base_score = 10000
    affix_score = len(affix_list) * 800
    time_sec = battle_time_ms / 1000.0 if battle_time_ms > 1000 else float(battle_time_ms)
    time_bonus = max(0, int(3000 - time_sec * 20))
    return base_score + affix_score + time_bonus

def get_core_verification_stages(cycle):
    groups = {1: [], 2: []}
    for info in get_core_verification_catalog().get('cycle_info', {}).values():
        if int(info.get('cycle', 0)) == cycle:
            boss = int(info.get('boss_type', 0))
            if boss in groups:
                groups[boss].append(info)
    for boss, stages in groups.items():
        stages.sort(key=lambda row: int(row.get('difficult', 0)))
        if not stages:
            groups[boss] = [dict(id=cycle * 1000 + boss * 100 + diff, boss_type=boss, difficult=diff)
                            for diff in range(1, 9)]
    return groups[1], groups[2]


def get_core_verification_data(uid, db, now_ts=None):
    """
    返回迭代校验常规当期动态数据（构建 sc_75009 字典结构）：
    - now_cycle: 1~16
    - next_cycle: 下一周期
    - stage_info: 16 关列表 [Boss1 8关 + Boss2 8关]
    - reward_list: 已领奖励 ID 列表
    - lock_list: [{boss_type: 1, hero_list: [...]}, {boss_type: 2, hero_list: [...]}]
    - refresh_timestamp: 下个周四 05:00
    - affix_list: 玩家保存的自选词缀
    - max_score_info: {lock_list: [{boss_type: 1, hero_list: [...], score: ...}, ...]}
    """
    from core_verification_cycle import ROTATIONS, boss_key, period
    week, next_rf, now_cycle = period(now_ts)
    next_cycle = (now_cycle % ROTATIONS) + 1

    b1_stages, b2_stages = get_core_verification_stages(now_cycle)

    records = {}
    locks = {1: [], 2: []}
    claimed_rewards = []
    affixes = []
    super_scores = {}
    boss_progress = {}

    if db:
        try:
            if hasattr(db, "get_core_verification_stage_records"):
                records = db.get_core_verification_stage_records(uid, week)
            if hasattr(db, "get_core_verification_hero_locks"):
                locks = db.get_core_verification_hero_locks(uid, week)
            if hasattr(db, "get_core_verification_claimed_tasks"):
                claimed_rewards = db.get_core_verification_claimed_tasks(uid, week)
            if hasattr(db, "get_core_verification_affixes"):
                affixes = db.get_core_verification_affixes(uid)
            if hasattr(db, "get_core_verification_super_scores"):
                super_scores = db.get_core_verification_super_scores(uid)
            if hasattr(db, "get_core_verification_boss_progress"):
                boss_progress = db.get_core_verification_boss_progress(uid)
        except Exception:
            pass

    stage_info_list = []
    for s in b1_stages + b2_stages:
        sid = int(s["id"])
        rec = records.get(sid, {})
        if int(rec.get("sign", 0)) == 1:
            stage_info_list.append({
                "id": sid,
                "sign": 1,
                "min_time": int(rec.get("min_time", 0)),
                "score": int(rec.get("score", 0))
            })
        elif s["difficult"] <= boss_progress.get(boss_key(s.get("stage_id")), 0):
            # 原生解锁读取上一难度是否有记录；sign=0 不计入本期通关与奖励。
            stage_info_list.append({"id": sid, "sign": 0, "min_time": 0, "score": 0})

    b1_super_stage = b1_stages[-1]["id"] if b1_stages else 0
    b2_super_stage = b2_stages[-1]["id"] if b2_stages else 0
    b1_score = int(records.get(b1_super_stage, {}).get("score", 0))
    b2_score = int(records.get(b2_super_stage, {}).get("score", 0))

    sc_75009_obj = {
        "now_cycle": int(now_cycle),
        "next_cycle": int(next_cycle),
        "stage_info": stage_info_list,
        "reward_list": claimed_rewards,
        "lock_list": [
            {"boss_type": 1, "hero_list": locks.get(1, []), "score": int(b1_score)},
            {"boss_type": 2, "hero_list": locks.get(2, []), "score": int(b2_score)}
        ],
        "refresh_timestamp": int(next_rf),
        "affix_list": affixes,
        "max_score_info": {
            "lock_list": [
                {"boss_type": 1, "hero_list": locks.get(1, []), "score": max(b1_score, super_scores.get(b1_super_stage, 0))},
                {"boss_type": 2, "hero_list": locks.get(2, []), "score": max(b2_score, super_scores.get(b2_super_stage, 0))}
            ]
        }
    }
    return sc_75009_obj

# ----------------- 迭代校验·挑战模式 (Challenge Mode) 数据构建 -----------------

def get_core_verification_challenge_data(uid, db, activity_id=None):
    """
    根据 activity_id 构建挑战模式 (Mode 1~4) 动态协议数据。
    返回: (mode_num, sc_payload_obj, sc_89021_obj)
    """
    now = int(time.time())
    cl_cat = get_core_verification_cl_catalog()
    if activity_id is None:
        activity_id = 3539501

    activity_id = int(activity_id)
    prog = {}
    claimed_tasks = []
    badges = []
    if db:
        try:
            if hasattr(db, "get_core_verification_cl_progress"):
                prog = db.get_core_verification_cl_progress(uid, activity_id)
            if hasattr(db, "get_core_verification_cl_claimed_tasks"):
                claimed_tasks = db.get_core_verification_cl_claimed_tasks(uid, activity_id)
            if hasattr(db, "get_core_verification_cl_badges"):
                badges = db.get_core_verification_cl_badges(uid)
        except Exception:
            pass

    mode_num = 1
    stages_pool = {}
    for mkey in ["mode1", "mode2", "mode3", "mode4"]:
        m_stages = cl_cat.get(mkey, {})
        for sid, sinfo in m_stages.items():
            if int(sinfo.get("activity_id", 0)) == activity_id:
                mode_num = int(sinfo.get("mode", 1))
                stages_pool = m_stages
                break
        if stages_pool:
            break

    if not stages_pool:
        stages_pool = cl_cat.get("mode1", {})
        mode_num = 1

    common_stages_cfg = [s for s in stages_pool.values() if int(s.get("activity_id", 0)) == activity_id and int(s.get("stage_type", 0)) == 1]
    challenge_stages_cfg = [s for s in stages_pool.values() if int(s.get("activity_id", 0)) == activity_id and int(s.get("stage_type", 0)) == 2]

    unlocked_buffs = []
    total_cost_limit = 0
    common_stage_data_list = []
    for cs in common_stages_cfg:
        sid = int(cs["stage_id"])
        c_prog = prog.get(sid, {})
        is_clr = (c_prog.get("is_cleared", 0) == 1)
        if is_clr:
            unlocked_buffs.extend(cs.get("stage_buff", []))
            total_cost_limit += int(cs.get("cost_limit_up", 0))
        common_stage_data_list.append({
            "stage_id": sid,
            "is_cleared": is_clr,
            "heroes": c_prog.get("heroes", [])
        })

    main_stage_cfg = challenge_stages_cfg[0] if challenge_stages_cfg else {}
    main_sid = int(main_stage_cfg.get("stage_id", 3093001))
    main_prog = prog.get(main_sid, {})
    selected_buffs = main_prog.get("select_buffs", prog.get(0, {}).get("select_buffs", []))

    task_items = [{"assignment_id": int(tid), "state": 2} for tid in claimed_tasks]
    formatted_buffs = [
        {"buff_id": int(b), "level": 1, "type": 1} if isinstance(b, int) else b
        for b in sorted(set(unlocked_buffs) - {0})
    ]
    formatted_badges = [
        {"illustrated_id": int(b.get("id", b.get("illustrated_id", 0))), "time": int(b.get("unlock_timestamp", b.get("time", 0)))}
        for b in badges
    ]

    if mode_num == 1:
        from core_special_challenge import DAWN_CLEAR_TASKS, LEGACY
        if activity_id == LEGACY[1].stage:
            claimed = set(claimed_tasks)
            if db and hasattr(db, "get_core_verification_cl_claimed_tasks"):
                claimed.update(db.get_core_verification_cl_claimed_tasks(uid, LEGACY[1].main))
            ready = {tid for tid, sid in DAWN_CLEAR_TASKS.items() if prog.get(sid, {}).get("is_cleared")}
            task_items = [{"assignment_id": tid, "state": 2 if tid in claimed else 1}
                          for tid in sorted(claimed | ready)]
        sc_obj = {
            "challenge_stage": {
                "stage_id": main_sid,
                "max_challenge_value": int(main_prog.get("score", 0)),
                "recently_challenge_value": int(main_prog.get("score", 0)),
                "challenge_lock": main_prog.get("heroes", []),
                "challenge_buff": [b["buff_id"] if isinstance(b, dict) else b for b in selected_buffs]
            },
            "common_stage": [{"stage_id": s["stage_id"], "common_lock_id": s["heroes"]}
                             for s in common_stage_data_list],
            "buff_list": formatted_buffs,
            "finish_assignment_list": task_items,
            "first_enter": False
        }
    elif mode_num == 2:
        sc_obj = {
            "challenge_stage": {
                "stage_id": main_sid,
                "max_challenge_value": int(main_prog.get("score", 0)),
                "recently_challenge_value": int(main_prog.get("score", 0)),
                "cost_limit": total_cost_limit,
                "challenge_buff": selected_buffs
            },
            "common_stage": [{"stage_id": s["stage_id"], "common_lock_id": []} for s in common_stage_data_list],
            "finish_assignment_list": task_items,
            "first_enter": False
        }
    elif mode_num == 3:
        sc_obj = {
            "challenge_stage": {
                "stage_id": main_sid,
                "max_challenge_value": int(main_prog.get("score", 0)),
                "recently_challenge_value": int(main_prog.get("score", 0)),
                "challenge_buff": selected_buffs
            },
            "common_stage": [{"stage_id": s["stage_id"], "common_lock_id": []} for s in common_stage_data_list],
            "finish_assignment_list": task_items,
            "first_enter": False
        }
    else:
        # Mode 4 (sc_89801)
        from core_mode4_reward_service import task_states
        task_items = task_states(db, uid, activity_id) if db is not None else []
        c_stages = []
        for s in common_stage_data_list + challenge_stages_cfg:
            c_stages.append({
                "stage_id": s["stage_id"],
                "common_locks": []
            })
        sc_obj = {
            "common_stages": c_stages,
            "finish_assignment_list": task_items,
            "first_enter": False,
            "max_point": int(main_prog.get("score", 0))
        }

    sc_89021_obj = {
        "illustrated": formatted_badges
    }

    return mode_num, sc_obj, sc_89021_obj


# ----------------- 7. 介质攫取 (Equip Seizure) 数据构建与调度 -----------------

SEIZURE_TIMEZONE = datetime.timezone(datetime.timedelta(hours=8))


def get_seizure_day_start(now_ts):
    now = datetime.datetime.fromtimestamp(now_ts, SEIZURE_TIMEZONE)
    start = now.replace(hour=5, minute=0, second=0, microsecond=0)
    if now < start:
        start -= datetime.timedelta(days=1)
    return int(start.timestamp())


def get_equip_seizure_catalog():
    return _load_catalog("equip_seizure_catalog.json")

def get_seizure_period(now_ts=None):
    """积分和领奖在东八区周一、周四 05:00 刷新。"""
    from mythic_cycle import bounds
    return bounds(now_ts)


def is_seizure_progress_expired(progress, now_ts, period_start):
    expires = int(progress.get("refresh_ts") or 0)
    last_day = int(progress.get("last_day_tag") or 0)
    return 0 < expires <= now_ts or 0 < last_day < period_start


def get_next_seizure_affix_refresh(now_ts=None):
    """词缀与关卡同时在东八区每天 05:00 轮换。"""
    if now_ts is None:
        now_ts = int(time.time())
    return get_seizure_day_start(now_ts) + 24 * 60 * 60

def get_seizure_challenge_rate(now_ts=None):
    """
    介质攫取积分倍率：周六、周日 05:00 起为 1.2 倍，周一至周五 05:00 为 1.0 倍。
    """
    if now_ts is None:
        now_ts = int(time.time())
    dt = datetime.datetime.fromtimestamp(now_ts, SEIZURE_TIMEZONE)
    if dt.hour < 5:
        eff_dt = dt - datetime.timedelta(days=1)
    else:
        eff_dt = dt
    if eff_dt.weekday() in (5, 6): # Saturday=5, Sunday=6
        return 1.2
    return 1.0

def get_seizure_cycle_index(now_ts=None):
    """地图与词缀共用的游戏日索引，沿用地图轮换的起始日期。"""
    if now_ts is None:
        now_ts = int(time.time())
    game_day = datetime.datetime.fromtimestamp(get_seizure_day_start(now_ts), SEIZURE_TIMEZONE).date()
    return (game_day - datetime.date(2026, 1, 1)).days


def get_daily_seizure_stage_id(now_ts=None):
    """按游戏日轮换原生关卡。"""
    stages = get_equip_seizure_catalog().get("stages") or range(3070101, 3070127)
    return stages[get_seizure_cycle_index(now_ts) % len(stages)]

def get_seizure_affixes(now_ts=None):
    """
    根据当期词缀周期选择 2 个严格互补的增益词缀：
    - 词缀 1：属性偏移场（9201~9208，特定元素易伤 +100%）
    - 词缀 2：屏蔽无效化（9215~9222，敌人该元素以外抗性提高 90%，即唯独该元素不受减免）
    二者严格同元素匹配，确保玩家使用当期推荐属性角色出战。
    """
    cycle_idx = get_seizure_cycle_index(now_ts)
    elem_idx = cycle_idx % 8
    attr_affix = 9201 + elem_idx
    shield_affix = 9215 + elem_idx
    return [attr_affix, shield_affix]

def get_equip_seizure_data(uid, db, now_ts=None, *, strict=False):
    """
    返回介质攫取当期动态数据（构建 sc_35011 字典结构）：
    - stage_id
    - challenge_rate
    - affix_info: {affix_id_list, refresh_timestamp}
    - today_max_score
    - sum_score
    - refresh_timestamp
    - got_reward_id_list
    """
    now = int(time.time()) if now_ts is None else int(now_ts)
    _, next_score_refresh = get_seizure_period(now)
    next_affix_rf = get_next_seizure_affix_refresh(now)
    current_rate = get_seizure_challenge_rate(now)
    current_stage = get_daily_seizure_stage_id(now)
    current_affixes = get_seizure_affixes(now)
    
    prog = {
        "stage_id": current_stage,
        "challenge_rate": current_rate,
        "affix_id_list": current_affixes,
        "affix_refresh_ts": next_affix_rf,
        "today_max_score": 0,
        "sum_score": 0,
        "refresh_ts": next_score_refresh,
        "got_reward_id_list": [],
        "last_day_tag": get_seizure_day_start(now)
    }
    
    if db:
        try:
            if hasattr(db, "get_equip_seizure_progress"):
                prog = db.get_equip_seizure_progress(uid, now)
        except Exception:
            if strict:
                raise
            
    sc_35011_obj = {
        "stage_id": int(prog.get("stage_id") or current_stage),
        "challenge_rate": float(prog.get("challenge_rate") or current_rate),
        "affix_info": {
            "affix_id_list": prog.get("affix_id_list") or current_affixes,
            "refresh_timestamp": int(prog.get("affix_refresh_ts") or next_affix_rf)
        },
        "today_max_score": int(prog.get("today_max_score") or 0),
        "sum_score": int(prog.get("sum_score") or 0),
        "refresh_timestamp": int(prog.get("refresh_ts") or next_score_refresh),
        "got_reward_id_list": prog.get("got_reward_id_list") or []
    }
    return sc_35011_obj


def get_equip_seizure_reported_waves(battle_info):
    """原生 battle_record_data_type 42：介质攫取波数统计。"""
    ids = battle_info.get("record_data_ids")
    values = battle_info.get("record_data_numbers")
    if not isinstance(ids, list) or not isinstance(values, list) or len(ids) != len(values):
        return None
    waves = [value for key, value in zip(ids, values) if key == 42]
    if len(waves) == 1 and type(waves[0]) is int and waves[0] >= 0:
        return waves[0]
    return None


def calc_equip_seizure_score(enemy_dead=0, explicit_score=0, reported_waves=None):
    """
    波次优先用战报记录，缺记录时才从击杀估算。基础分和 Boss 悬赏仍采用拟合。
    当前拟合参考点：
    - 13 波（~60怪）：约 3,000 分；
    - 31 波（~142怪）：约 11,400 分；
    - 35 波（~156怪）：约 13,800 分；
    - 37 波（~165怪）：约 14,600 分；
    - 38~39 波（~174怪）：约 15,000 ~ 15,400 分；
    - 45+ 波极限冲层：达 20,000 ~ 24,000 满档。
    """
    if explicit_score > 0:
        return int(explicit_score), reported_waves or 0
    if reported_waves is not None:
        waves = reported_waves
    elif enemy_dead <= 0:
        waves = 0
    elif enemy_dead <= 91:
        waves = max(1, int(round(enemy_dead / 4.8)))
    else:
        # 20波及以上（每5波包含4波杂兵+1波单体Boss）
        rem_dead = enemy_dead - 91
        cycles = rem_dead / 20.2
        waves = max(1, int(round(19 + cycles * 5)))

    if waves == 0:
        return 0, 0

    score = 0
    # 基础波次分（阶梯递进）
    # 1-10 波: 220/波
    score += min(waves, 10) * 220
    # 11-20 波: 280/波
    if waves > 10:
        score += min(waves - 10, 10) * 280
    # 21-30 波: 420/波
    if waves > 20:
        score += min(waves - 20, 10) * 420
    # 31-40 波: 400/波
    if waves > 30:
        score += min(waves - 30, 10) * 400
    # 41+ 波: 500/波
    if waves > 40:
        score += (waves - 40) * 500

    # Boss / 精英专属击杀悬赏（从 20 波开始，每 5 波一个 Boss）
    bosses = max(0, (waves - 15) // 5)
    boss_bonus = 500 * bosses + 50 * bosses * (bosses - 1)

    total_score = score + boss_bonus
    return min(24000, max(200, total_score)), waves


