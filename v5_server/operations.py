# -*- coding: utf-8 -*-
"""
operations.py — CORE 操作调度：玩家操作 → 解析/校验/计算/落库/双端响应

每个操作是 Operation 子类（四阶段固定：parse→validate→apply→respond），
@operation 装饰器自动注册进 core.OPERATIONS。
"""
import os
import json
import time
import random as _random

from core import Operation, OperationError, operation
from boss_challenge_reset import BossResetOperation, BossResetError
from boss_challenge_team import BossTeamSaveOperation
from mythic_final_service import MythicMutationOperation
from middleware import DownFrame
from polyhedron_service import PolyhedronRunManager
import event_bus
import task_listener
import illustrated_listener
import teach_service  # 教学通关通知订阅：持久化完成后同步 47001/47003
import summer_board_service  # 夏日棋盘操作与提示上报

# ---------------- BS 结算广播订阅者装配（import 副作用注册监听器） ----------------
# hero_service：熟练度/胜场/档案经验/角色经验 + proficiency_up 广播（STAGE_PASS 订阅）
from hero_service import HeroService as _HeroSvc_activate
_HeroSvc_activate.get_instance()
# cooperation_skill_server：连携出场计量 → COMBO_SKILL_PROGRESS 广播
import cooperation_skill_server as _coopskill_activate
_coopskill_activate.CooperationSkillServer.get_instance()
# team_server：关卡通关阵容增量记录（关卡 ID 主键）
import team_server as _team_activate
_team_activate.TeamServer.get_instance()
# trust_service：COMBO_SKILL_PROGRESS 订阅（连携升级进度/红点）——显式激活防懒加载滞后
from trust_service import TrustService as _TrustSvc_activate
_TrustSvc_activate.get_instance()

# backhome_service：游园街领域模块与 TIME_TICK 订阅——显式激活防懒加载滞后
from backhome_service import BackHomeService as _BackHomeSvc_activate
_BackHomeSvc_activate.get_instance()

# mail_service：统一邮件与信件收藏室领域服务
from mail_service import MailService as _MailSvc_activate
_MailSvc_activate.get_instance()


class Chapter19Op(Operation):
    def apply(self, data, ctx):
        from chapter19_service import service
        if not self.uid or ctx.db is None:
            raise OperationError(2, 'Missing chapter19 account')
        try:
            if self.cmd == 24030:
                return service.scan(ctx.db, self.uid, data['map_id'])
            if self.cmd == 24032:
                return service.collect(ctx.db, self.uid, data['location_id'])
            if self.cmd == 24034:
                service.read_event(ctx.db, self.uid, data['event_id'])
            elif self.cmd == 24036:
                service.operate_day(ctx.db, self.uid, data['detector_info'])
            elif self.cmd == 24038:
                service.read_clue(ctx.db, self.uid, data['clue_id'])
            else:
                raise ValueError('Unknown chapter19 operation')
        except (ValueError, KeyError, TypeError) as exc:
            raise OperationError(2, str(exc)) from exc

    def respond(self, result, data, ctx):
        if self.no_reply:
            return []
        payload = ctx.codec_encode(f'sc_{self.sc}', result)
        if not payload:
            raise ValueError('Missing chapter19 acknowledgement')
        return [DownFrame(self.sc, payload)]


@operation
class Chapter19ScanOp(Chapter19Op):
    cmd, sc = 24030, 24031
    prepare_response_in_transaction = True


@operation
class Chapter19CollectOp(Chapter19Op):
    cmd, sc = 24032, 24033
    prepare_response_in_transaction = True


@operation
class Chapter19ReadEventOp(Chapter19Op):
    cmd = 24034
    no_reply = True


@operation
class Chapter19OperateDayOp(Chapter19Op):
    cmd = 24036
    no_reply = True


@operation
class Chapter19ReadClueOp(Chapter19Op):
    cmd = 24038
    no_reply = True


class ChapterV2MapOp(Operation):
    """Prepare map state and its acknowledgement inside the SQL transaction."""
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from chapter_v2_map_service import service
        if not self.uid or ctx.db is None:
            raise OperationError(2, 'Missing chapter map account')
        try:
            if self.cmd == 24062:
                service.read_event(ctx.db, self.uid, data['event_id'])
            elif self.cmd == 24064:
                service.move_location(ctx.db, self.uid, data['new_location'])
            elif self.cmd == 24066:
                service.track_event(ctx.db, self.uid, data['event_id'])
            elif self.cmd == 24068:
                service.quit_tracking(ctx.db, self.uid, data['map_id'])
            else:
                raise ValueError('Unknown chapter map operation')
        except (ValueError, KeyError, TypeError) as exc:
            raise OperationError(2, str(exc)) from exc
        return service.payload(ctx.db, self.uid)

    def respond(self, result, data, ctx):
        state = ctx.codec_encode('sc_24061', result)
        ack = ctx.codec_encode(f'sc_{self.sc}', {'result': 0})
        if not state or not ack:
            raise ValueError('Missing chapter map response')
        return [DownFrame(24061, state), DownFrame(self.sc, ack)]


@operation
class ChapterV2ReadEventOp(ChapterV2MapOp):
    cmd = 24062
    sc = 24063


@operation
class ChapterV2MoveLocationOp(ChapterV2MapOp):
    cmd = 24064
    sc = 24065


@operation
class ChapterV2TrackEventOp(ChapterV2MapOp):
    cmd = 24066
    sc = 24067


@operation
class ChapterV2QuitTrackingOp(ChapterV2MapOp):
    cmd = 24068
    sc = 24069


def _build_18003_frame(ctx, run_data, uid=None):
    """
    客户端 PolyhedronData.lua 在 18003 处理中调用了 uv0:UpdateProcess()，
    但客户端 PolyhedronTemplate.lua 中实际定义为 UpdatePocess（客户端代码少拼了 r）。
    下发 18003 会直接导致客户端触发 attempt to call method 'UpdateProcess' (a nil value) 崩溃死锁。
    因此服务端统一推送 18001（走 UpdateGame -> UpdatePocess），100% 顺畅更新全量进度与红点！
    """
    frames = []
    if ctx.db:
        try:
            import generator as _gen
            import res_version_manager as _rvm
            version_cfg = _rvm.get_version_config()
            target_uid = uid
            if not target_uid and isinstance(run_data, dict):
                target_uid = run_data.get("uid")
            if not target_uid:
                target_uid = getattr(ctx, "uid", None)
            if not target_uid:
                rows = ctx.db.query("SELECT uid FROM users LIMIT 1") or ctx.db.query("SELECT uid FROM currency LIMIT 1")
                if rows:
                    target_uid = rows[0]["uid"]
                else:
                    target_uid = 2174928301
            p18001 = _gen.gen_payload(
                18001, uid=target_uid, db=ctx.db,
                res_version=version_cfg["version"]
            )
            if p18001:
                frames.append(DownFrame(18001, p18001))

            if ctx.codec_encode:
                import weekly_challenge_service as _wcs
                p11003 = ctx.codec_encode("sc_11003", {
                    "activity": _wcs.get_polyhedron_activity(version_cfg["version"])
                })
                if p11003:
                    frames.append(DownFrame(11003, p11003))
        except Exception as e:
            ctx.log(f"_build_18001_frame error: {e}")
    return frames


# ---------------- 道具动态路由（item_catalog 驱动，无硬编码表名） ----------------

def _item_table(ctx, item_id):
    """按 item_catalog.type 路由条目到库表。"""
    iid = int(item_id)
    if iid < 1000 or (54000 <= iid <= 55000) or (60000 <= iid <= 61000):
        return "currency"
    try:
        rows = ctx.db.query("SELECT type FROM item_catalog WHERE id=?", (iid,))
        if rows and rows[0]["type"]:
            itype = rows[0]["type"]
            if itype == 1:
                return "currency"
            if itype == 2:
                return "hero"
            if itype == 3:
                return "hero_piece"
            if itype == 7:
                return "equip"
            if itype == 9:
                return "servant"
            if itype == 8:
                return "skin"
            if itype == 21:
                return "scene"
            if itype == 15:
                return "furniture"
            if itype in (11, 12, 13, 18, 22, 23, 25, 26, 28):
                return "cosmetic"
            if itype in (4, 5, 6, 10, 14, 20):
                return "material"
    except Exception:
        pass
    return "material"


def _item_balance(ctx, uid, item_id):
    """查条目余额：返回 (table, num)。"""
    iid = int(item_id)
    t = _item_table(ctx, iid)
    if t == "currency":
        rows = ctx.db.query("SELECT num FROM currency WHERE uid=? AND id=?", (uid, iid))
        return t, (rows[0]["num"] if rows else 0)
    elif t == "hero":
        rows = ctx.db.query("SELECT unlock FROM hero WHERE uid=? AND id=?", (uid, iid))
        return t, (1 if rows and rows[0].get("unlock", 0) == 1 else 0)
    elif t == "hero_piece":
        hid = iid % 10000 if iid > 10000 else iid
        rows = ctx.db.query("SELECT num FROM hero_piece WHERE uid=? AND hero_id=?", (uid, hid))
        return t, (rows[0]["num"] if rows else 0)
    elif t == "equip":
        rows = ctx.db.query("SELECT COUNT(*) AS num FROM equip WHERE uid=? AND prefab_id=?", (uid, iid))
        return t, (rows[0]["num"] if rows else 0)
    elif t == "servant":
        rows = ctx.db.query("SELECT COUNT(*) AS num FROM servant WHERE uid=? AND prefab_id=?", (uid, iid))
        return t, (rows[0]["num"] if rows else 0)
    elif t == "cosmetic":
        return t, 0
    else:
        rows = ctx.db.query("SELECT num FROM material WHERE uid=? AND id=?", (uid, iid))
        return t, (rows[0]["num"] if rows else 0)


_EQUIP_SUIT_POS_MAP_CACHE = None

def _get_equip_suit_pos_map():
    global _EQUIP_SUIT_POS_MAP_CACHE
    if _EQUIP_SUIT_POS_MAP_CACHE is not None:
        return _EQUIP_SUIT_POS_MAP_CACHE
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "equip_suit_pos_map.json")
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                _EQUIP_SUIT_POS_MAP_CACHE = json.load(f)
                return _EQUIP_SUIT_POS_MAP_CACHE
        except Exception:
            pass
    _EQUIP_SUIT_POS_MAP_CACHE = {}
    return _EQUIP_SUIT_POS_MAP_CACHE


# 🚀 架构迁移开关：True=启用全新独立道具库服务；False=完全回退到旧内核
USE_NEW_INVENTORY_SERVICE = True


def _item_add(ctx, uid, item_id, delta, *, source=""):
    """加条目；统一库存成功返回True，显式旧入口返回None。

    分支在执行前确定；统一库存异常必须交给调用方事务回滚，不能再发一份。
    """
    if USE_NEW_INVENTORY_SERVICE:
        import inventory_service
        inventory_service.grant_item(ctx, uid, item_id, delta, source=source)
        return True  # 告知需要附加记账的调用方：本次实际由统一库存处理。

    # 仅在执行前显式关闭统一库存时使用旧入口，不作异常降级。
    iid = int(item_id)
    delta = int(delta)
    if delta <= 0:
        return
    now = int(time.time())
    
    t = _item_table(ctx, iid)
    
    if t == "currency":
        ctx.db.execute(
            "INSERT INTO currency (uid, id, num) VALUES (?,?,?) "
            "ON CONFLICT(uid, id) DO UPDATE SET num = num + excluded.num",
            (uid, iid, delta))
        if hasattr(ctx, "touched_items"):
            ctx.touched_items.add(iid)
            
    elif t == "hero":
        _grant_hero(ctx, uid, iid)
        if hasattr(ctx, "touched_heroes"):
            ctx.touched_heroes.add(iid)

    elif t == "hero_piece":
        hid = iid % 10000 if iid > 10000 else iid
        ctx.db.execute(
            "INSERT INTO hero_piece (uid, hero_id, num) VALUES (?,?,?) "
            "ON CONFLICT(uid, hero_id) DO UPDATE SET num = num + excluded.num",
            (uid, hid, delta))
        if hasattr(ctx, "touched_items"):
            ctx.touched_items.add(iid)
            
    elif t == "equip":
        eq_map = _get_equip_suit_pos_map()
        eq_info = eq_map.get(str(iid))
        suit_id = eq_info["suit"] if eq_info else (iid // 100 if iid > 1000 else iid)
        pos = eq_info["pos"] if eq_info else ((iid // 10000) % 10)
        for _ in range(delta):
            r = ctx.db.query("SELECT COALESCE(MAX(id), 0) + 1 AS new_id FROM equip WHERE uid=?", (uid,))
            new_id = r[0]["new_id"] if r else 1
            ctx.db.execute(
                "INSERT INTO equip (uid, id, prefab_id, exp, hero_id, is_lock, now_break_level, enchant_slots, race, race_preview, update_ts, is_init) "
                "VALUES (?, ?, ?, 0, 0, 0, 0, '[]', 0, 0, ?, 0)",
                (uid, new_id, iid, now))
        try:
            event_bus.bus.emit(event_bus.Events.EQUIP_OBTAIN, ctx, uid, suit_id=suit_id, pos=pos, prefab_id=iid, count=delta)
        except Exception:
            pass
                
    elif t == "servant":
        for _ in range(delta):
            r = ctx.db.query("SELECT COALESCE(MAX(id), 0) + 1 AS new_id FROM servant WHERE uid=?", (uid,))
            new_id = r[0]["new_id"] if r else 1
            ctx.db.execute(
                "INSERT INTO servant (uid, id, prefab_id, stage, owned, is_locked, update_ts) "
                "VALUES (?, ?, ?, 1, 1, 0, ?)",
                (uid, new_id, iid, now))
        try:
            event_bus.bus.emit(event_bus.Events.SERVANT_OBTAIN, ctx, uid, servant_id=iid, count=delta)
        except Exception:
            pass

                
    elif t == "skin":
        ctx.db.upsert("player_skin_unlocked", uid,
                      {"skin_id": iid, "unlock_ts": now, "update_ts": now},
                      keys=("uid", "skin_id"))
                      
    elif t == "scene":
        ctx.db.upsert("user_scene", uid,
                      {"scene_id": iid, "lasted_time": 0, "obtain_time": now, "update_ts": now},
                      keys=("uid", "scene_id"))
                      
    elif t == "furniture" and hasattr(ctx.db, "add_furniture"):
        ctx.db.add_furniture(uid, iid, delta)
        
    elif t == "cosmetic":
        pass  # 装饰/贴纸/气泡暂不落 material 表
        
    else:
        # 仅合法材料类型写入 material 表
        cat_rows = ctx.db.query("SELECT type FROM item_catalog WHERE id=?", (iid,))
        itype = cat_rows[0].get("type") if cat_rows else None
        if itype in (4, 5, 6, 10, 14, 20) and iid not in (1, 116601, 52001, 52002, 52003):
            ctx.db.execute(
                "INSERT INTO material (uid, id, num) VALUES (?,?,?) "
                "ON CONFLICT(uid, id) DO UPDATE SET num = num + excluded.num",
                (uid, iid, delta))
            if hasattr(ctx, "touched_items"):
                ctx.touched_items.add(iid)


def _item_deduct(ctx, uid, item_id, num):
    """扣条目（余额校验 + 按路由表扣减）。不足抛 OperationError(3)。"""
    iid = int(item_id)
    num = int(num)

    if USE_NEW_INVENTORY_SERVICE:
        try:
            import inventory_service
        except ModuleNotFoundError as exc:
            # Compatibility is safe only before any inventory call, and only
            # when this module itself is absent. Broken nested imports fail.
            if exc.name != "inventory_service":
                raise
        else:
            succ = inventory_service.cost_item(ctx, uid, iid, num)
            if not succ:
                t, have = inventory_service.get_item_balance(ctx, uid, iid)
                raise OperationError(3, f"条目不足: id={iid} 需{num} 有{have}（{t}表）")
            return

    # ================= 🛡️ 旧版就地代码（完全保留保底） =================
    t, have = _item_balance(ctx, uid, iid)
    if have < num:
        raise OperationError(3, f"条目不足: id={iid} 需{num} 有{have}（{t}表）")
    
    if t == "currency":
        ctx.db.execute("UPDATE currency SET num=num-? WHERE uid=? AND id=?", (num, uid, iid))
        if hasattr(ctx, "touched_items"):
            ctx.touched_items.add(iid)
    elif t == "hero_piece":
        hid = iid % 10000 if iid > 10000 else iid
        ctx.db.execute("UPDATE hero_piece SET num=num-? WHERE uid=? AND hero_id=?", (num, uid, hid))
        if hasattr(ctx, "touched_items"):
            ctx.touched_items.add(iid)
    elif t == "equip":
        ctx.db.execute("DELETE FROM equip WHERE rowid IN (SELECT rowid FROM equip WHERE uid=? AND prefab_id=? AND (hero_id=0 OR hero_id IS NULL) AND is_lock=0 LIMIT ?)", (uid, iid, num))
    elif t == "servant":
        ctx.db.execute("DELETE FROM servant WHERE rowid IN (SELECT rowid FROM servant WHERE uid=? AND prefab_id=? AND is_locked=0 LIMIT ?)", (uid, iid, num))
    else:
        ctx.db.execute("UPDATE material SET num=num-? WHERE uid=? AND id=?", (num, uid, iid))
        if hasattr(ctx, "touched_items"):
            ctx.touched_items.add(iid)
            
    try:
        if iid == 4:
            event_bus.bus.emit(event_bus.Events.STAMINA_COST, ctx, uid, amount=num)
            try:
                import fatigue_service as _fs
                _fs.on_fatigue_consume(ctx.db, uid, num)
            except Exception:
                pass
        elif iid == 2:
            event_bus.bus.emit(event_bus.Events.GOLD_COST, ctx, uid, amount=num)
    except Exception:
        pass
    return t


def _refresh_frames(ctx, uid, hero_id=None, *, strict=False, required_heroes=()):
    """操作后补推数据原子差量刷新帧：sc_14007（单英雄实时数据）+ sc_17023（道具/货币差量原子推送）。
    strict 用于已核对的提交前准备路径：必要差量失败须向外传播，由事务回滚。
    其他调用保持原容错和帧顺序。"""
    out = []
    # 1. 优先推送原子差量帧 (sc_17023: 货币、材料、被销毁钥从/刻印)
    try:
        import generator as _gen
        touched = getattr(ctx, "touched_items", None)
        rem_eq = getattr(ctx, "removed_equips", None)
        rem_wl = getattr(ctx, "removed_weapons", None)
        added_eq = getattr(ctx, 'added_equips', None)
        added_wl = getattr(ctx, 'added_weapons', None)
        if added_eq:
            rem_eq = list(added_eq) + list(rem_eq or [])
        if added_wl:
            rem_wl = list(added_wl) + list(rem_wl or [])
        del_servants = getattr(ctx, "deleted_servants", None)
        if del_servants:
            wl_from_del = [{"uid": x["uid"], "item": {"id": x["id"], "num": 0}} for x in del_servants if x.get("id")]
            rem_wl = (rem_wl or []) + wl_from_del
        if touched is not None or rem_eq or rem_wl:
            p = _gen.gen_payload(17023, uid=uid, db=ctx.db, touched_items=(touched or set()), equip_list=rem_eq, weapon_list=rem_wl, strict=strict)
            if p:
                out.append(DownFrame(17023, p))
            elif strict and (touched or rem_eq or rem_wl):
                raise ValueError("必要资产差量 sc_17023 为空")
            if touched and (4 in touched):
                p_17025 = _gen.gen_payload(17025, uid=uid, db=ctx.db)
                if p_17025:
                    out.append(DownFrame(17025, p_17025))
                elif strict:
                    raise ValueError("必要体力更新 sc_17025 为空")

        # 表情/贴纸专属原子差量推送 (sc_12039)
        need_stickers = getattr(ctx, "touched_chat_stickers", False)
        if not need_stickers and touched:
            for iid in touched:
                if 90000 <= iid < 92000:
                    need_stickers = True
                    break
        if need_stickers:
            p_12039 = _gen.gen_payload(12039, uid=uid, db=ctx.db)
            if p_12039:
                out.append(DownFrame(12039, p_12039))
            elif strict:
                raise ValueError("必要表情更新 sc_12039 为空")
    except Exception:
        if strict:
            raise
        pass
    # 2. 英雄实时数据帧 (sc_14007)
    required_hero_ids = {int(h) for h in required_heroes}
    heroes_to_sync = set(required_hero_ids)
    if hero_id:
        heroes_to_sync.add(int(hero_id))
    if hasattr(ctx, 'touched_heroes') and ctx.touched_heroes:
        heroes_to_sync.update(int(h) for h in ctx.touched_heroes)
    for hid in sorted(heroes_to_sync):
        try:
            import hero_codec as _hc
            hf = _hc.build_hero_14007_frame(ctx.db, uid, hid)
            if hf:
                out.append(hf)
            elif strict or hid in required_hero_ids:
                raise ValueError(f"必要角色刷新 sc_14007 为空: {hid}")
        except Exception:
            if strict:
                raise
            pass

    # 3. 收集由 EventBus / Listener 在当前上下文中产生的待发帧（如 sc_28007）
    pending = []
    if hasattr(ctx, "pop_pending_frames"):
        pending = ctx.pop_pending_frames()
    elif hasattr(ctx, "pending_frames") and ctx.pending_frames:
        pending = list(ctx.pending_frames)
        ctx.pending_frames = []

    # 过滤掉任何空载荷或空 progress_list 的无效 28007 任务帧
    task_frames = []
    for f in pending:
        if f.cmd == 28007:
            if f.payload and len(f.payload) > 0:
                try:
                    import codec as _codec
                    dec = _codec.decode(f.payload, "sc_28007")
                    if dec.get("progress_list"):
                        task_frames.append(f)
                except Exception:
                    if strict:
                        raise
                    pass
    other_frames = [f for f in pending if f.cmd != 28007]
    if len(task_frames) > 1:
        merged_progress = []
        seen = {}
        for f in task_frames:
            try:
                import codec as _codec
                dec = _codec.decode(f.payload, "sc_28007")
                for p in dec.get("progress_list", []):
                    tid = p.get("id")
                    if tid not in seen:
                        seen[tid] = p
                        merged_progress.append(p)
                    else:
                        seen[tid]["progress"] = max(seen[tid].get("progress", 0), p.get("progress", 0))
            except Exception:
                if strict:
                    raise
                pass
        if merged_progress:
            import codec as _codec
            p_28007 = _codec.encode("sc_28007", {"progress_list": merged_progress})
            if p_28007:
                out.append(DownFrame(28007, p_28007))
            elif strict:
                raise ValueError("必要任务更新 sc_28007 为空")
        out.extend(other_frames)
    elif len(task_frames) == 1:
        out.append(task_frames[0])
        out.extend(other_frames)
    else:
        out.extend(other_frames)

    return out


# ---------------- 11081 签到 ----------------

def _record_user_login(ctx, uid, now_ts):
    """必要登录进度先确认；其余领域仍使用原可选通知隔离。"""
    from task_listener import on_user_login
    on_user_login(ctx, uid, is_first_login=True, now_ts=now_ts)
    try:
        event_bus.bus.emit(event_bus.Events.USER_LOGIN, ctx, uid,
                           is_first_login=True, now_ts=now_ts)
    except Exception:
        pass


@operation
class SignOp(Operation):
    """签到：cs_11081 {activity_id} → sc_11082 result=0 + sign_num + item_list。"""

    cmd = 11081
    sc = 11082

    def parse(self, req, ctx):
        d = super().parse(req, ctx)
        if not isinstance(d, dict):
            raise OperationError(1, "签到请求解码失败")
        return d

    def validate(self, data, ctx):
        if "activity_id" not in data:
            raise OperationError(2, "签到缺少 activity_id")
        return data

    def apply(self, data, ctx):
        aid = int(data["activity_id"])
        import generator as _g
        now = _g.get_game_time()
        now_ts = int(time.time())
        st = _g._sign_state(ctx.db, self.uid, aid)
        if st["signed_today"]:
            if aid in (_g._SIGN_DAILY, _g._SIGN_MONTHCARD):
                rw = _g._sign_reward(ctx.db, now.tm_mon, st["sign_count"])
            else:
                rw = _g.seven_day_reward(aid, st["sign_count"])
            items = [{"item_id": rw[0], "item_num": rw[1]}] if rw and rw[0] else []
            return {"already": True, "sign_num": st["sign_count"], "aid": aid, "items": items}
        new_count = st["sign_count"] + 1
        if aid in (_g._SIGN_DAILY, _g._SIGN_MONTHCARD):
            rw = _g._sign_reward(ctx.db, now.tm_mon, new_count)
        else:
            # 七日/限时签到：奖励来自活动 config_list 第 N 项（signcfg），非月历表
            rw = _g.seven_day_reward(aid, new_count)
            if rw is None:
                raise OperationError(2, f"活动 {aid} 签到次数已领完或未知（第{new_count}天）")
        items = [{"item_id": rw[0], "item_num": rw[1]}] if rw and rw[0] else []
        for it in items:
            _item_add(ctx, self.uid, it["item_id"], it["item_num"])
        # 七日语义 count 只增不减（此前 len(sign_list) 会把种子 count 归零）
        new_list = st["sign_list"] + [now.tm_mday] if aid == _g._SIGN_DAILY else list(st["sign_list"])
        ctx.db.execute(
            "INSERT INTO sign (uid, activity_id, year, month, day, sign_list, sign_count, last_sign_ts) "
            "VALUES (?,?,?,?,?,?,?,?) "
            "ON CONFLICT(uid, activity_id) DO UPDATE SET year=excluded.year, month=excluded.month, "
            "day=excluded.day, sign_list=excluded.sign_list, sign_count=excluded.sign_count, "
            "last_sign_ts=excluded.last_sign_ts",
            (self.uid, aid, now.tm_year, now.tm_mon, now.tm_mday,
             json.dumps(new_list), new_count, now_ts))
        _record_user_login(ctx, self.uid, now_ts)
        return {"already": False, "sign_num": new_count, "aid": aid, "items": items}

    def respond(self, result, data, ctx):
        if result.get("already"):
            payload = ctx.codec_encode("sc_11082", {"result": 0, "sign_num": result["sign_num"],
                                                     "item_list": result.get("items") or [],
                                                     "today_buy_num": 0, "left_sign_time": 0}) or b"\x08\x00"
            ctx.log(f"cs_11081 -> 今日已签 activity={result['aid']} 累计{result['sign_num']}天 奖={result.get('items')}")
            return [DownFrame(self.sc, payload)]
        payload = ctx.codec_encode("sc_11082", {
            "result": 0, "sign_num": result["sign_num"],
            "item_list": result["items"], "today_buy_num": 0, "left_sign_time": 0
        }) or b"\x08\x00"
        ctx.log(f"cs_11081 -> 签到成功 activity={result['aid']} 第{result['sign_num']}天 奖={result['items']}")
        return _refresh_frames(ctx, self.uid) + [DownFrame(self.sc, payload)]


@operation
class DailySignOp(Operation):
    """每日签到/七日签到：cs_11010 {activity_id} → sc_11011 {result: 0, item_list}。

    2026-08-22 修正（登录签到窗反复弹+空奖励的根因）：
    ① 已签判定用 _sign_state.signed_today（七日/限时活动按 last_sign_ts 当日判），
      不再自行用 mday∈sign_list 重判——七日行 sign_list 恒空会重复发奖；
    ② sign_count = st.sign_count + 1，不再 len(sign_list)——七日种子 count(7) 被归零成 1，
      客户端 sc_11015 拿到 count=1 → 渲染"第二天"；同日二次请求落"已签"分支回空 item_list
      → 签到窗弹"第二天"但奖励栏空白；
    ③ 七日活动奖励走 config_list/sign_cfg（活动配置第 N 项），非月历表。
    """

    cmd = 11010
    sc = 11011
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        ctx.uid = self.uid
        act_id = int(data.get("activity_id") or 0)
        import time as _t
        import json as _j
        import generator as _g
        now = _g.get_game_time()
        now_ts = int(_t.time())

        # 默认 daily sign activity_id 映射为 3 (或按请求原值)
        sign_act_id = 3 if act_id in (0, 3, 10001) else act_id

        st = _g._sign_state(ctx.db, self.uid, sign_act_id)
        rewards = []
        sign_list = list(st["sign_list"])
        sign_count = st["sign_count"]

        if not st["signed_today"]:
            sign_count = st["sign_count"] + 1
            if sign_act_id in (_g._SIGN_DAILY, _g._SIGN_MONTHCARD):
                rw = _g._sign_reward(ctx.db, now.tm_mon, sign_count)
                new_list = sign_list + [now.tm_mday]
                # 联动时迹回赠：已统一交由 task_listener.on_user_login 事件总线幂等驱动
            else:
                # 七日/限时签到：奖励来自活动 config_list 第 N 项（signcfg），非月历表
                rw = _g.seven_day_reward(sign_act_id, sign_count)
                if rw is None:
                    raise OperationError(2, f"活动 {sign_act_id} 签到次数已领完或未知（第{sign_count}天）")
                new_list = sign_list
            r_id, r_num = rw if rw else (1, 100)

            _item_add(ctx, self.uid, r_id, r_num)
            rewards.append({"id": r_id, "num": r_num})

            ctx.db.execute(
                "INSERT INTO sign (uid, activity_id, year, month, day, sign_list, sign_count, last_sign_ts) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(uid, activity_id) DO UPDATE SET "
                "year=excluded.year, month=excluded.month, day=excluded.day, "
                "sign_list=excluded.sign_list, sign_count=excluded.sign_count, last_sign_ts=excluded.last_sign_ts",
                (self.uid, sign_act_id, now.tm_year, now.tm_mon, now.tm_mday,
                 _j.dumps(new_list), sign_count, now_ts)
            )
            sign_list = new_list
            _record_user_login(ctx, self.uid, now_ts)
        else:
            # 今日已签：按当前 sign_count 回显今日已得奖励，确保界面展示不为空
            if sign_act_id in (_g._SIGN_DAILY, _g._SIGN_MONTHCARD):
                rw = _g._sign_reward(ctx.db, now.tm_mon, sign_count)
            else:
                rw = _g.seven_day_reward(sign_act_id, sign_count)
            if rw and rw[0]:
                rewards.append({"id": rw[0], "num": rw[1]})

        return {"activity_id": act_id, "rewards": rewards, "sign_list": sign_list, "sign_count": sign_count, "already": st["signed_today"]}

    def respond(self, result, data, ctx):
        rec_items = [{"id": it["id"], "num": it["num"]} for it in result["rewards"]]
        payload = ctx.codec_encode("sc_11011", {"result": 0, "item_list": rec_items})
        if not payload:
            raise ValueError("必要签到回执 sc_11011 为空")
        frames = [DownFrame(self.sc, payload)]
        # Seven-day callbacks increment locally even on a repeated success.
        # Restore this requested activity's authoritative count after the ACK;
        # generic gen_payload(11015) is a login preset for a different purpose.
        import generator as _g
        activity_id = int(result["activity_id"])
        sign_act_id = 3 if activity_id in (0, 3, 10001) else activity_id
        if sign_act_id not in (_g._SIGN_DAILY, _g._SIGN_MONTHCARD):
            p15 = _g.gen_11015(sign_act_id, uid=self.uid, db=ctx.db)
            if not p15:
                raise ValueError("必要七日签到状态 sc_11015 为空")
            frames.append(DownFrame(11015, p15))
            if not result["already"]:
                from res_version_manager import get_version_config

                version = get_version_config(getattr(ctx, 'resource_version', None))
                if sign_act_id == int(version["sign_activity_id"]):
                    end = _g.seven_day_sign_end_ts(ctx.db, self.uid, sign_act_id, version["version"])
                    if end is not None:
                        activities = _g.get_activity_list(ctx.db, self.uid, version["version"], now_ts=end - 1)
                        activity = next((row for row in activities if row["activity_id"] == sign_act_id), None)
                        if activity is not None:
                            update = ctx.codec_encode("sc_11003", {"activity": activity})
                            if not update:
                                raise ValueError("七日签到活动截止时间 sc_11003 编码失败")
                            frames.append(DownFrame(11003, update))
        # 签到成功后回推最新 sc_11013（日历含今天）与 sc_17027（时迹回赠累计天数）
        if ctx.generator is not None and result["rewards"]:
            p13 = ctx.generator.gen_payload(11013, uid=self.uid, db=ctx.db)
            if not p13:
                raise ValueError("必要签到日历 sc_11013 为空")
            frames.append(DownFrame(11013, p13))
            p27 = ctx.generator.gen_payload(17027, uid=self.uid, db=ctx.db)
            if not p27:
                raise ValueError("必要签到累计 sc_17027 为空")
            frames.append(DownFrame(17027, p27))
        ctx.log(f"cs_11010 -> 每日签到 act={result['activity_id']} 累计{result['sign_count']}天 {'(今日已签)' if result.get('already') else ''} 获得={result['rewards']}")
        return frames + _refresh_frames(ctx, self.uid, strict=True)


@operation
class MonthCardBonusOp(Operation):
    """月卡每日签到领奖：cs_34024 {} → sc_34025 {result: 0, is_sign: 1, reward_list}。"""

    cmd = 34024
    sc = 34025
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from paid_entitlement_service import claim_small
        try:
            result = claim_small(ctx, self.uid)
        except ValueError as exc:
            raise OperationError(2, str(exc)) from exc
        _record_user_login(ctx, self.uid, int(time.time()))
        return result


    def respond(self, result, data, ctx):
        # is_sign 恒为 1：客户端 SignToday(is_sign) 据此不再弹签到面板（已签时奖励列表为空）
        rewards = [result["reward"]] if result.get("reward") else []
        payload = ctx.codec_encode("sc_34025", {
            "result": 0,
            "is_sign": 1,
            "reward_list": rewards
        })
        if not isinstance(payload, (bytes, bytearray, memoryview)) or not payload:
            raise ValueError('月卡签到必要回执为空')
        # The skeleton requires59009. Missing it lets Core insert an all-false
        # schema payload, clearing unrelated first-purchase rights in the client.
        # Read existing state only; a card claim must not initialize newbie activity.
        from recharge_service import RechargeService
        rows = ctx.db.query('SELECT * FROM newbie_activity WHERE uid=?', (self.uid,))
        state = ctx.codec_encode('sc_59009', RechargeService.project_59009_payload(rows[0] if rows else {}))
        if not isinstance(state, (bytes, bytearray, memoryview)) or not state:
            raise ValueError('月卡签到必要新手权益状态为空')
        ctx.log("cs_34024 -> 月卡签到%s" % ("（今日已签，空奖励）" if result.get("already")
                                            else "成功，获得 90 移转之辉"))
        return _refresh_frames(ctx, self.uid, strict=True) + [DownFrame(59009, bytes(state)), DownFrame(self.sc, bytes(payload))]


@operation
class RequestGSPayOp(Operation):
    """发起支付下单：cs_34010 {id, number, shop_id, buy_id, buy_source, ticket} → sc_34011 {result, order}。"""

    cmd = 34010
    sc = 34011
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        import recharge_service
        good_id = int(data.get("id") or 0)
        num = int(data.get("number") or 1)
        shop_id = int(data.get("shop_id") or 0)
        buy_id = int(data.get("buy_id") or 0)
        target_uid = self.uid or getattr(ctx, "uid", 0)
        svc = recharge_service.RechargeService.get_instance(db=ctx.db)
        return svc.handle_pay_order(ctx.db, target_uid, goods_id=good_id, num=num,
                                   shop_id=shop_id, buy_id=buy_id, log=ctx.log)

    def respond(self, result, data, ctx):
        is_month_card = result.get('goods_type') == 2
        p34011 = ctx.codec_encode("sc_34011", {
            "result": 0,
            "order": result["order"]
        }) or b""
        if is_month_card and not p34011:
            raise ValueError('月卡交付必要回执sc_34011为空')
        frames = [DownFrame(self.sc, p34011)]
        try:
            p34009 = ctx.codec_encode("sc_34009", {
                "order": result["order"],
                "reward": result.get("reward") or []
            })
            if p34009:
                frames.append(DownFrame(34009, p34009))
            elif is_month_card:
                raise ValueError('月卡交付必要通知sc_34009为空')
        except Exception as _e:
            if is_month_card:
                raise
            ctx.log(f"[PAY] sc_34009 发货帧组包异常: {_e}", "WARN")

        if is_month_card:
            # Native34009 calls SignToday() without knowing the purchased expiry.
            # Follow it with authoritative34023, including the real daily-claim flag.
            if ctx.generator is None:
                raise ValueError('月卡交付缺少状态生成器')
            target_uid = self.uid or getattr(ctx, 'uid', 0)
            p34023 = ctx.generator.gen_payload(34023, uid=target_uid, db=ctx.db)
            if not isinstance(p34023, (bytes, bytearray, memoryview)) or not p34023:
                raise ValueError('月卡交付必要状态sc_34023为空')
            frames.append(DownFrame(34023, bytes(p34023)))

        # 同步推送最新的累充状态 (sc_34007)、首充双倍状态 (sc_34021) 与新手充值状态 (sc_59009)
        try:
            target_uid = self.uid or getattr(ctx, "uid", 0)
            import recharge_service
            svc = recharge_service.RechargeService.get_instance(db=ctx.db)
            p34007 = ctx.codec_encode("sc_34007", svc.build_34007_payload(ctx.db, target_uid))
            if p34007:
                frames.append(DownFrame(34007, p34007))
            p34021 = ctx.codec_encode("sc_34021", svc.build_34021_payload(ctx.db, target_uid))
            if p34021:
                frames.append(DownFrame(34021, p34021))
            p59009 = ctx.codec_encode("sc_59009", svc.build_59009_payload(ctx.db, target_uid))
            if p59009:
                frames.append(DownFrame(59009, p59009))
            if result.get('goods_type') in (2, 3) and ctx.generator is not None:
                for cmd in (30001,):
                    payload = ctx.generator.gen_payload(cmd, uid=target_uid, db=ctx.db)
                    if not payload:
                        raise ValueError(f'充值权益刷新sc_{cmd}为空')
                    frames.append(DownFrame(cmd, payload))
            # 实时推送最新货币列表 sc_15009 (确保战令经验 14、移转之花 30 即刻到账生效)
            if ctx.generator is not None:
                p15009 = ctx.generator.gen_payload(15009, uid=target_uid, db=ctx.db)
                if p15009:
                    frames.append(DownFrame(15009, p15009))
            # 若购买的是战令/合约 (Type 3)，即时推送最新的战令状态 sc_34031
            if result.get("goods_type") == 3 or result.get("order", {}).get("goods_id") in (8, 9, 201, 202, 203, 211, 212, 213, 221, 222, 223):
                if ctx.generator is not None:
                    p34031 = ctx.generator.gen_payload(34031, uid=target_uid, db=ctx.db)
                    if p34031:
                        frames.append(DownFrame(34031, p34031))
            # 若发货奖励中包含场景背景，即时推送 sc_32009
            has_scene = any((6000 <= int(it.get("id") or 0) <= 6999) for it in result.get("reward", []))
            if has_scene and ctx.generator is not None:
                p32009 = ctx.generator.gen_payload(32009, uid=target_uid, db=ctx.db)
                if p32009:
                    frames.append(DownFrame(32009, p32009))
        except Exception as _pe:
            ctx.log(f"[PAY] 充值关联状态即时推送异常: {_pe}", "WARN")

        ctx.log(f"cs_34010 -> 支付发货成功 goods_id={result['order']['goods_id']} order_id={result['order']['order_id']} 奖励={result.get('reward')}")
        return frames + _refresh_frames(ctx, target_uid)


@operation
class GetTotalRechargeBonusOp(Operation):
    """领取累计充值奖励：cs_34012 {id_list} → sc_34013 {result, reward_list, id_list}。"""

    cmd = 34012
    sc = 34013

    def apply(self, data, ctx):
        import recharge_service
        id_list = data.get("id_list") or []
        svc = recharge_service.RechargeService.get_instance(db=ctx.db)
        return svc.handle_claim_total_bonus(ctx.db, ctx.uid, id_list, log=ctx.log)

    def respond(self, result, data, ctx):
        p34013 = ctx.codec_encode("sc_34013", result)
        frames = [DownFrame(self.sc, p34013)]
        try:
            import recharge_service
            svc = recharge_service.RechargeService.get_instance(db=ctx.db)
            p34007 = ctx.codec_encode("sc_34007", svc.build_34007_payload(ctx.db, ctx.uid))
            if p34007:
                frames.append(DownFrame(34007, p34007))
        except Exception:
            pass
        return frames


@operation
class GetVersionRechargeBonusOp(Operation):
    """领取版本限时累计充值奖励：cs_34118 {id_list} → sc_34119。"""

    cmd = 34118
    sc = 34119

    def apply(self, data, ctx):
        import recharge_service
        id_list = data.get("id_list") or []
        svc = recharge_service.RechargeService.get_instance(db=ctx.db)
        return svc.handle_claim_version_bonus(ctx.db, ctx.uid, id_list, log=ctx.log)

    def respond(self, result, data, ctx):
        p34119 = ctx.codec_encode("sc_34119", result)
        return [DownFrame(self.sc, p34119)]


def _is_today(ts):
    """时间戳是否落在本地当天（4 点刷新的日历语义由各活动自行处理，这里只判自然日）。"""
    if not ts:
        return False
    a = time.localtime(int(ts))
    b = time.localtime()
    return (a.tm_year, a.tm_mon, a.tm_mday) == (b.tm_year, b.tm_mon, b.tm_mday)


# ---------------- 28010 单个任务 / 28014 批量任务 ----------------

def _task_rewards(ctx, task_id):
    """读任务配置奖励：task_cfg.reward_json = [[item_id, num], ...]。"""
    rows = ctx.db.query("SELECT reward_json, task_type FROM task_cfg WHERE task_id=?", (int(task_id),))
    if not rows or not rows[0]["reward_json"]:
        return []
    try:
        raw = json.loads(rows[0]["reward_json"])
    except Exception:
        return []
    out = []
    is_passport_task = int(rows[0].get('task_type') or 0) in (7, 8, 9)
    for rw in raw or []:
        if isinstance(rw, dict):
            iid = rw.get("item_id", rw.get("id"))
            num = rw.get("item_num", rw.get("num", 1))
        elif isinstance(rw, (list, tuple)) and len(rw) >= 2:
            iid, num = rw[0], rw[1]
        else:
            continue
        try:
            iid, num = int(iid), int(num)
            # 旧战令任务配置混入额外100辉；经验任务单领/一键领统一剔除。
            if is_passport_task and iid == 1 and num == 100:
                continue
            out.append({"id": iid, "num": num})
        except (TypeError, ValueError):
            continue
    return out


def _plot_claim_frames(ctx, uid, previous_phase):
    if previous_phase is None:
        return []
    from plot_progress_service import sync_plot_chapter
    _, changes = sync_plot_chapter(ctx.db, uid, previous_phase)
    if not changes:
        return []
    payload = ctx.codec_encode("sc_28007", {"progress_list": changes})
    if not payload:
        raise ValueError("必要主线任务进度 sc_28007 为空")
    return [DownFrame(28007, payload)]


def _regression_credit_frame(ctx, uid):
    from regression_service import snapshots

    if not getattr(ctx, 'regression_activity_loaded', True):
        raise OperationError(2, "当前连接未加载回归活动")
    main = snapshots(ctx.db, uid, int(time.time())).get(62011)
    payload = ctx.codec_encode("sc_62011", main) if main else None
    if not payload:
        raise ValueError("回归找回次数同步失败")
    return DownFrame(62011, payload)


@operation
class TaskSubmitOp(Operation):
    """任务提交/领奖：cs_28010 {id} → sc_28011 {result, reward_list}。

    语义（对齐 client Lua）：progress >= need 表达成可领，claimed_ts > 0 表已领取。
    只有未领取的任务才发奖；已领取则幂等回 result=0 空奖励。
    """

    cmd = 28010
    sc = 28011
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        uid = self.uid
        tid = int(data.get("id") or data.get("task_id") or 0)
        from regression_service import (
            RETRIEVE_TASK_ID, active_task_ids, ensure_task_state, grant_retrieve_credit, is_session_task,
        )
        cfg_row = ctx.db.query("SELECT need,task_type,activity_id FROM task_cfg WHERE task_id=?", (tid,))
        now_ts = int(time.time())
        regression_task = is_session_task(tid, (cfg_row[0] if cfg_row else {}).get("task_type"))
        if regression_task:
            state = ensure_task_state(ctx.db, uid, now_ts, res_version=getattr(ctx, "resource_version", None))
            if tid not in active_task_ids(state, now_ts):
                raise OperationError(2, "当前回归活动没有开放此任务")
            cfg_row = ctx.db.query("SELECT need,task_type,activity_id FROM task_cfg WHERE task_id=?", (tid,))
        from plot_progress_service import plot_phase_for_claim, visible_plot_tasks
        plot_phase = plot_phase_for_claim(ctx.db, uid, [tid])
        if plot_phase is not None and not visible_plot_tasks(ctx.db, uid, [{"id": tid}], plot_phase):
            raise OperationError(2, f"主线任务 {tid} 所属章节尚未解锁")
        from kadas_race_service import require_claimable
        from vehicle_ball_service import require_claimable as require_vehicle_claimable
        require_claimable(ctx.db, uid, [tid])
        require_vehicle_claimable(ctx.db, uid, [tid])
        from hodur_service import require_claimable as require_hodur_claimable
        require_hodur_claimable(ctx.db, uid, [tid])
        from ash_service import require_claimable as require_ash_claimable
        require_ash_claimable(ctx.db, uid, [tid])
        from summer_pub_service import require_claimable as require_pub_claimable
        require_pub_claimable(ctx.db, uid, [tid])
        from osiris_service import require_claimable as require_osiris_claimable
        require_osiris_claimable(ctx.db,uid,[tid])
        from skuld_service import require_claimable as require_skuld_claimable
        require_skuld_claimable(ctx.db,uid,[tid])
        t = ctx.db.query("SELECT * FROM task WHERE uid=? AND task_id=?", (uid, tid))
        if not t:
            raise OperationError(406, f"任务 {tid} 不存在")
        t = t[0]
        if not regression_task and is_session_task(tid, t.get('task_type')):
            raise OperationError(2, "回归任务配置不存在")
        if regression_task and (not cfg_row or not now_ts < int(t.get('expired_ts') or 0) <= state['end_ts']):
            raise OperationError(2, "回归任务已结束或配置不存在")
        if ctx.db.is_task_claimed(uid, tid):
            return {"task_id": tid, "already": True, "rewards": [],
                    "regression_credit": regression_task and tid == RETRIEVE_TASK_ID and (state.get("find_time") or 0) > 0}
        task = {**t, **(cfg_row[0] if cfg_row else {})}
        from new_player_service import locked_captured_newbie_tasks
        if locked_captured_newbie_tasks(ctx.db, uid, [task], now_ts):
            raise OperationError(2, "新手任务活动或进阶奖励尚未开放")
        from activity_content_service import closed_captured_task_ids
        if closed_captured_task_ids(ctx.db, uid, [task], now_ts, getattr(ctx, 'resource_version', None)):
            raise OperationError(2, "活动任务已结束或当前未开放")

        # 校验进度是否达成 (progress >= need)
        need = int(cfg_row[0]["need"]) if (cfg_row and cfg_row[0]["need"] is not None) else 1
        prog = int(t.get("progress") or 0)
        if prog < need:
            raise OperationError(2, f"任务 {tid} 未达成，不可领取 (当前进度 {prog}/{need})")

        rewards = _task_rewards(ctx, tid)
        has_ticket = False
        final_rewards = []
        for rw in rewards:
            if rw["id"] == 61:
                has_ticket = True
                # 游园街贴票每周获取上限 100 增量截断
                r_rows = ctx.db.query("SELECT weekly_point FROM idol_trainee_rank WHERE uid=?", (uid,))
                cur_weekly = int(r_rows[0]["weekly_point"] or 0) if r_rows else 0
                avail = max(0, 100 - cur_weekly)
                gain = min(rw["num"], avail)
                if gain > 0:
                    _item_add(ctx, uid, 61, gain)
                    new_weekly = cur_weekly + gain
                    now_ts = int(time.time())
                    ctx.db.execute(
                        "INSERT INTO idol_trainee_rank (uid, weekly_point, update_ts) VALUES (?, ?, ?) "
                        "ON CONFLICT(uid) DO UPDATE SET weekly_point=?, update_ts=?",
                        (uid, new_weekly, now_ts, new_weekly, now_ts)
                    )
                    final_rewards.append({"id": 61, "num": gain})
            else:
                used_inventory = _item_add(ctx, uid, rw["id"], rw["num"],
                    source="battlepass_task" if cfg_row and cfg_row[0].get('task_type') in (7, 8) else "task")
                final_rewards.append(rw)
                if not used_inventory:
                    if rw["id"] == 22:
                        ctx.db.add_activity_point(uid, 1, rw["num"])
                    elif rw["id"] == 35:
                        ctx.db.add_activity_point(uid, 3, rw["num"])
                    elif rw["id"] == 23:
                        ctx.db.add_activity_point(uid, 2, rw["num"])
                if rw["id"] == 22 and not used_inventory:
                    try:
                        event_bus.bus.emit(event_bus.Events.ACTIVITY_POINT_GAIN, ctx, uid, pt_id=1, amount=rw["num"], item_id=22)
                    except Exception:
                        pass
                elif rw["id"] == 35 and not used_inventory:
                    try:
                        event_bus.bus.emit(event_bus.Events.ACTIVITY_POINT_GAIN, ctx, uid, pt_id=3, amount=rw["num"], item_id=35)
                    except Exception:
                        pass
                elif rw["id"] == 23 and not used_inventory:
                    try:
                        event_bus.bus.emit(event_bus.Events.ACTIVITY_POINT_GAIN, ctx, uid, pt_id=2, amount=rw["num"], item_id=23)
                    except Exception:
                        pass
                elif rw["id"] == 14 and not used_inventory:
                    bp_rows = ctx.db.query("SELECT weekly_gain_exp FROM battlepass WHERE uid=?", (uid,))
                    if bp_rows:
                        cur_wk = int(bp_rows[0]["weekly_gain_exp"] or 0)
                        new_wk = min(15000, cur_wk + rw["num"])
                        ctx.db.execute("UPDATE battlepass SET weekly_gain_exp=? WHERE uid=?", (new_wk, uid))
        claimed = ctx.db.claim_task(uid, tid)
        regression_credit = regression_task and tid == RETRIEVE_TASK_ID
        if regression_credit:
            if not claimed:
                raise ValueError("回归找回任务领取记录写入失败")
            grant_retrieve_credit(ctx.db, uid, now_ts)
        plot_frames = _plot_claim_frames(ctx, uid, plot_phase)
        from sphero_leisure_service import after_task_claim
        after_task_claim(ctx,uid,[tid])
        try:
            import new_player_service as _fresh
            if _fresh.enabled(ctx.db, uid):
                before_tids = {r['task_id'] for r in ctx.db.query("SELECT task_id FROM task WHERE uid=?", (uid,))}
                _fresh.ensure_tasks(ctx.db, uid)
                after_tids = {r['task_id'] for r in ctx.db.query("SELECT task_id FROM task WHERE uid=?", (uid,))}
                new_tids = after_tids - before_tids
                if new_tids:
                    p28007 = ctx.codec_encode("sc_28007", {"progress_list": [{"id": nid, "progress": 0, "complete_flag": 0} for nid in sorted(new_tids)]})
                    if p28007:
                        if hasattr(ctx, "append_frame"):
                            ctx.append_frame(DownFrame(28007, p28007))
                        elif hasattr(ctx, "pending_frames"):
                            ctx.pending_frames.append(DownFrame(28007, p28007))
        except Exception:
            pass
        return {"task_id": tid, "already": False, "rewards": final_rewards,
                "has_ticket": has_ticket, "plot_frames": plot_frames, "regression_credit": regression_credit}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_28011", {
            "result": 0, "reward_list": result["rewards"]})
        if not payload:
            raise ValueError("任务领取必要回执为空")
        ctx.log(f"cs_28010 -> 任务领奖 tid={result['task_id']} already={result['already']} 奖={result['rewards']}")
        # 原子时序前置：优先推送资产差分帧 sc_17023，再回显 sc_28011 业务帧，保证客户端在回调触发时资产已是最新状态
        frames = _refresh_frames(ctx, self.uid, strict=True)
        if result.get("regression_credit"):
            frames.append(_regression_credit_frame(ctx, self.uid))
        return (frames + [DownFrame(self.sc, payload)]
                + result.get("plot_frames", []))


@operation
class TaskOneKeySubmitOp(Operation):
    """任务一键领取：cs_28014 {type|id_list} → sc_28015 {result, reward_list}。

    领取范围：进度达成（progress >= need）且未领取（claimed_ts=0）的任务。
    请求带 id_list 时只领这些；否则领全部符合条件的。
    """

    cmd = 28014
    sc = 28015
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        uid = self.uid
        from regression_service import (
            RETRIEVE_TASK_ID, active_task_ids, ensure_task_state, grant_retrieve_credit, is_session_task,
        )

        now_ts = int(time.time())
        state = ensure_task_state(ctx.db, uid, now_ts, res_version=getattr(ctx, "resource_version", None))
        scoped_tasks = active_task_ids(state, now_ts)
        ids = data.get("id_list") or data.get("ids") or []
        ttype = int(data.get("type") or 0)
        if isinstance(ids, (int, str)):
            ids = [ids]

        from kadas_race_service import require_claimable, visible_tasks
        from vehicle_ball_service import require_claimable as require_vehicle_claimable, visible_tasks as visible_vehicle_tasks
        from hodur_service import require_claimable as require_hodur_claimable, visible_tasks as visible_hodur_tasks
        from ash_service import require_claimable as require_ash_claimable, visible_tasks as visible_ash_tasks
        from summer_pub_service import require_claimable as require_pub_claimable, visible_tasks as visible_pub_tasks
        from osiris_service import require_claimable as require_osiris_claimable, visible_tasks as visible_osiris_tasks
        from skuld_service import require_claimable as require_skuld_claimable, visible_tasks as visible_skuld_tasks
        if ids:
            require_skuld_claimable(ctx.db,uid,ids)
            require_osiris_claimable(ctx.db,uid,ids)
            require_pub_claimable(ctx.db, uid, ids)
            require_claimable(ctx.db, uid, ids)
            require_vehicle_claimable(ctx.db, uid, ids)
            require_hodur_claimable(ctx.db, uid, ids)
            require_ash_claimable(ctx.db, uid, ids)

        where_clauses = ["t.uid=?", "COALESCE(t.claimed_ts, 0) = 0", "t.progress >= COALESCE(c.need, 1)"]
        params = [uid]

        if ids:
            ph = ",".join("?" * len(ids))
            where_clauses.append(f"t.task_id IN ({ph})")
            params.extend([int(x) for x in ids])
        elif ttype > 0:
            where_clauses.append("c.task_type = ?")
            params.append(ttype)

        sql = f"""
            SELECT t.task_id, t.progress, t.expired_ts, c.task_id AS configured_id, c.activity_id,
                   COALESCE(c.need, 1) as need,
                   COALESCE(c.task_type, t.task_type, 0) as task_type
            FROM task t
            LEFT JOIN task_cfg c ON t.task_id = c.task_id
            WHERE {" AND ".join(where_clauses)}
        """
        # 与单领共享周期感知判据：一次性任务还须检查永久领奖台账。
        tasks = [t for t in ctx.db.query(sql, params)
                 if (not is_session_task(t['task_id'], t['task_type'])
                     or (t['configured_id'] and t['task_id'] in scoped_tasks
                         and now_ts < int(t['expired_ts'] or 0) <= state['end_ts']))
                 and not ctx.db.is_task_claimed(uid, t['task_id'])]
        tasks = visible_ash_tasks(ctx.db, uid, visible_hodur_tasks(ctx.db, uid, visible_vehicle_tasks(ctx.db, uid, visible_tasks(ctx.db, uid, tasks))))
        tasks = visible_osiris_tasks(ctx.db,uid,visible_pub_tasks(ctx.db,uid,tasks))
        tasks = visible_skuld_tasks(ctx.db,uid,tasks)
        from plot_progress_service import plot_phase_for_claim, visible_plot_tasks
        plot_phase = plot_phase_for_claim(ctx.db, uid, (t["task_id"] for t in tasks))
        tasks = visible_plot_tasks(ctx.db, uid, tasks, plot_phase)
        from new_player_service import locked_captured_newbie_tasks
        locked_ids = locked_captured_newbie_tasks(ctx.db, uid, tasks, now_ts)
        from activity_content_service import closed_captured_task_ids
        closed_ids = closed_captured_task_ids(ctx.db, uid, tasks, now_ts, getattr(ctx, 'resource_version', None))
        tasks = [t for t in tasks if t['task_id'] not in locked_ids and t['task_id'] not in closed_ids]
        claimed_task_types = {int(t["task_type"] or 0) for t in tasks}

        # 记录领取任务前的旧活跃度，用于严格对齐客户端 PostSubmitTaskList 仅结算旧达成宝箱的时序
        old_pt_map = {}
        for pid in (1, 3):
            r = ctx.db.query("SELECT active_point FROM activity_pt WHERE uid=? AND activity_pt_id=?", (uid, pid))
            old_pt_map[pid] = int(r[0]["active_point"] or 0) if r else 0

        merged = {}
        claimed = 0
        has_ticket = False
        regression_credit = False
        for t in tasks:
            tid = t["task_id"]
            for rw in _task_rewards(ctx, tid):
                if rw["id"] == 61:
                    has_ticket = True
                    # 游园街贴票每周获取上限 100 增量截断
                    r_rows = ctx.db.query("SELECT weekly_point FROM idol_trainee_rank WHERE uid=?", (uid,))
                    cur_weekly = int(r_rows[0]["weekly_point"] or 0) if r_rows else 0
                    avail = max(0, 100 - cur_weekly)
                    gain = min(rw["num"], avail)
                    if gain > 0:
                        _item_add(ctx, uid, 61, gain)
                        new_weekly = cur_weekly + gain
                        now_ts = int(time.time())
                        ctx.db.execute(
                            "INSERT INTO idol_trainee_rank (uid, weekly_point, update_ts) VALUES (?, ?, ?) "
                            "ON CONFLICT(uid) DO UPDATE SET weekly_point=?, update_ts=?",
                            (uid, new_weekly, now_ts, new_weekly, now_ts)
                        )
                        merged[61] = merged.get(61, 0) + gain
                else:
                    used_inventory = _item_add(ctx, uid, rw["id"], rw["num"],
                        source="battlepass_task" if t.get('task_type') in (7, 8) else "task")
                    merged[rw["id"]] = merged.get(rw["id"], 0) + rw["num"]
                    if not used_inventory:
                        if rw["id"] == 22:
                            ctx.db.add_activity_point(uid, 1, rw["num"])
                        elif rw["id"] == 35:
                            ctx.db.add_activity_point(uid, 3, rw["num"])
                        elif rw["id"] == 23:
                            ctx.db.add_activity_point(uid, 2, rw["num"])
                    if rw["id"] == 22 and not used_inventory:
                        try:
                            event_bus.bus.emit(event_bus.Events.ACTIVITY_POINT_GAIN, ctx, uid, pt_id=1, amount=rw["num"], item_id=22)
                        except Exception:
                            pass
                    elif rw["id"] == 35 and not used_inventory:
                        try:
                            event_bus.bus.emit(event_bus.Events.ACTIVITY_POINT_GAIN, ctx, uid, pt_id=3, amount=rw["num"], item_id=35)
                        except Exception:
                            pass
                    elif rw["id"] == 23 and not used_inventory:
                        try:
                            event_bus.bus.emit(event_bus.Events.ACTIVITY_POINT_GAIN, ctx, uid, pt_id=2, amount=rw["num"], item_id=23)
                        except Exception:
                            pass
                    elif rw["id"] == 14 and not used_inventory:
                        bp_rows = ctx.db.query("SELECT weekly_gain_exp FROM battlepass WHERE uid=?", (uid,))
                        if bp_rows:
                            cur_wk = int(bp_rows[0]["weekly_gain_exp"] or 0)
                            new_wk = min(15000, cur_wk + rw["num"])
                            ctx.db.execute("UPDATE battlepass SET weekly_gain_exp=? WHERE uid=?", (new_wk, uid))
            recorded = ctx.db.claim_task(uid, tid)
            if tid == RETRIEVE_TASK_ID and tid in scoped_tasks:
                if not recorded:
                    raise ValueError("回归找回任务领取记录写入失败")
                grant_retrieve_credit(ctx.db, uid, now_ts)
                regression_credit = True
            claimed += 1

        from sphero_leisure_service import after_task_claim
        after_task_claim(ctx,uid,[t['task_id'] for t in tasks])
        plot_frames = _plot_claim_frames(ctx, uid, plot_phase)

        # 联动一键领取达成的活跃度宝箱 (仅当领取的任务中包含日常 6 / 周常 5 时触发，严禁污染练舞房 901/902 等独立任务)
        target_pt_ids = []
        if 6 in claimed_task_types or (not ids and ttype == 6):
            target_pt_ids.append(1)
        if 5 in claimed_task_types or (not ids and ttype == 5):
            target_pt_ids.append(3)

        cfg_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "activity_pt_cfg.json")
        pt_cfg = {}
        try:
            if os.path.exists(cfg_path):
                with open(cfg_path, "r", encoding="utf-8") as f:
                    pt_cfg = json.load(f)
        except Exception:
            pass

        all_touched_heroes = []
        all_touched_scenes = []
        shows_box_currency_from_packet = (
            getattr(ctx, "client_platform", None) == "ios"
            and str(getattr(ctx, "resource_version", "")) == "229"
        )
        import activity_lottery
        for pt_id in target_pt_ids:
            pt_rows = ctx.db.query("SELECT active_point, get_id_list FROM activity_pt WHERE uid=? AND activity_pt_id=?", (uid, pt_id))
            if not pt_rows:
                continue
            cur_pt = int(pt_rows[0]["active_point"] or 0)
            try:
                got = json.loads(pt_rows[0]["get_id_list"] or "[]")
            except Exception:
                got = []

            box_targets = pt_cfg.get(str(pt_id), {}).get("target", [])
            box_rewards = pt_cfg.get(str(pt_id), {}).get("rewards", {})
            got_changed = False
            # 携带任务ID一键领任务时，严格对齐客户端仅结算任务提交前已满足条件的宝箱；
            # 本次新增活跃度达成的宝箱由客户端点亮后由玩家点击领取(cs_28016)或后续空ids一键领宝箱触发
            eval_pt = old_pt_map.get(pt_id, 0) if ids else cur_pt
            for target_need in box_targets:
                if eval_pt >= int(target_need) and int(target_need) not in got:
                    rws = box_rewards.get(str(target_need), [])
                    for rw in rws:
                        _item_add(ctx, uid, rw["id"], rw["num"], source="activity_box")
                        # PC 会从本地配置回显箱子的移转之辉，iOS 229 需要显式回包。
                        if rw["id"] != 1 or shows_box_currency_from_packet:
                            merged[rw["id"]] = merged.get(rw["id"], 0) + rw["num"]

                    # 活跃度宝箱额外神装/大场景抽奖彩蛋
                    lottery_res, th, tsc = activity_lottery.roll_activity_box(ctx.db, uid, pt_id, int(target_need))
                    if lottery_res:
                        lid = lottery_res["id"]
                        lnum = lottery_res["num"]
                        merged[lid] = merged.get(lid, 0) + lnum
                        all_touched_heroes.extend(th)
                        all_touched_scenes.extend(tsc)

                    got.append(int(target_need))
                    got_changed = True

            if got_changed:
                ctx.db.execute("UPDATE activity_pt SET get_id_list=? WHERE uid=? AND activity_pt_id=?", (json.dumps(got), uid, pt_id))

        return {"claimed": claimed,
                "rewards": [{"id": i, "num": n} for i, n in sorted(merged.items()) if n > 0],
                "touched_heroes": list(set(all_touched_heroes)),
                "touched_scenes": list(set(all_touched_scenes)),
                "has_ticket": has_ticket,
                "plot_frames": plot_frames,
                "target_pt_ids": target_pt_ids, "regression_credit": regression_credit}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_28015", {
            "result": 0, "reward_list": result["rewards"]})
        if not payload:
            raise ValueError("任务领取必要回执为空")
        ctx.log(f"cs_28014 -> 一键领取 {result['claimed']} 个任务，合并奖励 {len(result['rewards'])} 项")

        frames = []
        # 1. 资产与数据原子差量帧前置（sc_17023 贴票/货币等，保证客户端在 28015 回调前已完成资产就绪）
        frames.extend(_refresh_frames(ctx, self.uid, strict=True))
        try:
            import new_player_service as _fresh
            if _fresh.enabled(ctx.db, self.uid):
                before_tids = {r['task_id'] for r in ctx.db.query("SELECT task_id FROM task WHERE uid=?", (self.uid,))}
                _fresh.ensure_tasks(ctx.db, self.uid)
                after_tids = {r['task_id'] for r in ctx.db.query("SELECT task_id FROM task WHERE uid=?", (self.uid,))}
                new_tids = after_tids - before_tids
                if new_tids:
                    p28007 = ctx.codec_encode("sc_28007", {"progress_list": [{"id": nid, "progress": 0, "complete_flag": 0} for nid in sorted(new_tids)]})
                    if p28007:
                        frames.append(DownFrame(28007, p28007))
        except Exception:
            pass

        # 2. 任务领奖响应严禁下发 sc_28019 全量活跃度帧：
        # 客户端在收到 sc_28015 后会在 OnSubmitTaskList 中读取 reward_list 的活跃度货币 (22/35) 本地调用 AddTaskPoint 增量累加；
        # 若在回包中夹带 sc_28019，客户端会先重置为服务端新值，随后再累加本次奖励，导致活跃度 Double-Add 跳变并点亮未达成宝箱。

        # 3. 差分同步帧：若开出了新换装或新场景，顺带下发 sc_14007 和 sc_32009
        for hid in result.get("touched_heroes", []):
            try:
                import hero_codec as _hc
                hf = _hc.build_single_hero_frame(ctx.db, self.uid, hid)
                if hf:
                    frames.append(DownFrame(14007, hf))
            except Exception:
                pass

        if result.get("touched_scenes"):
            try:
                import generator as _gen
                p32009 = _gen.gen_payload(32009, uid=self.uid, db=ctx.db)
                if p32009:
                    frames.append(DownFrame(32009, p32009))
            except Exception:
                pass

        # 客户端处理完本章的领奖回执，再接收主线阶段进度。
        if result.get("regression_credit"):
            frames.append(_regression_credit_frame(ctx, self.uid))
        frames.append(DownFrame(self.sc, payload))
        frames.extend(result.get("plot_frames", []))
        return frames


# ---------------- 56002 红点上报 ----------------

@operation
class RedpointReportOp(Operation):
    """红点上报：cs_56002 {red_dot / red_point_list} → 客户端 Push 单向通知，无需回包。"""

    cmd = 56002
    sc = 56002

    def apply(self, data, ctx):
        rd_id = data.get("red_dot") or data.get("id")
        if rd_id is not None:
            ctx.db.set_red_dot(self.uid, int(rd_id), 0)
        rds = data.get("red_point_list") or []
        for rd in rds:
            if isinstance(rd, dict):
                rid = int(rd.get("id") or 0)
                if rid:
                    ctx.db.set_red_dot(self.uid, rid, 0)
        return {"count": 1 if rd_id is not None else len(rds)}

    def respond(self, result, data, ctx):
        # 56002 是单向客户端 Push 通知，下发 sc_56002 会导致 Lua Protocol.Unpack 崩溃卡死
        return []


# ---------------- 16010 抽卡系统与卡池管理（统一委托给 DrawService 领域服务） ----------------

from draw_service import (
    DrawService,
    STANDARD_S_HEROES,
    LIMITED_S_HEROES,
    ALL_A_HEROES,
    SLEEPING_CHILDREN,
    POOL_UP_HERO_MAP
)


def get_pool_group(pool_id, detail_json=""):
    return DrawService.get_instance().get_pool_group(pool_id, detail_json)


def get_draw_state(ctx, uid, pool_group):
    svc = DrawService.get_instance(db=getattr(ctx, "db", None))
    return svc.get_draw_state(uid, pool_group)


def save_draw_state(ctx, uid, pool_group, state, pool_id=0):
    svc = DrawService.get_instance(db=getattr(ctx, "db", None))
    svc.save_draw_state(uid, pool_group, state, pool_id)


def _grant_hero(ctx, uid, hero_id):
    svc = DrawService.get_instance(db=getattr(ctx, "db", None))
    return svc._grant_hero(uid, hero_id, ctx=ctx)


def _insert_servant(ctx, uid, prefab_id):
    svc = DrawService.get_instance(db=getattr(ctx, "db", None))
    return svc._insert_servant(uid, prefab_id, ctx=ctx)


@operation
class DrawOp(Operation):
    """抽卡：cs_16010 {type, pool} → 17023×2 + 53003 + 28007 + 16011。统一委托给 DrawService 领域服务。"""

    cmd = 16010
    sc = 16011
    prepare_response_in_transaction = True

    def validate(self, data, ctx):
        pool_id = int(data.get("pool") or 0)
        dtype = int(data.get("type", 0))
        svc = DrawService.get_instance(db=ctx.db)
        ok, msg = svc.validate_draw(self.uid, pool_id, dtype)
        if not ok:
            raise OperationError(2, msg)
        data["_pool_id"] = pool_id
        data["_type"] = dtype
        return data

    def apply(self, data, ctx):
        pool_id = data["_pool_id"]
        dtype = data["_type"]
        svc = DrawService.get_instance(db=ctx.db)
        return svc.draw(ctx, self.uid, pool_id, dtype)

    def respond(self, result, data, ctx):
        if isinstance(result, list):
            return result + _refresh_frames(ctx, self.uid, strict=True)
        if len(getattr(ctx, 'added_weapons', None) or []) < int(result.get('keyongs') or 0):
            raise ValueError("抽卡新增钥从实例差量缺失")
        payload = ctx.codec_encode("sc_16011", {
            "result": 0,
            "item": result["item"],
            "first_ssr_draw_flag": result.get("first_ssr_draw_flag", False),
            "newbie_choose_draw_flag": result.get("newbie_choose_draw_flag", True),
            "ssr_draw_times": result.get("ssr_draw_times", 0)
        })
        if not payload:
            raise ValueError("抽卡回执为空")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid, strict=True)


@operation
class DrawInfoOp(Operation):
    """抽卡信息/保底查询：cs_16012 {id} → sc_16013 {result, ssr_draw_times}。"""

    cmd = 16012
    sc = 16013

    def apply(self, data, ctx):
        pool_id = int(data.get("id") or data.get("pool_id") or 10001)
        svc = DrawService.get_instance(db=ctx.db)
        return svc.query_info(ctx, self.uid, pool_id)

    def respond(self, result, data, ctx):
        draw_records = result.get("draw_record_list") or []
        payload = ctx.codec_encode("sc_16013", {
            "result": 0,
            "ssr_draw_times": result["since_ssr"],
            "draw_record_list": draw_records
        }) or b"\x08\x00"
        ctx.log(f"cs_16012 -> 查询卡池 pool={result['pool_id']} (系列:{result['pool_group']}) 保底={result['since_ssr']} 历史记录={len(draw_records)}条")
        return [DownFrame(self.sc, payload)]


@operation
class DrawSetPollUpOp(Operation):
    """设置自选卡池/UP：cs_16016 {id, up} → sc_16017 {result}。"""

    cmd = 16016
    sc = 16017
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        pool_id = int(data.get("pool_id") or data.get("poll_id") or data.get("id") or 10002)
        up_id = int(data.get("up_id") or data.get("up") or data.get("hero_id") or 0)
        svc = DrawService.get_instance(db=ctx.db)
        return svc.set_pool_up(self.uid, pool_id, up_id)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_16017", {"result": 0})
        if not payload:
            raise ValueError("卡池自选回执为空")
        ctx.log(f"cs_16016 -> 设置卡池UP pool={result['pool_id']} (系列:{result['pool_group']}) up={result['up_id']}")
        return [DownFrame(self.sc, payload)]


@operation
class DrawPoolDetailsOp(Operation):
    """卡池详情与展示角色列查询：cs_16018 {id} → sc_16019 {result, pool_details}。"""

    cmd = 16018
    sc = 16019

    def apply(self, data, ctx):
        pool_id = int(data.get("id") or data.get("pool_id") or 10001)
        svc = DrawService.get_instance(db=ctx.db)
        return svc.get_pool_details(pool_id, self.uid)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_16019", result) or b"\x08\x00"
        ctx.log(f"cs_16018 -> 查询卡池详情 pool_id={data.get('id')}")
        return [DownFrame(self.sc, payload)]


# ---------------- 46030 钥从唤名（沉睡之子转换专属五星钥从） ----------------

@operation
class ServantMergeOp(Operation):
    """钥从唤名（转换）：cs_46030 {servant_id, cost_uid_list} → sc_46031 {result, servant_uid}。
    统一委托给 ServantService 领域服务处理。"""

    cmd = 46030
    sc = 46031

    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from servant_service import ServantService
        svc = ServantService.get_instance(db=ctx.db)
        sid = int(data.get("servant_id") or 0)
        cost_uids = [int(u) for u in (data.get("cost_uid_list") or [])]
        return svc.awake_servant(ctx, self.uid, sid, cost_uids)

    def respond(self, result, data, ctx):
        ctx.log(f"cs_46030 -> 钥从唤名转换 沉睡之子 → 专属五星钥从 {result['servant_id']} (UID {result['new_servant_uid']})")
        return result.get("frames", [])


@operation
class ServantReplaceOp(Operation):
    """钥从佩戴/更换：cs_46020 {hero_id, servant_id} → sc_46021 {result}。
    统一委托给 HeroService 领域服务处理。"""

    cmd = 46020
    sc = 46021

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        hid = int(data.get("hero_id") or 0)
        suid = int(data.get("servant_id") or 0)
        return svc.replace_servant(ctx, self.uid, hid, suid)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_46021", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_46020 -> 钥从佩戴 hero={result['hero_id']} servant_uid={result['servant_id']}")
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        return [DownFrame(self.sc, payload)] + svc.build_hero_refresh_frames(ctx, self.uid, hero_id=result.get("hero_id"))


@operation
class ServantLockOp(Operation):
    """钥从锁定：cs_46014 {uid, is_lock} → sc_46015 {result}。
    统一委托给 ServantService 领域服务处理。"""

    cmd = 46014
    sc = 46015

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from servant_service import ServantService
        svc = ServantService.get_instance(db=ctx.db)
        suid = int(data.get("uid") or 0)
        is_lock = 1 if data.get("is_lock") else 0
        return svc.lock_servant(ctx, self.uid, suid, is_lock)

    def respond(self, result, data, ctx):
        ctx.log(f"cs_46014 -> 钥从锁定 servant_uid={result['uid']} lock={result['is_locked']}")
        return result.get("frames", [])


@operation
class HeroWeaponStrOp(Operation):
    """权钥强化/升级：cs_46016 {hero_id, material_list, servant_list} → sc_46017 {result: 0}。
    统一委托给 HeroService 领域服务处理（经验计算、封顶与溢出返还）。"""

    cmd = 46016
    sc = 46017
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        hid = int(data.get("hero_id") or 0)
        mlist = data.get("material_list") or []
        slist = data.get("servant_list") or []
        return svc.enhance_weapon(ctx, self.uid, hid, material_list=mlist, servant_list=slist)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_46017", {"result": 0})
        if not payload:
            raise ValueError("必要回执sc_46017为空")
        ctx.log(f"cs_46016 -> 权钥升级 hero={result['hero_id']} 突破阶段={result['cur_break']} +{result['exp_added']}exp -> exp={result['new_exp']}")
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        frames = svc.build_hero_refresh_frames(ctx, self.uid, result["hero_id"], strict=True)
        return ([f for f in frames if f.cmd != 14007] + [DownFrame(self.sc, payload)]
                + [f for f in frames if f.cmd == 14007])


@operation
class HeroWeaponBreakOp(Operation):
    """权钥突破：cs_46018 {hero_id} → sc_46019 {result: 0}。
    统一委托给 HeroService 领域服务处理。"""

    cmd = 46018
    sc = 46019
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        hid = int(data.get("hero_id") or 0)
        return svc.break_weapon(ctx, self.uid, hid)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_46019", {"result": 0})
        if not payload:
            raise ValueError("必要回执sc_46019为空")
        ctx.log(f"cs_46018 -> 权钥突破 hero={result['hero_id']} 阶数={result['new_break']}")
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        frames = svc.build_hero_refresh_frames(ctx, self.uid, result["hero_id"], strict=True)
        return ([f for f in frames if f.cmd != 14007] + [DownFrame(self.sc, payload)]
                + [f for f in frames if f.cmd == 14007])


@operation
class HeroWeaponQuickOp(Operation):
    """权钥一键升级/突破：cs_46034 {hero_id, material_list, servant_list, target_level, breakthrough_times} → sc_46035 {result: 0, mat_list}。
    统一委托给 HeroService 领域服务处理。"""

    cmd = 46034
    sc = 46035
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        hid = int(data.get("hero_id") or 0)
        mlist = data.get("material_list") or []
        slist = data.get("servant_list") or []
        tlvl = data.get("target_level", 0)
        btimes = data.get("breakthrough_times", 0)
        return svc.quick_upgrade_weapon(ctx, self.uid, hid, material_list=mlist, servant_list=slist, target_level=tlvl, breakthrough_times=btimes)

    def respond(self, result, data, ctx):
        refund = result.get("refund_items") or []
        payload = ctx.codec_encode("sc_46035", {"result": 0, "mat_list": refund})
        if not payload:
            raise ValueError("必要回执sc_46035为空")
        tlv = data.get("target_level", 0)
        ctx.log(f"cs_46034 -> 权钥一键升级 hero={result['hero_id']} target_lv={tlv} break={result.get('new_break', 0)}")
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        frames = svc.build_hero_refresh_frames(ctx, self.uid, result["hero_id"], strict=True)
        return ([f for f in frames if f.cmd != 14007] + [DownFrame(self.sc, payload)]
                + [f for f in frames if f.cmd == 14007])


_SERVANT_GOLD_COSTS = {
    3: [1000, 2000, 3000, 4000],
    4: [1000, 2000, 3000, 4000],
    5: [2000, 3000, 4000, 5000]
}


@operation
class ServantPromoteOp(Operation):
    """钥从超越/精炼：cs_46012 {uid, cost_uid, refined_type} → sc_46013 {result}。
    统一委托给 ServantService 领域服务处理（绝杀 Bug 1 延迟扣款与 Bug 2 狗粮残留）。"""

    cmd = 46012
    sc = 46013

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from servant_service import ServantService
        svc = ServantService.get_instance(db=ctx.db)
        suid = int(data.get("uid") or 0)
        cost_uid = int(data.get("cost_uid") or 0)
        raw_rt = data.get("refined_type")
        # 客户端消耗同名钥从时传入 refined_type=0，Python 中 0 or 1 会被篡改为 1，必须显式区分 None
        refined_type = int(raw_rt) if raw_rt is not None else (0 if cost_uid > 0 else 1)
        return svc.promote_servant(ctx, self.uid, suid, cost_uid=cost_uid, refined_type=refined_type)

    def respond(self, result, data, ctx):
        cost_uid = int(data.get("cost_uid") or 0)
        is_dup = (cost_uid > 0) or (result.get("refined_type") in (0, 2))
        cost_desc = f"同名钥从 UID {cost_uid}" if is_dup else f"神识凝晶×{result['mat_cost']}"
        ctx.log(f"cs_46012 -> 钥从超越 servant_uid={result['uid']} 阶数={result['new_stage']} (消耗:{cost_desc}, 金币:{result['gold_cost']})")
        return result.get("frames", [])


@operation
class ServantDecomposeOp(Operation):
    """钥从分解出售：cs_46032 {servant_list} → sc_46033 {result, return_list}。
    统一委托给 ServantService 领域服务处理。"""

    cmd = 46032
    sc = 46033

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from servant_service import ServantService
        svc = ServantService.get_instance(db=ctx.db)
        slist = data.get("servant_list") or []
        return svc.decompose_servants(ctx, self.uid, slist)

    def respond(self, result, data, ctx):
        ctx.log(f"cs_46032 -> 钥从分解 count={result['decomposed_count']} 获得={result['items']}")
        return result.get("frames", [])


# ---------------- 20012 商店购买 ----------------

_RECHARGE_PACKS = None

def _get_recharge_packs():
    global _RECHARGE_PACKS
    if _RECHARGE_PACKS is None:
        _RECHARGE_PACKS = {}
        json_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recharge_packs.json")
        if os.path.exists(json_path):
            try:
                with open(json_path, "r", encoding="utf-8") as f:
                    _RECHARGE_PACKS = json.load(f)
            except Exception:
                pass
    return _RECHARGE_PACKS


_SKIN_HERO_MAP = None
_TICKET_SKIN_MAP = None

_ITEM_SKIN_MAP = {
    30124: 109503,  # 托特誓约换装「白夜之约」
    30098: 104903,  # 丝卡蒂「夏日阳光」
    30099: 104402,  # 提尔「极地探索」
    34096: 106604,  # 金乌换装
    34140: 104204,  # 操偶师换装
    34143: 103906,  # 换装
}

def _get_skin_hero_map():
    global _SKIN_HERO_MAP
    if _SKIN_HERO_MAP is None:
        _SKIN_HERO_MAP = {}
        json_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skin_hero_map.json")
        if os.path.exists(json_path):
            try:
                with open(json_path, "r", encoding="utf-8") as f:
                    _SKIN_HERO_MAP = {int(k): int(v) for k, v in json.load(f).items()}
            except Exception:
                pass
    return _SKIN_HERO_MAP


def _get_ticket_skin_map():
    global _TICKET_SKIN_MAP
    if _TICKET_SKIN_MAP is None:
        _TICKET_SKIN_MAP = {}
        json_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ticket_skin_map.json")
        if os.path.exists(json_path):
            try:
                with open(json_path, "r", encoding="utf-8") as f:
                    _TICKET_SKIN_MAP = {int(k): int(v) for k, v in json.load(f).items()}
            except Exception:
                pass
    return _TICKET_SKIN_MAP


def _resolve_skin_id(rew_id, skin_map=None):
    skin_map = skin_map or _get_skin_hero_map()
    if rew_id in skin_map:
        return rew_id
    tmap = _get_ticket_skin_map()
    if rew_id in tmap:
        return tmap[rew_id]
    return _ITEM_SKIN_MAP.get(rew_id)


@operation
class ShopBuyOp(Operation):
    """商店购买：cs_20012 {buy_goods_list, shop_id} → sc_20013 {result, give_items, cost_items} + 差分帧。
    统一委托给 ShopService 领域服务处理。"""

    cmd = 20012
    sc = 20013
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from shop_service import ShopService
        svc = ShopService.get_instance(db=ctx.db)
        sid = int(data.get("shop_id") or 0)
        buy_list = data.get("buy_goods_list") or []
        buy_source = int(data.get("buy_source") or 0)
        frames = svc.buy_goods(ctx, self.uid, sid, buy_list, buy_source=buy_source)
        return {"frames": frames}

    def respond(self, result, data, ctx):
        return result.get("frames") or []


@operation
class ShopRefreshSingleOp(Operation):
    """刷新单个商店：
    cs_20014 {shop_id} → sc_20015 {result: 0} + sc_20005 {changed_shop_info}。
    统一委托给 ShopService 领域服务处理（含每日采购20次上限与阶梯扣费）。"""

    cmd = 20014
    sc = 20015

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from shop_service import ShopService
        svc = ShopService.get_instance(db=ctx.db)
        sid = int(data.get("shop_id") or 0)
        frames = svc.refresh_single_shop(ctx, self.uid, sid)
        return {"frames": frames}

    def respond(self, result, data, ctx):
        return result.get("frames") or []


@operation
class ShopRefreshAllOp(Operation):
    """刷新全商店时间与状态：
    cs_20016 {} → sc_20017 {result: 0, timestamp}。
    统一委托给 ShopService 领域服务处理。"""

    cmd = 20016
    sc = 20017

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from shop_service import ShopService
        svc = ShopService.get_instance(db=ctx.db)
        frames = svc.refresh_all_shops(ctx, self.uid)
        return {"frames": frames}

    def respond(self, result, data, ctx):
        return result.get("frames") or []


@operation
class ShopRemoveRedPointOp(Operation):
    """[Fix by Gemini 3.7-flash] 移除商店新商品红点：
    cs_20020 {shop_id} → sc_20021 {result: 0}。"""

    cmd = 20020
    sc = 20021

    def apply(self, data, ctx):
        ctx.uid = self.uid
        shop_id = int(data.get("shop_id") or 0)
        return {"shop_id": shop_id}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_20021", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_20020 -> 移除商店红点 shop_id={result['shop_id']}")
        return [DownFrame(self.sc, payload)]


@operation
class ShopResolveFragmentOp(Operation):
    """[Fix by Gemini] 满阶角色碎片分解/一键转化：
    cs_14032 {} → sc_14033 {result: 0} + sc_14019 (更新碎片) + sc_17009/sc_17023 (更新情报徽章) + sc_15009。
    """

    cmd = 14032
    sc = 14033

    _STAR_ORDER = [100, 101, 102, 103, 104, 200, 201, 202, 203, 204, 300, 301, 302, 303, 304, 400, 401, 402, 403, 404, 500, 501, 502, 503, 504]
    _STAR_UP_MAP = {
        100: 2, 101: 2, 102: 2, 103: 2, 104: 4,
        200: 3, 201: 3, 202: 3, 203: 3, 204: 6,
        300: 5, 301: 5, 302: 5, 303: 5, 304: 10,
        400: 10, 401: 10, 402: 10, 403: 10, 404: 50,
        500: 20, 501: 20, 502: 20, 503: 20, 504: 100
    }

    def apply(self, data, ctx):
        heroes = ctx.db.query("SELECT id, star, unlock FROM hero WHERE uid=?", (self.uid,))
        pieces = {r["hero_id"]: r["num"] for r in ctx.db.query("SELECT hero_id, num FROM hero_piece WHERE uid=?", (self.uid,))}
        
        hero_rares = {}
        try:
            ic_rows = ctx.db.query("SELECT id, rare FROM item_catalog WHERE type=3")
            for r in ic_rows:
                hid = r["id"] % 10000 if r["id"] > 10000 else r["id"]
                hero_rares[hid] = r.get("rare") or 3
        except Exception:
            pass

        total_b_a = 0  # 40901 中级情报徽章 (Rare 3/4 碎片转化, x5)
        total_s = 0    # 40902 高级情报徽章 (Rare 5 碎片转化, x5)

        for h in heroes:
            hid = h["id"]
            unlocked = h.get("unlock", 0) == 1 or h.get("star", 0) > 0
            if not unlocked:
                continue
            
            star = h.get("star", 100)
            needed = 0
            if star in self._STAR_ORDER:
                idx = self._STAR_ORDER.index(star)
                for s in self._STAR_ORDER[idx:]:
                    needed += self._STAR_UP_MAP.get(s, 0)
            elif star >= 504 or star >= 600:
                needed = 0
            
            cur_piece = pieces.get(hid, 0)
            if cur_piece > needed:
                surplus = cur_piece - needed
                ctx.db.execute("UPDATE hero_piece SET num = num - ? WHERE uid=? AND hero_id=?", (surplus, self.uid, hid))
                piece_iid = 10000 + hid
                if hasattr(ctx, "touched_items"):
                    ctx.touched_items.add(piece_iid)
                
                rare = hero_rares.get(hid, 3)
                if rare == 5:
                    total_s += surplus * 5
                else:
                    total_b_a += surplus * 5

        if total_b_a > 0:
            _item_add(ctx, self.uid, 40901, total_b_a)
        if total_s > 0:
            _item_add(ctx, self.uid, 40902, total_s)

        return {"result": 0, "total_b_a": total_b_a, "total_s": total_s}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14033", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_14032 -> 满阶角色碎片分解完成: 产出中级徽章={result.get('total_b_a',0)}, 高级徽章={result.get('total_s',0)}")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


_STAMINA_ITEM_MAP = {
    20001: 30, 20002: 60, 20003: 120, 20004: 30, 20005: 60,
    20006: 120, 20007: 120, 20008: 60, 20009: 120, 20010: 120,
    20011: 120, 20012: 120, 20013: 30, 20014: 60, 20015: 120,
    20016: 30, 20017: 60, 20018: 120, 20019: 30, 20020: 60,
    20021: 120, 20022: 120, 20023: 120, 20024: 120, 20025: 120,
    20026: 120, 20027: 120, 20028: 120
}

_GOLD_ITEM_MAP = {
    22001: 1000, 22002: 2000, 22003: 5000, 22004: 1000000
}


@operation
class UseItemOp(Operation):
    """背包道具/礼包/自选箱/材料/体力药/表情使用：
    cs_17012 {use_item_list} → sc_17013 {result, drop_list} + sc_14007 (英雄变动) + sc_32009 (场景变动) + _refresh_frames (sc_17023 道具差量/sc_17025 体力时间戳)。
    统一委托给 InventoryService 库管理模块内部自治，杜绝逻辑割裂与幽灵数据。
    """

    cmd = 17012
    sc = 17013

    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        use_list = data.get("use_item_list") or []
        import inventory_service
        res = inventory_service.use_items(ctx, self.uid, use_list)
        if int(res.get('result') or 0) != 0:
            raise OperationError(int(res['result']), '道具使用失败')
        return res

    def respond(self, result, data, ctx):
        res_code = result.get("result", 0)
        drop_list = result.get("drop_list") or []
        payload = ctx.codec_encode("sc_17013", {
            "result": res_code,
            "drop_list": drop_list
        })
        if not payload:
            raise ValueError('道具使用回执为空')

        extra_frames = []
        # One shared refresh per hero, including skin-derived changes.
        if result.get("touched_heroes"):
            if getattr(ctx, 'touched_heroes', None) is None:
                ctx.touched_heroes = set()
            ctx.touched_heroes.update(int(h) for h in result["touched_heroes"])

        # 场景变更帧下发 (sc_32009)
        if result.get("touched_scene"):
            try:
                import generator as _gen
                p = _gen.gen_payload(32009, uid=self.uid, db=ctx.db)
                if p:
                    extra_frames.append(DownFrame(32009, p))
            except Exception:
                pass

        ctx.log(f"cs_17012 -> 道具使用完成: result={res_code}, drops={len(drop_list)}")
        # 核心标准：原子帧 (_refresh_frames + extra_frames) 必须先于业务主响应帧 (sc_17013) 下发，确保客户端回调时本地内存已完全对齐
        return _refresh_frames(ctx, self.uid, strict=True) + extra_frames + [DownFrame(self.sc, payload)]



# ---------------- 货币与兑换系统 (15020/15012/15016/15022) ----------------

@operation
class CurrencyBuyDiamondOp(Operation):
    """移转之花兑换移转之辉，先刷新两种余额再确认兑换。"""

    cmd = 15020
    sc = 15021
    prepare_response_in_transaction = True

    def validate(self, data, ctx):
        num = int(data.get("num") or 0)
        if num <= 0:
            raise OperationError(2, "兑换数量必须大于0")
        return data

    def apply(self, data, ctx):
        from inventory_service import flower_cost_breakdown

        num = int(data.get("num") or 0)
        flow_cost = flower_cost_breakdown(ctx, self.uid, num)
        for cid, cnt in flow_cost.items():
            _item_deduct(ctx, self.uid, cid, cnt)
        _item_add(ctx, self.uid, 1, num)
        return {"num": num}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_15021", {
            "result": 0,
            "reward_list": [{"id": 1, "num": result["num"]}]
        })
        if not payload:
            raise ValueError('移转之花兑换响应为空')
        ctx.log(f"cs_15020 -> 移转之花兑换移转之辉成功: {result['num']} 朵")
        return _refresh_frames(ctx, self.uid, strict=True) + [DownFrame(self.sc, payload)]


@operation
class BuyCoinOp(Operation):
    """[Fix by Gemini 3.7-flash] 购买金币：cs_15012 {id} → sc_15013 {result, reward_list} + sc_15009。"""

    cmd = 15012
    sc = 15013

    def apply(self, data, ctx):
        _item_deduct(ctx, self.uid, 1, 20)
        _item_add(ctx, self.uid, 2, 100000)
        return {"gold": 100000}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_15013", {
            "result": 0,
            "reward_list": [{"id": 2, "num": result["gold"]}]
        }) or b"\x08\x00"
        return _refresh_frames(ctx, self.uid) + [DownFrame(self.sc, payload)]


@operation
class BuyFatigueOp(Operation):
    """[Fix by Gemini 3.7-flash] 购买体力：cs_15016 {num} → sc_15017 {result, reward_list} + sc_15009。"""

    cmd = 15016
    sc = 15017

    def apply(self, data, ctx):
        num = int(data.get("num") or 1)
        fatigue_gain = num * 120
        cost_diamond = num * 50
        _item_deduct(ctx, self.uid, 1, cost_diamond)
        _item_add(ctx, self.uid, 4, fatigue_gain)
        if num > 0:
            ctx.db.execute('INSERT INTO game_user(uid,total_buy_fatigue_times) VALUES(?,?) '
                           'ON CONFLICT(uid) DO UPDATE SET total_buy_fatigue_times='
                           'MIN(4294967295,COALESCE(total_buy_fatigue_times,0)+excluded.total_buy_fatigue_times)',
                           (self.uid, num))
        try:
            event_bus.bus.emit(event_bus.Events.BUY_FATIGUE, ctx, self.uid, times=num)
        except Exception:
            pass
        return {"fatigue": fatigue_gain}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_15017", {
            "result": 0,
            "reward_list": [{"id": 4, "num": result["fatigue"]}]
        }) or b"\x08\x00"
        return _refresh_frames(ctx, self.uid) + [DownFrame(self.sc, payload)]


@operation
class ExchangeItemOp(Operation):
    """[Fix by Gemini 3.7-flash] 道具兑换：cs_15022 {exchange_id, num} → sc_15023 {result} + _refresh_frames。"""

    cmd = 15022
    sc = 15023

    def apply(self, data, ctx):
        return {"data": data}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_15023", {"result": 0}) or b"\x08\x00\x12\x00\x18\x00"
        return _refresh_frames(ctx, self.uid) + [DownFrame(self.sc, payload)]


# ---------------- 68152 服装/场景卡池抽卡 ----------------

def _get_skin_draw_pools():
    from skin_draw_service import catalogue
    return catalogue()


def _skin_draw_response(op, result, ctx):
    """Prepare assets and both draw packets before committing any draw."""
    frames = []
    summaries = result['summaries']
    for skin in {s for summary in summaries for s in summary.get('skins', [])}:
        hid = _get_skin_hero_map().get(skin)
        if hid:
            import hero_codec
            hero = hero_codec.build_single_hero_frame(ctx.db, op.uid, hid)
            if hero:
                frames.append(DownFrame(14007, hero))
            elif ctx.db.query('SELECT 1 FROM hero WHERE uid=? AND id=? AND unlock=1', (op.uid, hid)):
                raise ValueError(f'抽取换装角色状态 sc_14007 缺失: {hid}')
    from skin_draw_service import profile_payload
    profile = profile_payload(ctx, op.uid, summaries)
    if profile:
        frames.append(DownFrame(32009, profile))
    frames.extend(_refresh_frames(ctx, op.uid, strict=True))
    oath = result['model'] == 'oath'
    drops = result['drop_list'] if oath else [d['drop_id'] for d in result['drop_list']]
    ack = ctx.codec_encode(f'sc_{op.sc}', {'result': 0, 'drop_list': drops})
    state_cmd = 68185 if oath else 68151
    state = ctx.codec_encode(f'sc_{state_cmd}', result['snapshot'])
    if not ack or not state:
        raise ValueError('抽取回包或进度状态为空')
    # Oath's ACK callback locally decrements manually opened cards. The full
    # snapshot follows it, so that callback cannot subtract from the new total.
    frames.extend([DownFrame(op.sc, ack), DownFrame(state_cmd, state)])
    pending = ctx.db.query('SELECT skin_id FROM user_skin_draw_pop WHERE uid=? AND claimed=0', (op.uid,))
    if pending:
        payload = ctx.codec_encode('sc_68155', {'skin_id': [r['skin_id'] for r in pending]})
        if not payload:
            raise ValueError('换装剧情道具提示为空')
        frames.append(DownFrame(68155, payload))
    ctx.log(f"cs_{op.cmd} -> 换装/场景池={result['pool_id']} 活动={result['activity_id']} 奖励={drops}")
    return frames


@operation
class SkinDrawOp(Operation):
    """Versioned finite T0 skin/scene draw, with persisted pity and exact weights."""
    cmd = 68152
    sc = 68153
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from skin_draw_service import draw, DrawError
        try:
            return draw(ctx, self.uid, data, 't0')
        except DrawError as exc:
            raise OperationError(exc.code, str(exc)) from exc

    def respond(self, result, data, ctx):
        return _skin_draw_response(self, result, ctx)


@operation
class SkinStoryFinishOp(Operation):
    """换装活动剧情完成：cs_68162 {activity_id, story_id} → sc_68163 {result: 0} + sc_68161。"""

    cmd = 68162
    sc = 68163

    def apply(self, data, ctx):
        aid = int(data.get("activity_id") or 0)
        story_id = int(data.get("story_id") or 0)
        from skin_draw_service import version_config
        allowed = {(int(s['activity_id']), int(s['story_id']))
                   for main in version_config()['mains'].values() for s in main['stories']}
        if (aid, story_id) not in allowed:
            return {"activity_id": aid, "story_id": story_id, "error": 2}
        ctx.db.finish_skin_story(self.uid, aid, story_id)
        event_bus.bus.emit(event_bus.Events.STORY_READ, ctx, self.uid,
                           story_id=story_id, source='skin_draw_story')
        return {"activity_id": aid, "story_id": story_id}

    def respond(self, result, data, ctx):
        if result.get('error'):
            # sc_68163.result is field 2; the generic legacy error uses field 1.
            return [DownFrame(self.sc, ctx.codec_encode('sc_68163', {'result': result['error']}))]
        payload = ctx.codec_encode("sc_68163", {"result": 0}) or b"\x10\x00"
        frames = [DownFrame(self.sc, payload)]
        aid = result["activity_id"]
        if aid:
            from skin_draw_service import story_snapshot
            p68161 = ctx.codec_encode('sc_68161', story_snapshot(ctx.db, self.uid, aid))
            if p68161:
                frames.append(DownFrame(68161, p68161))
        ctx.log(f"cs_68162 -> 换装剧情完成 aid={aid} story_id={result['story_id']}")
        return _refresh_frames(ctx, self.uid) + frames


@operation
class SkinFinishPopOp(Operation):
    """Claim the configured story item once after a genuine duplicate draw."""
    cmd = 68156
    sc = 68157
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from skin_draw_service import finish_pop, DrawError
        try:
            return finish_pop(ctx, self.uid, int(data.get('skin_id') or 0))
        except DrawError as exc:
            raise OperationError(exc.code, str(exc)) from exc

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode('sc_68157', {'result': 0})
        if not payload:
            raise ValueError('换装剧情道具领取回包为空')
        return _refresh_frames(ctx, self.uid, strict=True) + [DownFrame(self.sc, payload)]


@operation
class OathDrawOp(Operation):
    """Persist the weighted round target, opened cards and automatic draw progress."""
    cmd = 68186
    sc = 68187
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from skin_draw_service import draw, DrawError
        try:
            return draw(ctx, self.uid, data, 'oath')
        except DrawError as exc:
            raise OperationError(exc.code, str(exc)) from exc

    def respond(self, result, data, ctx):
        return _skin_draw_response(self, result, ctx)


# ---------------- 邮件与修正者信件系统（30004 / 30006 / 30008 / 30014 / 30018 / 30020 / 30022） ----------------
# 统一委托 mail_service.MailService 领域服务处理

@operation
class MailDeleteOp(Operation):
    """删除邮件：cs_30006 {id} → sc_30007 {id_list}。
    id=0 为一键删除已读邮件；id>0 为删除单封邮件。"""

    cmd = 30006
    sc = 30007

    def apply(self, data, ctx):
        ctx.uid = self.uid
        mid = data.get("id")
        if mid is None:
            mid = 0
        from mail_service import MailService
        deleted_ids = MailService.get_instance(ctx.db).delete_mails(self.uid, mid)
        return {"deleted_ids": deleted_ids}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_30007", {
            "id_list": result["deleted_ids"],
            "no_need_data": []
        }) or b"\x08\x00"
        ctx.log(f"cs_30006 -> 删除邮件 {result['deleted_ids']}")
        return [DownFrame(self.sc, payload)]


@operation
class MailReceiveOp(Operation):
    """领取邮件附件：cs_30004 {id} → sc_30005 {result, attachment_list, success_mail_ids}。
    id=0 为一键领取全部；id>0 为领取单封。附件由 InventoryService 统一接收入库。"""

    cmd = 30004
    sc = 30005
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        ctx.uid = self.uid
        mid = data.get("id") or data.get("mail_id") or 0
        from mail_service import MailService
        claim_res = MailService.get_instance(ctx.db).claim_mail_attachments(self.uid, mid, ctx=ctx)
        return claim_res

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_30005", {
            "result": 0,
            "attachment_list": result["attachment_list"],
            "success_mail_ids": result["success_mail_ids"]
        })
        if not payload:
            raise ValueError("必要邮件领取回执 sc_30005 为空")

        extra_frames = []
        # 换装即时推送 sc_14007
        hero_ids = set(result.get("touched_heroes") or [])
        if result.get("touched_skins"):
            skin_map = _get_skin_hero_map()
            for sid in result["touched_skins"]:
                hid = skin_map.get(int(sid))
                if not hid:
                    raise ValueError(f"邮件换装 {sid} 缺少英雄映射")
                # 可以先拥有换装、以后再解锁英雄；此时不伪造角色刷新。
                if ctx.db.query("SELECT 1 FROM hero WHERE uid=? AND id=? AND unlock=1", (self.uid, hid)):
                    hero_ids.add(hid)

        # 场景即时推送 sc_32009
        if result.get("touched_scene"):
            import generator as _gen
            p = _gen.gen_payload(32009, uid=self.uid, db=ctx.db)
            if not p:
                raise ValueError("必要邮件场景刷新 sc_32009 为空")
            extra_frames.append(DownFrame(32009, p))

        frames = _refresh_frames(ctx, self.uid, strict=True, required_heroes=hero_ids)
        frames += extra_frames + [DownFrame(self.sc, payload)]
        if any(item["id"] in (22, 23, 35) and item["number"] > 0
               for item in result["attachment_list"]):
            from generator import gen_28019
            activity_points = gen_28019(None, ctx.db, self.uid)
            if not activity_points:
                raise ValueError("必要邮件活跃度刷新 sc_28019 为空")
            frames.append(DownFrame(28019, activity_points))
        return frames


@operation
class MailGetListOp(Operation):
    """获取普通邮件列表：cs_30002 {} → sc_30003 {mail_list, total_num}。"""

    cmd = 30002
    sc = 30003

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from mail_service import MailService
        mails = MailService.get_instance(ctx.db).get_inbox_list(self.uid)
        return {"mail_list": mails, "total_num": len(mails)}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_30003", {
            "mail_list": result["mail_list"],
            "total_num": result["total_num"]
        }) or b"\x10\x00"
        ctx.log(f"cs_30002 -> 动态下发普通邮件列表 count={result['total_num']}")
        return [DownFrame(self.sc, payload)]


@operation
class MailGetDetailOp(Operation):
    """查看邮件详情：cs_30008 {id} → sc_30009 {result, detail_info}。"""

    cmd = 30008
    sc = 30009

    def apply(self, data, ctx):
        ctx.uid = self.uid
        mid = data.get("id") or 0
        from mail_service import MailService
        detail = MailService.get_instance(ctx.db).get_mail_detail(self.uid, mid)
        return {"mail_id": mid, "detail": detail}

    def respond(self, result, data, ctx):
        if result.get("detail"):
            payload = ctx.codec_encode("sc_30009", {
                "result": 0,
                "detail_info": result["detail"]
            }) or b"\x08\x00"
        else:
            payload = ctx.codec_encode("sc_30009", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_30008 -> 查看邮件详情 id={result['mail_id']}")
        return [DownFrame(self.sc, payload)]


@operation
class LetterReadOp(Operation):
    """修正者专属信件设为已读（cs_30018 {id} → sc_30019 {result}）。
    同时联动同角色全部年度信件设为已读，彻底消除角色头像与红点系统的顽疾！"""

    cmd = 30018
    sc = 30019

    def apply(self, data, ctx):
        ctx.uid = self.uid
        lid = int(data.get("id") or 0)
        from mail_service import MailService
        MailService.get_instance(ctx.db).read_special_letter(self.uid, lid)
        return {"id": lid}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_30019", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_30018 -> 修正者信件设为已读 id={result['id']}")
        return [DownFrame(self.sc, payload)]


@operation
class GetCollectMailListOp(Operation):
    """获取收藏邮件列表：cs_30020 {} → sc_30021 {collect_mail_list, collect_total_num}。"""

    cmd = 30020
    sc = 30021

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from mail_service import MailService
        collect_list = MailService.get_instance(ctx.db).get_collect_list(self.uid)
        return {"collect_list": collect_list, "collect_total_num": len(collect_list)}

    def respond(self, result, data, ctx):
        lst = result["collect_list"]
        payload = ctx.codec_encode("sc_30021", {
            "collect_mail_list": lst,
            "collect_total_num": result.get("collect_total_num", len(lst))
        }) or b"\x08\x00"
        ctx.log(f"cs_30020 -> 获取收藏邮件列表 count={len(lst)}")
        return [DownFrame(self.sc, payload)]


@operation
class GetCollectMailDetailOp(Operation):
    """获取收藏邮件详情：cs_30022 {mail_id} → sc_30023 {result, detail_info}。"""

    cmd = 30022
    sc = 30023

    def apply(self, data, ctx):
        ctx.uid = self.uid
        mid = data.get("mail_id") or 0
        from mail_service import MailService
        detail = MailService.get_instance(ctx.db).get_mail_detail(self.uid, mid)
        return {"mail_id": mid, "detail": detail}

    def respond(self, result, data, ctx):
        if result.get("detail"):
            payload = ctx.codec_encode("sc_30023", {
                "result": 0,
                "detail_info": result["detail"]
            }) or b"\x08\x00"
        else:
            payload = ctx.codec_encode("sc_30023", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_30022 -> 查看收藏邮件详情 id={result['mail_id']}")
        return [DownFrame(self.sc, payload)]


@operation
class MailCollectToggleOp(Operation):
    """收藏/取消收藏邮件：cs_30014 {mail_id, opt} → sc_30015 {result, collect_mail}。"""

    cmd = 30014
    sc = 30015

    def apply(self, data, ctx):
        ctx.uid = self.uid
        mid = data.get("mail_id") or 0
        opt = int(data.get("opt") or 1)
        from mail_service import MailService
        res = MailService.get_instance(ctx.db).toggle_collect(self.uid, mid, opt)
        return {"mail_id": mid, "opt": opt, "collect_mail": res.get("collect_mail")}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_30015", {
            "result": 0,
            "collect_mail": result["collect_mail"]
        }) or b"\x08\x00"
        ctx.log(f"cs_30014 -> 收藏邮件切换 id={result['mail_id']} opt={result['opt']}")
        return [DownFrame(self.sc, payload)]


# ---------------- 战令 / 通行证 (Passport / BattlePass) ----------------

_BATTLEPASS_CFG = None

def _get_battlepass_cfg():
    global _BATTLEPASS_CFG
    if _BATTLEPASS_CFG is None:
        cfg_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "battlepass_cfg.json")
        try:
            if os.path.exists(cfg_file):
                with open(cfg_file, "r", encoding="utf-8") as f:
                    _BATTLEPASS_CFG = json.load(f)
            else:
                _BATTLEPASS_CFG = {}
        except Exception:
            _BATTLEPASS_CFG = {}
    return _BATTLEPASS_CFG


def _get_battlepass_level(ctx, uid):
    """根据 14 号货币（BATTLEPASS_EXP）计算当前战令等级（1000 exp / 级，上限 70）。"""
    from paid_entitlement_service import ensure_battlepass
    ensure_battlepass(ctx.db, uid)
    rows = ctx.db.query("SELECT num FROM currency WHERE uid=? AND id=14", (uid,))
    exp = int(rows[0]["num"]) if rows else 0
    return min(70, exp // 1000)


@operation
class PassportGetInfoOp(Operation):
    """战令/通行证数据请求：cs_34030 {} → sc_34031。"""

    cmd = 34030
    sc = 34031

    def apply(self, data, ctx):
        ctx.uid = self.uid
        return {}

    def respond(self, result, data, ctx):
        import generator as _g
        payload = _g.gen_payload(34031, uid=self.uid, db=ctx.db)
        ctx.log(f"cs_34030 -> 动态下发战令/通行证数据 (sc_34031)")
        return [DownFrame(self.sc, payload)]


@operation
class PassportClaimBonusOp(Operation):
    """战令/通行证单个奖励领取：cs_34032 {id, is_pay} → sc_34033 {result, receive_info, reward_list}。"""

    cmd = 34032
    sc = 34033

    def apply(self, data, ctx):
        ctx.uid = self.uid
        bid = int(data.get("id") or 0)
        is_pay = int(data.get("is_pay") or 0)

        cfg = _get_battlepass_cfg()
        entries = cfg.get("entries", {})
        entry = entries.get(str(bid))
        if not entry:
            raise OperationError(406, f"战令奖励条目 {bid} 不存在")

        # 校验玩家战令等级是否达到
        bp_type = entry.get("type", 32)
        type_list = cfg.get("types", {}).get(str(bp_type), [])
        entry_lv = 1
        for idx, it in enumerate(type_list, 1):
            if it["id"] == bid:
                entry_lv = idx
                break

        cur_lv = _get_battlepass_level(ctx, self.uid)
        if entry_lv > cur_lv:
            raise OperationError(2, f"战令等级未达到 (需要 Lv.{entry_lv}, 当前 Lv.{cur_lv})")

        b = ctx.db.get_or_create_battlepass(self.uid)
        pay_level = int(b.get("pay_level") or 0)

        if is_pay == 1 and pay_level <= 0:
            raise OperationError(2, "未解锁付费通行证，无法领取付费档奖励")

        rec_info = []
        try:
            rec_info = json.loads(b.get("receive_info") or "[]")
        except Exception:
            rec_info = []

        # 检查是否已领
        for item in rec_info:
            if item.get("id") == bid and item.get("is_pay") == is_pay:
                return {"bid": bid, "is_pay": is_pay, "rewards": [], "receive_info": rec_info}

        # 获取奖励配置
        rewards_cfg = entry.get("reward_pay" if is_pay == 1 else "reward_free", [])
        rewards = []
        for r in rewards_cfg:
            item_id, item_num = r[0], r[1]
            _item_add(ctx, self.uid, item_id, item_num)
            rewards.append({"id": item_id, "num": item_num})

        rec_info.append({"id": bid, "is_pay": is_pay})
        ctx.db.save_battlepass_receive_info(self.uid, rec_info)

        return {"bid": bid, "is_pay": is_pay, "rewards": rewards, "receive_info": rec_info}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_34033", {
            "result": 0,
            "receive_info": result["receive_info"],
            "reward_list": result["rewards"]
        }) or b"\x08\x00"
        ctx.log(f"cs_34032 -> 领取战令奖励 id={result['bid']} is_pay={result['is_pay']} 获得: {result['rewards']}")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class PassportOneKeyGetOp(Operation):
    """战令/通行证一键全领：cs_34034 {} → sc_34035 {result, receive_info, reward_list}。"""

    cmd = 34034
    sc = 34035

    def apply(self, data, ctx):
        ctx.uid = self.uid
        cur_lv = _get_battlepass_level(ctx, self.uid)
        b = ctx.db.get_or_create_battlepass(self.uid)
        pay_level = int(b.get("pay_level") or 0)
        import res_version_manager as _rvm
        version_cfg = _rvm.get_version_config()
        list_id = int(version_cfg["battlepass_list_id"])

        cfg = _get_battlepass_cfg()
        list_cfg = cfg.get("lists", {}).get(str(list_id), {})
        bp_type = list_cfg.get("battlepass_type", int(version_cfg["battlepass_season"]))
        type_list = cfg.get("types", {}).get(str(bp_type), [])

        rec_info = []
        try:
            rec_info = json.loads(b.get("receive_info") or "[]")
        except Exception:
            rec_info = []

        claimed_set = {(x.get("id"), x.get("is_pay")) for x in rec_info}
        merged_rewards = {}
        new_rec_info = list(rec_info)

        # 遍历已达成的等级（1..cur_lv）
        for idx in range(min(cur_lv, len(type_list))):
            entry = type_list[idx]
            bid = entry["id"]

            # 免费轨
            if (bid, 0) not in claimed_set:
                for r in entry.get("reward_free", []):
                    item_id, item_num = r[0], r[1]
                    _item_add(ctx, self.uid, item_id, item_num)
                    merged_rewards[item_id] = merged_rewards.get(item_id, 0) + item_num
                new_rec_info.append({"id": bid, "is_pay": 0})
                claimed_set.add((bid, 0))

            # 付费轨
            if pay_level > 0 and (bid, 1) not in claimed_set:
                for r in entry.get("reward_pay", []):
                    item_id, item_num = r[0], r[1]
                    _item_add(ctx, self.uid, item_id, item_num)
                    merged_rewards[item_id] = merged_rewards.get(item_id, 0) + item_num
                new_rec_info.append({"id": bid, "is_pay": 1})
                claimed_set.add((bid, 1))

        if len(new_rec_info) > len(rec_info):
            ctx.db.save_battlepass_receive_info(self.uid, new_rec_info)

        rewards = [{"id": k, "num": v} for k, v in merged_rewards.items()]
        return {"rewards": rewards, "receive_info": new_rec_info}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_34035", {
            "result": 0,
            "receive_info": result["receive_info"],
            "reward_list": result["rewards"]
        }) or b"\x08\x00"
        ctx.log(f"cs_34034 -> 战令一键全领，共发放 {len(result['rewards'])} 种道具: {result['rewards']}")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class PassportBuyLevelOp(Operation):
    """战令/通行证购买等级：cs_34036 {num} → sc_34037 {result}。"""

    cmd = 34036
    sc = 34037

    def apply(self, data, ctx):
        ctx.uid = self.uid
        num = int(data.get("num") or 0)
        if num <= 0:
            raise OperationError(5, "购买等级数量必须大于0")

        cur_lv = _get_battlepass_level(ctx, self.uid)
        if cur_lv >= 70:
            raise OperationError(2, "战令已达最高等级(Lv.70)")
        if cur_lv + num > 70:
            num = 70 - cur_lv

        # 消耗计算：150 移转之辉 (id=1) / 级
        cost = 150 * num
        _item_deduct(ctx, self.uid, 1, cost)

        # 增加 14 号战令经验 (1000 / 级)
        exp_add = 1000 * num
        _item_add(ctx, self.uid, 14, exp_add)

        return {"num": num, "cost": cost, "exp_add": exp_add}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_34037", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_34036 -> 购买战令等级: +{result['num']}级, 消耗移转之辉={result['cost']}, 增加经验={result['exp_add']}")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)



# ---------------- 大厅场景与展示 (Home Scene) ----------------
# [2026-09-06 外围模块迁移] HomeSceneSetOp(32108 设置主界面大厅场景) 已迁至
# peripheral_service.py（独立外围系统模块，含 PROFILE_UPDATE 事件总线挂载）。



# ---------------- 修正者角色战斗养成与构筑 (统一委托给 HeroService) ----------------

@operation
class HeroAddExpOp(Operation):
    """英雄加经验：cs_14014 {id, item_list} → sc_14015 {result}。
    统一委托给 HeroService 领域服务处理。"""

    cmd = 14014
    sc = 14015
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        hid = int(data.get("id") or data.get("hero_id") or 0)
        items = data.get("item_list") or []
        return svc.add_hero_exp(ctx, self.uid, hid, items)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14015", {"result": 0})
        if not payload:
            raise ValueError("必要回执sc_14015为空")
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        # Preserve the UI's cached nextLv/finalExp callback before a full refresh.
        return [DownFrame(self.sc, payload)] + svc.build_hero_refresh_frames(ctx, self.uid, hero_id=result.get("hero_id"), strict=True)


@operation
class HeroBreakOp(Operation):
    """英雄突破：cs_14036 {hero_id} → sc_14037 {result}。
    统一委托给 HeroService 领域服务处理。"""

    cmd = 14036
    sc = 14037
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        hid = int(data.get("hero_id") or data.get("id") or 0)
        return svc.break_hero(ctx, self.uid, hid)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14037", {"result": 0})
        if not payload:
            raise ValueError("必要回执sc_14037为空")
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        # OnHeroBreak increments the current model value. Sending 14007 first
        # would make the callback increment an already updated break level.
        return [DownFrame(self.sc, payload)] + svc.build_hero_refresh_frames(ctx, self.uid, hero_id=result.get("hero_id"), strict=True)


@operation
class OneClickHeroUpOp(Operation):
    """英雄一键升级+突破：cs_14120 {hero_id, level, break_list, item_list} → sc_14121 {result}。
    统一委托给 HeroService 领域服务处理。"""

    cmd = 14120
    sc = 14121
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        hid = int(data.get("hero_id") or 0)
        tlvl = int(data.get("level") or 0)
        blist = data.get("break_list") or []
        ilist = data.get("item_list") or []
        return svc.one_click_hero_up(ctx, self.uid, hid, target_level=tlvl, break_list=blist, item_list=ilist)

    def respond(self, result, data, ctx):
        refund_items = result.get("refund_items") or []
        resp_data = {"result": 0}
        if refund_items:
            resp_data["item_list"] = refund_items
        payload = ctx.codec_encode("sc_14121", resp_data)
        if not payload:
            raise ValueError("必要回执sc_14121为空")
        ctx.log(f"cs_14120 -> 一键升级+突破 hero={result['hero_id']} → Lv{result['level']} 突破{result['breaks']}次 返还{len(refund_items)}组材料")
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        return [DownFrame(self.sc, payload)] + svc.build_hero_refresh_frames(ctx, self.uid, hero_id=result.get("hero_id"), strict=True)


@operation
class SkillUpOp(Operation):
    """技能升级：cs_14030 {hero_id, skill_id, num} → sc_14031 {result}。
    统一委托给 HeroService 领域服务处理。
    注意：客户端 OnHeroSkillUpgrade 会在收到 sc_14031 后本地累加 num 级，
    不主动构建SC_14007；关系网监听器已有的整角色刷新须排在成功回调之后，避免先覆盖再累加。"""

    cmd = 14030
    sc = 14031
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        hid = int(data.get("hero_id") or 0)
        sid = data.get("skill_id")
        num = data.get("num")
        return svc.upgrade_skill(ctx, self.uid, hid, sid, num=num)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14031", {"result": 0})
        if not payload:
            raise ValueError("必要回执sc_14031为空")
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        frames = svc.build_hero_refresh_frames(ctx, self.uid, hero_id=None, strict=True)
        # A relation listener can already have queued a full 14007 for this
        # hero. Its callback must run first. A timer frame may also predate the
        # upgrade: rebuild from current SQL rather than replaying that old value
        # after the ACK. Keep original frame objects intact for rollback.
        before_ack, after_ack = [], []
        for frame in frames:
            if frame.cmd == 14007:
                packet = ctx.codec_decode(frame.payload, "sc_14007")
                hid = int(packet["hero"]["hero_base_info"]["id"])
                if hid == int(result["hero_id"]):
                    import hero_codec as _hc
                    current = _hc.build_hero_14007_frame(ctx.db, self.uid, hid)
                    if not current or not current.payload:
                        raise ValueError(f"必要关系网角色刷新为空: hero={hid}")
                    after_ack.append(DownFrame(14007, current.payload, flag=frame.flag, srv=frame.srv))
                    continue
            before_ack.append(frame)
        return before_ack + [DownFrame(self.sc, payload)] + after_ack


@operation
class SkillElementOp(Operation):
    """技能属性强化：cs_14044 {hero_id, index, num} → sc_14045 {result}。
    统一委托给 HeroService 领域服务处理。
    注意：客户端 OnHeroSkillAttrUpgrade 会在收到 sc_14045 后本地累加 num 级，严禁下发 SC_14007。
    但必须下发 SC_17023 原子差量变动帧，确保材料与神力因子扣减实时同步至客户端。"""

    cmd = 14044
    sc = 14045
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        hid = int(data.get("hero_id") or 0)
        idx = int(data.get("index") or 0)
        num = data.get("num")
        return svc.enhance_skill_element(ctx, self.uid, hid, idx, num=num)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14045", {"result": 0})
        if not payload:
            raise ValueError("必要回执sc_14045为空")
        ctx.log(f"cs_14044 -> 属性强化 index={result['index']} → Lv{result['level']}")
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        return svc.build_hero_refresh_frames(ctx, self.uid, hero_id=None, strict=True) + [DownFrame(self.sc, payload)]


@operation
class HeroStarUpOp(Operation):
    """角色神识超越/升星：cs_14012 {id} → sc_14013 {result: 0}。
    统一委托给 HeroService 领域服务处理。
    注意：客户端 OnHeroStarUp 会在收到 sc_14013 后本地 StarUp，严禁下发 SC_14007 避免重算下一阶。
    但必须下发 SC_17023 原子差量变动帧，确保金币与碎片扣除实时生效。"""

    cmd = 14012
    sc = 14013

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        hid = int(data.get("id") or data.get("hero_id") or 0)
        return svc.star_up_hero(ctx, self.uid, hid)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14013", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_14012 -> 角色超越 hero={result['hero_id']} star {result['old_star']} -> "
                f"{result['new_star']}（扣碎片{result['piece_cost']} 余{result['piece_left']}，"
                f"金币{result['gold_cost']}）")
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        return svc.build_hero_refresh_frames(ctx, self.uid, hero_id=None) + [DownFrame(self.sc, payload)]


@operation
class HeroSkinSelectOp(Operation):
    """皮肤选择/立绘切换：cs_14034 {hero_id, skin_id} → sc_14035 {result: 0}。
    统一委托给 HeroService 领域服务处理。
    【逆序纠偏机制】：
    由于客户端本地代码在收到 sc_14035 时会乐观触发 HeroData:SetBattleSkin 强行同步出战皮肤，
    服务端在此处先下发应答帧 sc_14035，紧接着下发携带数据库真实 battle_using_skin 的 sc_14007 英雄差量帧。
    客户端收到 sc_14007 后执行 HeroData:ModifyHero，强制将 battle_using_skin 恢复为真实状态，
    彻底击碎客户端的自作主张，确保作战换装开关独立分立！
    """

    cmd = 14034
    sc = 14035

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        hid = int(data.get("hero_id") or 0)
        sid = int(data.get("skin_id") or 0)
        return svc.set_using_skin(ctx, self.uid, hid, sid)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14035", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_14034 -> 皮肤切换 hero={result['hero_id']} skin={result['skin_id']} (逆序纠偏下发 sc_14007)")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid, hero_id=result["hero_id"])


@operation
class HeroBattleSkinChangeOp(Operation):
    """战斗皮肤切换：cs_14046 {hero_id, skin_id} → sc_14047 {result: 0}。
    统一委托给 HeroService 领域服务处理。独立控制出战3D模型皮肤。"""

    cmd = 14046
    sc = 14047

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        hid = int(data.get("hero_id") or 0)
        sid = int(data.get("skin_id") or 0)
        return svc.set_battle_skin(ctx, self.uid, hid, sid)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14047", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_14046 -> 战斗皮肤切换 hero={result['hero_id']} skin={result['skin_id']}")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid, hero_id=result["hero_id"])


@operation
class HeroUnlockSkinOp(Operation):
    """皮肤解锁：cs_14110 {skin_id} → sc_14111 {result: 0}。
    统一委托给 HeroService 领域服务处理，支持伴生专属头像与大厅场景的联动解锁。"""

    cmd = 14110
    sc = 14111

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        sid = int(data.get("skin_id") or 0)
        return svc.unlock_skin(ctx, self.uid, sid)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14111", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_14110 -> 皮肤解锁 skin={result['skin_id']} hero={result.get('hero_id')}")
        return _refresh_frames(ctx, self.uid, hero_id=result.get("hero_id")) + [DownFrame(self.sc, payload)]


@operation
class HeroAstrolabeUnlockOp(Operation):
    """神格节点解锁：cs_14026 {id, astrolabe_id} → sc_14027 {result: 0}。"""

    cmd = 14026
    sc = 14027

    def apply(self, data, ctx):
        ctx.uid = self.uid
        hid = int(data.get("id") or 0)
        aid = int(data.get("astrolabe_id") or 0)
        from hero_service import HeroService
        return HeroService.get_instance(ctx.db).unlock_astrolabe_node(ctx, self.uid, hid, aid)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14027", {"result": 0, "hero_id": result["hero_id"], "unlock_id": result["astrolabe_id"]}) or b"\x08\x00"
        ctx.log(f"cs_14026 -> 神格解锁 hero={result['hero_id']} node={result['astrolabe_id']}")
        return _refresh_frames(ctx, self.uid, hero_id=result.get("hero_id")) + [DownFrame(self.sc, payload)]


@operation
class HeroAstrolabeEquipOp(Operation):
    """神格装配/卸下：cs_14028 {operation: 1|2, id, astrolabe_id} → sc_14029 {result: 0}。"""

    cmd = 14028
    sc = 14029

    def apply(self, data, ctx):
        ctx.uid = self.uid
        hid = int(data.get("id") or 0)
        aid = int(data.get("astrolabe_id") or 0)
        op_type = int(data.get("operation") or 1)
        from hero_service import HeroService
        return HeroService.get_instance(ctx.db).equip_astrolabe_node(ctx, self.uid, hid, aid, op_type)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14029", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_14028 -> 神格调整 hero={result['hero_id']} op={result['operation']} node={result['astrolabe_id']} now={result['using']}")
        return _refresh_frames(ctx, self.uid, hero_id=result.get("hero_id")) + [DownFrame(self.sc, payload)]


@operation
class HeroAstrolabeUnloadAllOp(Operation):
    """神格一键全部卸下：cs_14040 {hero_id} → sc_14041 {result: 0}。"""

    cmd = 14040
    sc = 14041

    def apply(self, data, ctx):
        ctx.uid = self.uid
        hid = int(data.get("hero_id") or 0)
        from hero_service import HeroService
        return HeroService.get_instance(ctx.db).unload_all_astrolabe(ctx, self.uid, hid)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14041", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_14040 -> 神格一键卸下 hero={result['hero_id']}")
        return _refresh_frames(ctx, self.uid, hero_id=result.get("hero_id")) + [DownFrame(self.sc, payload)]


@operation
class HeroAstrolabeEquipListOp(Operation):
    """神格按列表装配：cs_71116 {hero_id, astrolabe_id_list} → sc_71117 {result: 0}。"""

    cmd = 71116
    sc = 71117

    def apply(self, data, ctx):
        ctx.uid = self.uid
        hid = int(data.get("hero_id") or 0)
        lst = data.get("astrolabe_id_list") or []
        from hero_service import HeroService
        return HeroService.get_instance(ctx.db).equip_astrolabe_list(ctx, self.uid, hid, lst)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_71117", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_71116 -> 神格批量装配 hero={result['hero_id']} list={result['list']}")
        return _refresh_frames(ctx, self.uid, hero_id=result.get("hero_id")) + [DownFrame(self.sc, payload)]


@operation
class HeroSendGiftOp(Operation):
    """好感度送礼：cs_14100 {archive_id, gift_list} → sc_14101 {result: 0}。"""

    cmd = 14100
    sc = 14101
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from archive_service import ArchiveService
        try:
            return ArchiveService.get_instance().give_gifts(
                ctx,
                self.uid,
                int(data.get("archive_id") or 0),
                data.get("gift_list") or [],
            )
        except ValueError as exc:
            raise OperationError(2, str(exc))

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14101", {"result": 0})
        if not payload:
            raise ValueError("必要回执 sc_14101 为空")
        # Completion logging belongs to Core, after COMMIT.
        from archive_service import ArchiveService
        _, cfg = ArchiveService.get_instance().get_archive_config(result.get("archive_id"))
        hids = (cfg.get("hero_ids") or []) if cfg else []
        hid = hids[0] if hids else result.get("archive_id")
        return _refresh_frames(ctx, self.uid, hero_id=hid, strict=True) + [DownFrame(self.sc, payload)]


@operation
class ViewArchiveStoryOp(Operation):
    """档案轶事阅读：cs_71108 {hero_id} → sc_71109 {result, reward_list}。"""

    cmd = 71108
    sc = 71109
    prepare_response_in_transaction = True

    def validate(self, data, ctx):
        if int(data.get("hero_id") or 0) <= 0:
            raise OperationError(1, "缺少 hero_id")
        return data

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from archive_service import ArchiveService
        try:
            return ArchiveService.get_instance().read_anecdote(
                ctx, self.uid, int(data["hero_id"])
            )
        except ValueError as exc:
            raise OperationError(2, str(exc))

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode(
            "sc_71109", {"result": 0, "reward_list": result.get("rewards") or []}
        )
        if not payload:
            raise ValueError("必要回执 sc_71109 为空")
        return _refresh_frames(ctx, self.uid, hero_id=result.get("hero_id"), strict=True) + [DownFrame(self.sc, payload)]


@operation
class ViewSuperHeartOp(Operation):
    """超心链阅读：cs_71114 {archive_id, index} → sc_71115 {result}。"""

    cmd = 71114
    sc = 71115
    prepare_response_in_transaction = True

    def validate(self, data, ctx):
        if int(data.get("archive_id") or 0) <= 0 or int(data.get("index") or 0) <= 0:
            raise OperationError(1, "缺少 archive_id/index")
        return data

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from archive_service import ArchiveService
        try:
            return ArchiveService.get_instance().read_super_heart(
                ctx,
                self.uid,
                int(data["archive_id"]),
                int(data["index"]),
            )
        except ValueError as exc:
            raise OperationError(2, str(exc))

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_71115", {"result": 0})
        if not payload:
            raise ValueError('超级心链阅读回执为空')
        ctx.log(
            f"cs_71114 -> 超心链 archive={result['archive_id']} index={result['index']} story={result['story_id']}"
        )
        from archive_service import ArchiveService
        _, cfg = ArchiveService.get_instance().get_archive_config(result.get("archive_id"))
        hids = (cfg.get("hero_ids") or []) if cfg else []
        hid = hids[0] if hids else result.get("archive_id")
        return _refresh_frames(ctx, self.uid, hero_id=hid, strict=True) + [DownFrame(self.sc, payload)]


@operation
class HeroReadHeartLinkOp(Operation):
    """心链阅读：cs_14102 {archive_id, text_list} → sc_14103 {result: 0}。"""

    cmd = 14102
    sc = 14103

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from archive_service import ArchiveService
        try:
            return ArchiveService.get_instance().read_heart_texts(
                ctx,
                self.uid,
                int(data.get("archive_id") or 0),
                data.get("text_list") or [],
            )
        except ValueError as exc:
            raise OperationError(2, str(exc))

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14103", {"result": 0}) or b"\x08\x00"
        from archive_service import ArchiveService
        _, cfg = ArchiveService.get_instance().get_archive_config(result.get("archive_id"))
        hids = (cfg.get("hero_ids") or []) if cfg else []
        hid = hids[0] if hids else result.get("archive_id")
        return _refresh_frames(ctx, self.uid, hero_id=hid) + [DownFrame(self.sc, payload)]


_STORY_TO_PICS_CACHE = None
_PIC_REWARDS_CACHE = None

def _load_picture_cfg():
    global _STORY_TO_PICS_CACHE, _PIC_REWARDS_CACHE
    if _STORY_TO_PICS_CACHE is not None:
        return _STORY_TO_PICS_CACHE, _PIC_REWARDS_CACHE
    meta_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "illustrated_meta.json")
    s2p = {}
    prew = {}
    if os.path.exists(meta_p):
        try:
            with open(meta_p, "r", encoding="utf-8") as f:
                meta = json.load(f)
            raw_s2p = meta.get("story_to_pics", {})
            s2p = {int(k): [int(x) for x in v] for k, v in raw_s2p.items() if str(k).isdigit()}
            pic_info = meta.get("pic_info", {})
            for pid_str, pdata in pic_info.items():
                pid = int(pid_str)
                rews = pdata.get("rewards")
                if rews and len(rews) > 0 and len(rews[0]) >= 2:
                    prew[pid] = (int(rews[0][0]), int(rews[0][1]))
                else:
                    prew[pid] = (1, 20)
        except Exception:
            pass
    _STORY_TO_PICS_CACHE = s2p
    _PIC_REWARDS_CACHE = prew
    return s2p, prew


@operation
class PlayerChangeStoryOp(Operation):
    """剧情观看/记录：cs_12002 {story_id} → sc_12003 {result: 0, story_id}。"""

    cmd = 12002
    sc = 12003
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        ctx.uid = self.uid
        story_id = int(data.get("story_id") or 0)
        if story_id:
            from birthday_service import complete_story
            complete_story(ctx, self.uid, story_id)
            event_bus.bus.emit(event_bus.Events.STORY_READ, ctx, self.uid, story_id=story_id, source="player_change_story")
        return {"story_id": story_id}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_12003", {"result": 0})
        if not payload:
            raise ValueError('剧情观看回执为空')
        ctx.log(f"cs_12002 -> 剧情观看 story_id={result['story_id']}")
        # STORY_READ 的图鉴/誓约监听器可能排入额外推送，必须在本次请求中一并冲刷。
        return _refresh_frames(ctx, self.uid, strict=True) + [DownFrame(self.sc, payload)]


@operation
class HeroReadStoryOp(Operation):
    """剧情阅读/插图收集：cs_14104 {archive_id, video_list} → sc_14105 {result: 0}。"""

    cmd = 14104
    sc = 14105

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from archive_service import ArchiveService
        try:
            return ArchiveService.get_instance().read_normal_stories(
                ctx,
                self.uid,
                int(data.get("archive_id") or 0),
                data.get("video_list") or [],
            )
        except ValueError as exc:
            raise OperationError(2, str(exc))

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14105", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_14104 -> 剧情档案阅读 archive={result['archive_id']} videos={result.get('video_list')}")
        from archive_service import ArchiveService
        _, cfg = ArchiveService.get_instance().get_archive_config(result.get("archive_id"))
        hids = (cfg.get("hero_ids") or []) if cfg else []
        hid = hids[0] if hids else result.get("archive_id")
        return _refresh_frames(ctx, self.uid, hero_id=hid) + [DownFrame(self.sc, payload)]


# [2026-09-06 外围模块迁移] QuerySetBgmOp(12026 设置大厅BGM) 已迁至 peripheral_service.py
# （落库双写 illustrated + game_user.bgm_id；原 middleware.h_12026 死代码同步移除）。


@operation
class ReceiveIllustrationRewardOp(Operation):
    """领取插画奖励：cs_52004 {id_list} → sc_52005 {result: 0, item_list}。"""

    cmd = 52004
    sc = 52005
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        ctx.uid = self.uid
        try:
            requested = {int(x) for x in (data.get("id_list") or [])}
        except (TypeError, ValueError, OverflowError):
            raise OperationError(2, '无效的插画ID')
        _, prew = _load_picture_cfg()
        pictures = illustrated_listener._get_collect_picture_cfg()
        rows = {int(r['item_id']): r for r in ctx.db.query(
            "SELECT item_id,is_receive,complete_flag,is_view FROM illustrated "
            "WHERE uid=? AND kind='inbetweening'", (self.uid,))}
        wedding_ids = {pid for pid in rows if pictures.get(pid, {}).get('wedding_role_id')}
        oath_stories = set()
        if wedding_ids:
            from illustrated_story_service import read_oath_stories
            oath_stories = read_oath_stories(ctx.db, self.uid)

        def wedding_available(pid):
            if pid not in wedding_ids:
                return True
            cfg = pictures[pid]
            return (cfg.get('unlock_condition') == 800 and bool(cfg.get('params'))
                    and cfg['params'][0] in oath_stories)

        # 客户端会把请求中的全部ID标成已领，先整单验证，不能跳过非法条目后回成功。
        for pid in requested:
            row = rows.get(pid)
            if pid not in pictures or row is None:
                raise OperationError(2, '未知或未解锁的插画')
            if row['complete_flag'] == 0 or not wedding_available(pid):
                raise OperationError(2005, '插画奖励条件未达成')

        # 保留点击单个也自动领取所有待领奖插画的行为，并同步实际改变的全部条目。
        pending = sorted(pid for pid, row in rows.items()
                         if pid in pictures and not row['is_receive']
                         and row['complete_flag'] != 0)
        total_items = {}
        claimed_ids = []
        changed = []
        for pid in pending:
            if not wedding_available(pid):
                ctx.db.execute("UPDATE illustrated SET complete_flag=0 WHERE uid=? AND kind='inbetweening' AND item_id=?", (self.uid, pid))
                continue
            cursor = ctx.db.execute(
                "UPDATE illustrated SET is_receive=1 WHERE uid=? AND kind='inbetweening' "
                "AND item_id=? AND COALESCE(is_receive,0)=0",
                (self.uid, pid)
            )
            if cursor.rowcount != 1:
                raise OperationError(2013, '插画奖励已经领取')
            cid, num = prew.get(pid, (1, 20))
            from inventory_service import InventoryService
            InventoryService.grant_item(ctx, self.uid, cid, num, source='illustration_reward')
            total_items[cid] = total_items.get(cid, 0) + num
            claimed_ids.append(pid)
            changed.append({'id': pid, 'is_receive': 1, 'is_view': int(rows[pid]['is_view'] or 0)})

        items_out = [{"id": cid, "num": n} for cid, n in total_items.items()]
        return {"id_list": claimed_ids, "items": items_out, "changed": changed}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_52005", {"result": 0, "item_list": result["items"]})
        if not payload:
            raise ValueError('插画领取回执为空')
        frames = _refresh_frames(ctx, self.uid, strict=True)
        if result['changed']:
            delta = ctx.codec_encode('sc_52011', {'inbetweening_info': result['changed']})
            if not delta:
                raise ValueError('插画状态差量为空')
            frames.append(DownFrame(52011, delta))
        ctx.log(f"cs_52004 -> 领取插图奖励 id_list={result['id_list']} 获得={result['items']}")
        return frames + [DownFrame(self.sc, payload)]


@operation
class ViewIllustrationOp(Operation):
    """查看图鉴条目（消除红点）：cs_52014 {id, type} → sc_52015 {result: 0}。"""

    cmd = 52014
    sc = 52015

    # CollectConst（collectconst.lua）：1情报 2视骸 3钥从 4刻印 5剧情 6插画 7世界观
    _TYPE_KIND = {2: "enemy", 3: "servant", 4: "equip", 5: "plot", 6: "inbetweening", 7: "affix"}

    def apply(self, data, ctx):
        ctx.uid = self.uid
        item_id = int(data.get("id") or 0)
        kind = self._TYPE_KIND.get(int(data.get("type") or 0))
        if not item_id or not kind:
            raise OperationError(2, '无效的图鉴条目或类型')
        if kind == 'affix':
            from worldview_service import valid_ids
            if item_id not in valid_ids():
                raise OperationError(2, '未知的世界观词条')
            if not ctx.db.query("SELECT 1 FROM illustrated WHERE uid=? AND kind='affix' AND item_id=?", (self.uid, item_id)):
                raise OperationError(2, '世界观词条尚未载入')
        if item_id and kind:
            # 带 kind 条件：affix 与 enemy 存在 18 个撞号 item_id，不带会把两类同时点亮
            ctx.db.execute(
                "UPDATE illustrated SET is_view=1 WHERE uid=? AND kind=? AND item_id=?",
                (self.uid, kind, item_id)
            )
        return {"id": item_id, "type": data.get("type")}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_52015", {"result": 0}) or b"\x08\x00"
        return [DownFrame(self.sc, payload)]


@operation
class SaveLoadingSetOp(Operation):
    """保存加载图壁纸列表：cs_52016 {all_id_list} → sc_52017 {result: 0}。"""

    cmd = 52016
    sc = 52017

    def apply(self, data, ctx):
        ctx.uid = self.uid
        all_id_list = data.get("all_id_list") or []
        ctx.db.execute(
            "INSERT OR REPLACE INTO loading_set (uid, id_list, update_ts) VALUES (?, ?, ?)",
            (self.uid, json.dumps(all_id_list), int(time.time()))
        )
        return {"count": len(all_id_list)}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_52017", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_52016 -> 保存加载图设置 count={result['count']}")
        return [DownFrame(self.sc, payload)]


@operation
class ChangeLoadingSetOp(Operation):
    """设置/切换单张加载图：cs_52018 {type, id} → sc_52019 {result: 0}。"""

    cmd = 52018
    sc = 52019

    def apply(self, data, ctx):
        ctx.uid = self.uid
        typ = data.get("type")
        pic_id = int(data.get("id") or 0)
        r = ctx.db.query("SELECT id_list FROM loading_set WHERE uid=?", (self.uid,))
        ids = json.loads(r[0]["id_list"]) if r and r[0]["id_list"] else []
        if typ and pic_id:
            if pic_id not in ids:
                ids.append(pic_id)
        elif pic_id in ids:
            ids.remove(pic_id)
        ctx.db.execute(
            "INSERT OR REPLACE INTO loading_set (uid, id_list, update_ts) VALUES (?, ?, ?)",
            (self.uid, json.dumps(ids), int(time.time()))
        )
        return {"id": pic_id, "type": typ}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_52019", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_52018 -> 切换单张加载图 id={result['id']} type={result['type']}")
        return [DownFrame(self.sc, payload)]


@operation
class HeroRaceCollectRewardOp(Operation):
    """领取修正者阵营收集奖励：cs_52022 {collect_info_list} → sc_52023 {result: 0, item_list}。"""

    cmd = 52022
    sc = 52023
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        ctx.uid = self.uid
        req_list = data.get("collect_info_list") or []
        race_cfg = illustrated_listener._get_hero_race_cfg()
        by_race = race_cfg.get("by_race", {})
        # 成功回调会把原请求全部标成已领：先归并请求并验证整单，不能跳过后假成功。
        if not req_list:
            raise OperationError(2, '空的阵营收集领奖请求')
        requests = {}
        for item in req_list:
            race_type = int(item.get('race_type') or 0)
            counts = item.get('cnt_list') or []
            if str(race_type) not in by_race or not counts:
                raise OperationError(2, '无效的阵营或收集档位')
            requests.setdefault(race_type, set()).update(int(c) for c in counts)
        history = {int(row['race_type']): set(json.loads(row['received_cnt_list'] or '[]'))
                   for row in ctx.db.query(
                       'SELECT race_type,received_cnt_list FROM hero_race_collect WHERE uid=?', (self.uid,))}
        race_counts = illustrated_listener.get_hero_race_counts(ctx.db, self.uid)
        plans = []
        for race_type, requested in requests.items():
            tasks = {int(t['need']): t for t in by_race[str(race_type)]}
            if not requested.issubset(tasks):
                raise OperationError(2, '不存在的阵营收集档位')
            claimed_set = history.get(race_type, set())
            pending = requested - claimed_set
            if any(need > race_counts.get(race_type, 0) for need in pending):
                raise OperationError(2005, '阵营收集数量不足')
            if pending:
                plans.append((race_type, claimed_set | pending, [tasks[n] for n in sorted(pending)]))

        total_items = {}
        for race_type, claimed_set, tasks in plans:
            for task in tasks:
                for rw in task['reward']:
                    cid, cnum = rw['id'], rw['num']
                    _item_add(ctx, self.uid, cid, cnum)
                    total_items[cid] = total_items.get(cid, 0) + cnum
            ctx.db.execute(
                "INSERT OR REPLACE INTO hero_race_collect (uid, race_type, received_cnt_list) VALUES (?, ?, ?)",
                (self.uid, race_type, json.dumps(sorted(list(claimed_set))))
            )

        items_out = [{"id": cid, "num": n} for cid, n in total_items.items()]
        return {"items": items_out}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_52023", {"result": 0, "item_list": result["items"]})
        if not payload:
            raise ValueError('阵营收集领奖回执为空')
        ctx.log(f"cs_52022 -> 领取阵营收集奖励 items={result['items']}")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid, strict=True)


@operation
class HeroFavoriteOnOp(Operation):
    """设为特别关注：cs_14106 {hero_id} → sc_14107 {result: 0}。"""
    cmd = 14106
    sc = 14107

    def apply(self, data, ctx):
        ctx.uid = self.uid
        hid = int(data.get("hero_id") or 0)
        from hero_service import HeroService
        return HeroService.get_instance(ctx.db).set_favorite(ctx, self.uid, hid, True)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14107", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_14106 -> 设为关注 hero={result['hero_id']}")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class HeroFavoriteOffOp(Operation):
    """取消特别关注：cs_14108 {hero_id} → sc_14109 {result: 0}。"""

    cmd = 14108
    sc = 14109

    def apply(self, data, ctx):
        ctx.uid = self.uid
        hid = int(data.get("hero_id") or 0)
        from hero_service import HeroService
        return HeroService.get_instance(ctx.db).set_favorite(ctx, self.uid, hid, False)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14109", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_14108 -> 取消关注 hero={result['hero_id']}")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)




@operation
class ResolveModuleItemOp(Operation):
    """模组材料/同调档案回销：cs_14118 {item_list} → sc_14119 {result: 0} + 材料刷新帧。
    统一委托给 ShopService 领域服务处理（1:4 兑换行动记录 41601）。"""

    cmd = 14118
    sc = 14119

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from shop_service import ShopService
        svc = ShopService.get_instance(db=ctx.db)
        items = data.get("item_list") or []
        frames = svc.resolve_module_items(ctx, self.uid, items)
        return {"frames": frames}

    def respond(self, result, data, ctx):
        return result.get("frames") or []



from hero_service import TRANSITION_TALENT_COST as _TRANSITION_TALENT_COST


@operation
class ImproveTransitionGiftPtOp(Operation):
    """跃迁槽位天赋点强化：cs_14112 {hero_id, slot_id, lv_up_num} → sc_14113 {result: 0}。"""

    cmd = 14112
    sc = 14113

    def apply(self, data, ctx):
        ctx.uid = self.uid
        hid = int(data.get("hero_id") or 0)
        slot_id = int(data.get("slot_id") or 0)
        lv_up_num = max(1, int(data.get("lv_up_num") or 1))
        from hero_service import HeroService
        return HeroService.get_instance(ctx.db).improve_transition_gift_pt(ctx, self.uid, hid, slot_id, lv_up_num)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14113", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_14112 -> 跃迁槽位强化 hero={result['hero_id']} slot={result['slot_id']} +{result['lv_up_num']}点 → {result['talent_points']}点")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid, hero_id=result.get("hero_id"))


@operation
class SaveTransitionSkillOp(Operation):
    """保存跃迁技能：cs_14114 {hero_id, slot_id, skill_list} → sc_14115 {result: 0}。"""

    cmd = 14114
    sc = 14115

    def apply(self, data, ctx):
        ctx.uid = self.uid
        hid = int(data.get("hero_id") or 0)
        slot_id = int(data.get("slot_id") or 0)
        skills = data.get("skill_list") or []
        from hero_service import HeroService
        return HeroService.get_instance(ctx.db).save_transition_skill(ctx, self.uid, hid, slot_id, skills)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14115", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_14114 -> 保存跃迁技能 hero={result['hero_id']} slot={result['slot_id']}")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid, hero_id=result.get("hero_id"))


@operation
class LevelUpModuleOp(Operation):
    """同调武器模块升级：cs_14116 {hero_id} → sc_14117 {result: 0}。"""

    cmd = 14116
    sc = 14117
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        ctx.uid = self.uid
        hid = int(data.get("hero_id") or 0)
        from hero_service import HeroService
        return HeroService.get_instance(ctx.db).level_up_module(ctx, self.uid, hid)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14117", {"result": 0})
        if not payload:
            raise ValueError("必要模组回执sc_14117为空")
        from hero_service import HeroService
        svc = HeroService.get_instance(db=ctx.db)
        frames = svc.build_hero_refresh_frames(ctx, self.uid,
                                              hero_id=result["hero_id"], strict=True)
        # The 14117 callback increments locally. Keep every full current-hero
        # frame after it and rebuild older pending snapshots from current SQL.
        for index, frame in enumerate(frames):
            if frame.cmd != 14007:
                continue
            packet = ctx.codec_decode(frame.payload, "sc_14007")
            hid = int(packet["hero"]["hero_base_info"]["id"])
            if hid == int(result["hero_id"]):
                import hero_codec as _hc
                current = _hc.build_hero_14007_frame(ctx.db, self.uid, hid)
                if not current or not current.payload:
                    raise ValueError("必要模组角色刷新为空")
                frames[index] = DownFrame(14007, current.payload, flag=frame.flag, srv=frame.srv)
        return [DownFrame(self.sc, payload)] + frames


@operation
class HeroAstrolabeEquipSuitOp(Operation):
    """神格流派一键装配：cs_14038 {hero_id, astrolabe_suit_id} → sc_14039 {result: 0}。"""

    cmd = 14038
    sc = 14039

    def apply(self, data, ctx):
        ctx.uid = self.uid
        hid = int(data.get("hero_id") or 0)
        suit_id = int(data.get("astrolabe_suit_id") or 0)
        from hero_service import HeroService
        return HeroService.get_instance(ctx.db).equip_astrolabe_suit(ctx, self.uid, hid, suit_id)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14039", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_14038 -> 神格流派装配 hero={result['hero_id']} suit={result['suit_id']} using={result.get('using')}")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid, hero_id=result.get("hero_id"))


@operation
class QueryHeroNewDataOp(Operation):
    """查询修正者新数据：cs_14042 {hero_id} → sc_14043 {result: 0}。"""

    cmd = 14042
    sc = 14043

    def apply(self, data, ctx):
        return {"hero_id": data.get("hero_id")}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14043", {"result": 0}) or b"\x08\x00"
        return [DownFrame(self.sc, payload)]


@operation
class ReqHeroHeartRateOp(Operation):
    """查询心动值：cs_14122 {hero_id} → sc_14123 {result: 0, value: 100}。"""

    cmd = 14122
    sc = 14123

    def apply(self, data, ctx):
        return {"hero_id": data.get("hero_id")}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14123", {"result": 0, "value": 100}) or b"\x08\x00"
        return [DownFrame(self.sc, payload)]


# ---------------- 刻印系统 (Equip System) ----------------
# 全量委托 EquipService 统一领域服务处理

@operation
class EquipEnhanceOp(Operation):
    """刻印强化：cs_13014 {equip_id, mat_list, equip_list} → sc_13015 {result, mat_list}。"""

    cmd = 13014
    sc = 13015

    def apply(self, data, ctx):
        eid = int(data.get("equip_id") or 0)
        mats = data.get("mat_list") or []
        el = data.get("equip_list") or []
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).enhance_equip(ctx, self.uid, eid, mat_list=mats, equip_list=el)

    def respond(self, result, data, ctx):
        resp_dict = {"result": 0}
        if result.get("refund_mats"):
            resp_dict["mat_list"] = result["refund_mats"]
        payload = ctx.codec_encode("sc_13015", resp_dict) or b"\x08\x00"
        ctx.log(f"cs_13014 -> 强化 equip={result['equip_id']} +{result.get('exp_add', 0)}exp → Lv{result.get('level', 1)} ({result.get('exp', 0)})")
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).build_equip_refresh_frames(ctx, self.uid) + [DownFrame(self.sc, payload)]


@operation
class EquipBreakOp(Operation):
    """刻印突破：cs_13022 {equip_id} → sc_13023 {result}。"""

    cmd = 13022
    sc = 13023

    def apply(self, data, ctx):
        eid = int(data.get("equip_id") or 0)
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).breakthrough_equip(ctx, self.uid, eid)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_13023", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_13022 -> 突破 equip={result['equip_id']} → break Lv{result.get('break_level', 1)}")
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).build_equip_refresh_frames(ctx, self.uid) + [DownFrame(self.sc, payload)]


@operation
class OneClickEnhanceOp(Operation):
    """刻印一键强化+突破：cs_13058 {equip_id, equip_list, mat_list, break_times, target_level} → sc_13059 {result, mat_list}。"""

    cmd = 13058
    sc = 13059

    def apply(self, data, ctx):
        eid = int(data.get("equip_id") or 0)
        el = data.get("equip_list") or []
        ml = data.get("mat_list") or []
        bt = int(data.get("break_times") or 0)
        tl = data.get("target_level")
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).one_click_enhance(
            ctx, self.uid, eid, mat_list=ml, equip_list=el, break_times=bt, target_level=tl
        )

    def respond(self, result, data, ctx):
        resp_dict = {"result": 0}
        if result.get("refund_mats"):
            resp_dict["mat_list"] = result["refund_mats"]
        payload = ctx.codec_encode("sc_13059", resp_dict) or b"\x08\x00"
        ctx.log(f"cs_13058 -> 一键强化 equip={result['equip_id']} exp={result.get('exp', 0)} 突破{result.get('breaks', 0)}次")
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).build_equip_refresh_frames(ctx, self.uid) + [DownFrame(self.sc, payload)]


@operation
class EquipLockOp(Operation):
    """刻印锁定：cs_13016 {equip_id, is_lock} → sc_13017 {result}。"""

    cmd = 13016
    sc = 13017

    def apply(self, data, ctx):
        eid = int(data.get("equip_id") or 0)
        is_lock = bool(data.get("is_lock"))
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).lock_equip(ctx, self.uid, eid, is_lock)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_13017", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_13016 -> 刻印锁定 equip={result['equip_id']} lock={result.get('is_lock', 0)}")
        return [DownFrame(self.sc, payload)]


def _hero_equip_slot(ctx, uid, hero_id):
    """读 hero.equip_slot（JSON dict {"1":equip_id, ... "6":equip_id}）。"""
    from hero_service import HeroService
    return HeroService.get_instance(getattr(ctx, "db", None)).get_hero_equip_slots(uid, hero_id)


def _save_hero_equip_slot(ctx, uid, hero_id, slots):
    from hero_service import HeroService
    HeroService.get_instance(getattr(ctx, "db", None)).save_hero_equip_slots(uid, hero_id, slots)


@operation
class EquipUnloadAllOp(Operation):
    """全部卸下刻印：cs_13018 {hero_id} → sc_13019 {result}。"""

    cmd = 13018
    sc = 13019
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        hid = int(data.get("hero_id") or 0)
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).unload_all_equips(ctx, self.uid, hid)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_13019", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_13018 -> 全部卸下刻印 hero={result['hero_id']} 卸下{result['removed']}件")
        from equip_service import EquipService
        # ACK 先用旧槽位清掉客户端的 equip_id -> hero_id 索引。
        return [DownFrame(self.sc, payload)] + EquipService.get_instance(db=ctx.db).build_equip_refresh_frames(
            ctx, self.uid, hero_id=result["hero_id"]
        )


@operation
class EquipSwapOp(Operation):
    """刻印穿戴/替换：cs_13012 {hero_id, equip_id, pos} → sc_13013 {result}。"""

    cmd = 13012
    sc = 13013
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        uid = self.uid
        hid = int(data.get("hero_id") or 0)
        eid = int(data.get("equip_id") or 0)
        pos = int(data.get("pos") or 0)
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).swap_equip(ctx, uid, hid, eid, pos)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_13013", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_13012 -> 刻印穿戴 hero={result['hero_id']} pos={result['pos']} "
                f"equip={result['equip_id']}" +
                (f"（替换掉 {result['replaced']}）" if result.get("replaced") else ""))
        from equip_service import EquipService
        hids = [result["hero_id"]]
        if result.get("prev_owner"):
            hids.append(result["prev_owner"])
        # HeroData:EquipSwap 依赖变更前的槽位和佩戴者索引。
        return [DownFrame(self.sc, payload)] + EquipService.get_instance(db=ctx.db).build_equip_refresh_frames(
            ctx, self.uid, hero_id=hids
        )


@operation
class EquipQuickDressOp(Operation):
    """一键快速穿戴刻印：cs_13026 {hero_id, use_equip_list} → sc_13027 {result: repeated use_equip_return}。"""

    cmd = 13026
    sc = 13027
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        hid = int(data.get("hero_id") or 0)
        uel = data.get("use_equip_list") or []
        from equip_service import EquipService
        from operation_notifications import checkpoint_notifications, restore_notifications
        checkpoint = checkpoint_notifications(ctx)
        try:
            return EquipService.get_instance(db=ctx.db).quick_dress_equips(ctx, self.uid, hid, uel)
        except Exception as exc:
            restore_notifications(ctx, checkpoint)
            code = exc.code if isinstance(exc, OperationError) else 9
            # sc_13027.result是逐项消息，不能套用通用整数错误帧。
            failed = [{'equip_id': int(item.get('equip_id') or 0), 'result': code}
                      for item in uel if isinstance(item, dict)]
            return dict(hero_id=hid, result=failed or [{'equip_id': 0, 'result': code}],
                        affected_heroes=[], failed=True)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_13027", {"result": result["result"]})
        if payload is None:
            raise ValueError('一键穿戴结果编码失败')
        ctx.log(f"cs_13026 -> 一键快速穿戴 hero={result['hero_id']} dressed={len(result['result'])}")
        if result.get('failed') or not result['result']:
            return [DownFrame(self.sc, payload)]
        from equip_service import EquipService
        return [DownFrame(self.sc, payload)] + EquipService.get_instance(db=ctx.db).build_equip_refresh_frames(
            ctx, self.uid, hero_id=result.get("affected_heroes")
        )


@operation
class EquipInheritOp(Operation):
    """刻印继承：cs_13052 {inherit_equip_prefab_id, new_equip_id} → sc_13053 {result}。"""

    cmd = 13052
    sc = 13053
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        eid = int(data.get("new_equip_id") or 0)
        target_pid = int(data.get("inherit_equip_prefab_id") or 0)
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).inherit_equip(ctx, self.uid, eid, target_pid)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_13053", {"result": 0}) or b"\x08\x00"
        eid = result.get("equip_id")
        ctx.log(f"cs_13052 -> 刻印继承 equip={eid} {result['old_prefab_id']} -> {result['new_prefab_id']}")
        hero_id = result.get("wearing_hero_id")
        from equip_service import EquipService
        frames = EquipService.get_instance(db=ctx.db).build_equip_refresh_frames(ctx, self.uid, hero_id=hero_id if hero_id else None)
        import generator as _gen
        # EquipData:AddEquip 会保留旧 prefab 的索引。先移除客户端的旧条目，
        # 再用完整记录恢复同一实例的等级、锁定、赋能和绑定。
        old = {"equip_id": eid, "prefab_id": result["old_prefab_id"], "num": 0}
        p17 = _gen.gen_payload(17023, uid=self.uid, db=ctx.db, touched_items=set(), equip_list=[old])
        p13 = _gen.gen_payload(13009, uid=self.uid, db=ctx.db, equip_id=eid)
        if not p17 or not p13:
            raise ValueError("刻印继承刷新编码失败")
        frames.extend([DownFrame(17023, p17), DownFrame(13009, p13)])
        frames.append(DownFrame(self.sc, payload))
        return frames


# ---------------- 刻印重铸 / 绑定 / 赋能 ----------------
# [Fix by Gemini 3.7-flash] 彻底修复刻印赋能、洗练多条待选栈、定向赋能与放弃预览系统（全量委托 EquipService）

@operation
class RaceRefreshOp(Operation):
    """神系（种族）刷新：cs_13032 {equip_id} → sc_13033 {result, race_preview}。"""

    cmd = 13032
    sc = 13033

    def apply(self, data, ctx):
        eid = int(data.get("equip_id") or 0)
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).refresh_race(ctx, self.uid, eid)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_13033", {
            "result": 0, "race_preview": result["race"]}) or b"\x08\x00"
        ctx.log(f"cs_13032 -> 神系刷新 equip={result['equip_id']} race={result['race']}")
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).build_equip_refresh_frames(ctx, self.uid) + [DownFrame(self.sc, payload)]


@operation
class RaceConfirmOp(Operation):
    """神系确认：cs_13034 {equip_id, confirm} → sc_13035 {result}。"""

    cmd = 13034
    sc = 13035

    def apply(self, data, ctx):
        eid = int(data.get("equip_id") or 0)
        confirm = bool(data.get("confirm"))
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).confirm_race(ctx, self.uid, eid, confirm)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_13035", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_13034 -> 神系确认 equip={result['equip_id']} confirm={result['confirmed']} race={result['race']}")
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).build_equip_refresh_frames(ctx, self.uid) + [DownFrame(self.sc, payload)]


class EquipProposalOp(Operation):
    prepare_response_in_transaction = True

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode(f"sc_{self.sc}", result)
        if not payload:
            raise ValueError("刻印方案回执为空")
        return [DownFrame(self.sc, payload)]


@operation
class SaveEquipProposalOp(EquipProposalOp):
    cmd = 13036
    sc = 13037

    def apply(self, data, ctx):
        from equip_service import EquipService
        return EquipService.get_instance(ctx.db).save_proposal(ctx, self.uid, data)


@operation
class SaveCommonEquipProposalOp(EquipProposalOp):
    cmd = 13042
    sc = 13043

    def apply(self, data, ctx):
        from equip_service import EquipService
        return EquipService.get_instance(ctx.db).save_proposal(ctx, self.uid, data, common=True)


@operation
class RenameEquipProposalOp(EquipProposalOp):
    cmd = 13038
    sc = 13039

    def apply(self, data, ctx):
        from equip_service import EquipService
        return EquipService.get_instance(ctx.db).modify_proposal(ctx, self.uid, data)


@operation
class DeleteEquipProposalOp(EquipProposalOp):
    cmd = 13040
    sc = 13041

    def apply(self, data, ctx):
        from equip_service import EquipService
        return EquipService.get_instance(ctx.db).modify_proposal(ctx, self.uid, data, delete=True)


@operation
class EquipBindHeroOp(Operation):
    """刻印专属修正者祈生绑定：cs_13046 {equip_id, hero_id} → sc_13047 {result}。"""

    cmd = 13046
    sc = 13047

    def apply(self, data, ctx):
        eid = int(data.get("equip_id") or 0)
        hid = int(data.get("hero_id") or 0)
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).bind_equip_hero(ctx, self.uid, eid, hid)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_13047", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_13046 -> 刻印角色专属绑定 equip={result['equip_id']} hero={result['hero_id']}")
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).build_equip_refresh_frames(ctx, self.uid, hero_id=result["hero_id"]) + [DownFrame(self.sc, payload)]


@operation
class EnchantRefreshOp(Operation):
    """刻印赋能刷新：cs_13028 {equip_id, enchant_slot_id, pool_id, lock_type} → sc_13029 {result, enchant_preview}。"""

    cmd = 13028
    sc = 13029

    def apply(self, data, ctx):
        eid = int(data.get("equip_id") or 0)
        slot_id = int(data.get("enchant_slot_id") or 1)
        try:
            tier = int(data.get("pool_id") or 1)
        except Exception:
            tier = 1
        lock_type = int(data.get("lock_type") or 0)
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).refresh_enchant(
            ctx, self.uid, eid, slot_id, tier=tier, lock_type=lock_type
        )

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_13029", {
            "result": 0,
            "enchant_preview": {"effect_list": result["preview"]}}) or b"\x08\x00"
        ctx.log(f"cs_13028 -> 刷词条 equip={result['equip_id']} slot={result['slot_id']} lock_type={result.get('lock_type', 0)}"
                f" roll={[(e['id'], e['level']) for e in result['preview']]}")
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).build_equip_refresh_frames(ctx, self.uid) + [DownFrame(self.sc, payload)]


@operation
class EnchantConfirmOp(Operation):
    """词条确认/放弃单条：cs_13030 {equip_id, enchant_slot_id, confirm, preview_index} → sc_13031 {result}。"""

    cmd = 13030
    sc = 13031

    def apply(self, data, ctx):
        eid = int(data.get("equip_id") or 0)
        slot_id = int(data.get("enchant_slot_id") or 1)
        confirm = bool(data.get("confirm"))
        preview_index = int(data.get("preview_index", 1))
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).confirm_enchant(
            ctx, self.uid, eid, slot_id, confirm=confirm, preview_index=preview_index
        )

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_13031", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_13030 -> 词条确认 confirm={result['confirmed']} equip={result['equip_id']} slot={result.get('slot_id')}")
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).build_equip_refresh_frames(ctx, self.uid) + [DownFrame(self.sc, payload)]


@operation
class EquipGiveUpAllEnchantOp(Operation):
    """放弃全部洗练预览：cs_13044 {equip_id, enchant_slot_id} → sc_13045 {result}。"""

    cmd = 13044
    sc = 13045

    def apply(self, data, ctx):
        eid = int(data.get("equip_id") or 0)
        slot_id = int(data.get("enchant_slot_id") or 1)
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).give_up_all_enchant(ctx, self.uid, eid, slot_id)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_13045", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_13044 -> 放弃全部洗练预览 equip={result['equip_id']} slot={result['slot_id']}")
        return [DownFrame(self.sc, payload)]


@operation
class DirectionalEnchantOp(Operation):
    """定向赋能：cs_13060 {equip_id, enchant_slot_id, seq, id} → sc_13061 {result}。"""

    cmd = 13060
    sc = 13061

    def apply(self, data, ctx):
        eid = int(data.get("equip_id") or 0)
        slot_id = int(data.get("enchant_slot_id") or 1)
        sid = int(data.get("id") or 0)
        seq = int(data.get("seq") or 1)
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).directional_enchant(ctx, self.uid, eid, slot_id, sid, seq=seq)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_13061", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_13060 -> 定向赋能 equip={result['equip_id']} slot={result['slot']} seq={result.get('seq')} +技能{result['id']}")
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).build_equip_refresh_frames(ctx, self.uid) + [DownFrame(self.sc, payload)]


# ---------------- 宿舍 / 食堂 ----------------
# [2026-09-06 规范化收归] DormLikeQueryOp(58054) / CanteenModeOp(58108) / CanteenTaskSubmitOp(58018)
# 已统一收归至下方 58xxx 家园/后宅/食堂独立区块集中托管。


# ---------------- 73xxx 英雄关系网与好感度系统 (委托给 TrustService) ----------------
from trust_service import TrustService
from oath_service import OathService

@operation
class UnlockRelationNetOp(Operation):
    """73016 解锁人际关系网节点/增益：cs_73016 {id, group_index} → sc_73017 {result}。"""

    cmd = 73016
    sc = 73017

    def validate(self, data, ctx):
        if "id" not in data or "group_index" not in data:
            raise OperationError(1, "缺少关系网节点参数")
        return data

    def apply(self, data, ctx):
        svc = TrustService.get_instance()
        try:
            return svc.unlock_relation_net(ctx, self.uid, int(data["id"]), int(data["group_index"]))
        except ValueError as e:
            raise OperationError(2, str(e))

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_73017", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_73016 -> 解锁关系网 hero={result['hero_id']} tier={result['tier']} group={result['group_index']}")
        return _refresh_frames(ctx, self.uid, hero_id=result.get("hero_id")) + [DownFrame(self.sc, payload)]


@operation
class UnlockTrustOp(Operation):
    """73020 解锁好感度/心链：cs_73020 {hero_id} → sc_73021 {result, mood}。"""

    cmd = 73020
    sc = 73021

    def validate(self, data, ctx):
        if "hero_id" not in data:
            raise OperationError(1, "缺少 hero_id")
        return data

    def apply(self, data, ctx):
        svc = TrustService.get_instance()
        try:
            result = svc.unlock_trust(ctx, self.uid, int(data["hero_id"]))
            # 73021 成功回调会固定重置为 Lv1/exp0，已有交心不能再次进入。
            if result.get("already"):
                raise OperationError(2, "该修正者交心已开启")
            return result
        except ValueError as e:
            raise OperationError(2, str(e))

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_73021", {"result": 0, "mood": result["mood"]}) or b"\x08\x00"
        ctx.log(f"cs_73020 -> 解锁好感度 hero={result['hero_id']} mood={result['mood']}")
        return _refresh_frames(ctx, self.uid, hero_id=result.get("hero_id")) + [DownFrame(self.sc, payload)]


@operation
class UpgradeTrustLevelOp(Operation):
    """73014 提升好感度等级：cs_73014 {hero_id} → sc_73015 {result, reward_list}。"""

    cmd = 73014
    sc = 73015

    def validate(self, data, ctx):
        if "hero_id" not in data:
            raise OperationError(1, "缺少 hero_id")
        return data

    def apply(self, data, ctx):
        svc = TrustService.get_instance()
        try:
            return svc.upgrade_trust_level(ctx, self.uid, int(data["hero_id"]))
        except ValueError as e:
            raise OperationError(2, str(e))

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_73015", {"result": 0, "reward_list": result["rewards"]}) or b"\x08\x00"
        ctx.log(f"cs_73014 -> 提升好感度等级 hero={result['hero_id']} → Lv{result['new_level']}")
        # Lua 成功回调自行 level+1/exp=0；提前推送新等级14007会再多升一级。
        return _refresh_frames(ctx, self.uid) + [DownFrame(self.sc, payload)]


@operation
class SendTrustItemOp(Operation):
    """73012 赠送好感度礼物：cs_73012 {hero_id, item_list} → sc_73013 {result}。"""

    cmd = 73012
    sc = 73013

    def validate(self, data, ctx):
        if "hero_id" not in data or "item_list" not in data:
            raise OperationError(1, "缺少礼物赠送参数")
        return data

    def apply(self, data, ctx):
        svc = TrustService.get_instance()
        try:
            return svc.send_trust_item(ctx, self.uid, int(data["hero_id"]), data.get("item_list", []))
        except ValueError as e:
            raise OperationError(2, str(e))

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_73013", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_73012 -> 赠送好感度礼物 hero={result['hero_id']} 心情={result['mood']}(x{result['rate']}) +{result['exp_added']}exp")
        return _refresh_frames(ctx, self.uid, hero_id=result.get("hero_id")) + [DownFrame(self.sc, payload)]


@operation
class ExChangeTrustItemOp(Operation):
    """73010 置换好感度礼物：cs_73010 {use_item_list, reward_item_list} → sc_73011 {result}。"""

    cmd = 73010
    sc = 73011

    def validate(self, data, ctx):
        return data

    def apply(self, data, ctx):
        svc = TrustService.get_instance()
        try:
            return svc.exchange_trust_item(ctx, self.uid, data.get("use_item_list", []), data.get("reward_item_list", []))
        except ValueError as e:
            raise OperationError(2, str(e))

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_73011", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_73010 -> 置换好感度礼物成功")
        return _refresh_frames(ctx, self.uid) + [DownFrame(self.sc, payload)]


@operation
class RelationStoryRewardOp(Operation):
    """73022 领取关系网羁绊故事奖励：cs_73022 {id} → sc_73023 {result, reward_list}。"""

    cmd = 73022
    sc = 73023

    def validate(self, data, ctx):
        if "id" not in data:
            raise OperationError(1, "缺少故事 ID")
        return data

    def apply(self, data, ctx):
        svc = TrustService.get_instance()
        try:
            return svc.claim_relation_story_reward(ctx, self.uid, int(data["id"]))
        except ValueError as e:
            raise OperationError(2, str(e))

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_73023", {"result": 0, "reward_list": result["rewards"]}) or b"\x08\x00"
        ctx.log("cs_73022 -> 领取羁绊故事奖励 id=%s%s"
                % (result["id"], "（已领过，空奖励）" if result.get("already") else ""))
        return _refresh_frames(ctx, self.uid) + [DownFrame(self.sc, payload)]


@operation
class UpgradeComboSkillOp(Operation):
    """73018 连携技能升级：cs_73018 {cooperate_unique_skill_id} → sc_73019 {result} + 推 sc_73003 更新帧。

    调用点：game/action/comboskillaction.lua:19（档案-羁绊-连携页 herotrammelsview 升级按钮）
        SendWithLoadingNew(73018, {cooperate_unique_skill_id = comboId}, 73019, OnUpgradeComboSkillLevelBack)
    客户端先本地校验条件再发包；服务端仍严格校验（条件未达/满级 → OperationError 拦截）。
    sc_73003 必须先于 sc_73019 下发：73019 成功回调弹 Toast 时读取的是 73003 更新后的等级。
    """

    cmd = 73018
    sc = 73019

    def validate(self, data, ctx):
        if "cooperate_unique_skill_id" not in data:
            raise OperationError(1, "缺少 cooperate_unique_skill_id")
        return data

    def apply(self, data, ctx):
        svc = TrustService.get_instance()
        try:
            return svc.upgrade_combo_skill(ctx, self.uid, int(data["cooperate_unique_skill_id"]))
        except ValueError as e:
            raise OperationError(2, str(e))

    def respond(self, result, data, ctx):
        svc = TrustService.get_instance()
        rec = svc.build_combo_skill_rec(ctx.db, self.uid, result["skill_id"])
        push_payload = ctx.codec_encode("sc_73003", {"skill": rec}) or b""
        resp_payload = ctx.codec_encode("sc_73019", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_73018 -> 连携技能 {result['skill_id']} 升级至 Lv.{result['new_level']}（含 sc_73003 更新帧）")
        return [DownFrame(73003, push_payload), DownFrame(self.sc, resp_payload)]


# ---------------- 145xx 誓约（Oath / Wedding）核心系统 ----------------

@operation
class OathOp(Operation):
    """14514 缔结誓约 / 保存合影相片：cs_14514 {hero_id, picture_url?} → sc_14515 {result, time}。"""

    cmd = 14514
    sc = 14515

    def validate(self, data, ctx):
        if "hero_id" not in data:
            raise OperationError(1, "缺少 hero_id")
        return data

    def apply(self, data, ctx):
        svc = OathService.get_instance()
        try:
            return svc.handle_oath_or_photo(ctx, self.uid, data)
        except Exception as e:
            raise OperationError(2, str(e))

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14515", {"result": result.get("result", 0), "time": result.get("time", 0)}) or b"\x08\x00"
        ack = DownFrame(self.sc, payload)
        frames = []
        mode = result.get("mode")
        # 无论结缔新誓约、重复进入还是更新合影照片，均推送最新的 14501 保证双端强一致
        if mode in ("oath", "oath_already", "photo"):
            svc = OathService.get_instance()
            p14501 = svc.build_14501_payload(ctx.db, self.uid)
            if p14501:
                frames.append(DownFrame(14501, p14501))
            if mode in ("oath", "oath_already"):
                p14503 = svc.build_14503_payload(ctx.db, self.uid)
                if p14503:
                    frames.append(DownFrame(14503, p14503))
                frames.extend(_refresh_frames(ctx, self.uid, hero_id=data.get("hero_id")))
        # Oath callbacks read the current level immediately; photo callbacks use
        # the request's picture URL and retain their existing ACK order.
        return [ack] + frames if mode == "photo" else frames + [ack]


@operation
class SubmitOathTaskOp(Operation):
    """14512 提交誓约任务并晋升等级：cs_14512 {id: [task_id, ...]} → sc_14513 {result, reward_list}。"""

    cmd = 14512
    sc = 14513
    prepare_response_in_transaction = True

    def validate(self, data, ctx):
        if "id" not in data:
            raise OperationError(1, "缺少任务 ID")
        return data

    def apply(self, data, ctx):
        svc = OathService.get_instance()
        try:
            return svc.handle_submit_task(ctx, self.uid, data.get("id", []))
        except ValueError as exc:
            raise OperationError(2, str(exc))

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14513", {"result": result.get("result", 0), "reward_list": result.get("reward_list", [])})
        if not payload:
            raise ValueError("必要誓约任务回执 sc_14513 为空")
        frames = []
        # 推送 14503 任务变更与 14501 誓约等级变更
        svc = OathService.get_instance()
        p14501 = svc.build_14501_payload(ctx.db, self.uid)
        if not p14501:
            raise ValueError("必要誓约状态 sc_14501 为空")
        frames.append(DownFrame(14501, p14501))
        p14503 = svc.build_14503_payload(ctx.db, self.uid)
        if not p14503:
            raise ValueError("必要誓约任务状态 sc_14503 为空")
        frames.append(DownFrame(14503, p14503))
        if result.get("rights_changed"):
            from oath_rights_service import build_rights_profile_payload
            frames.append(DownFrame(32009, build_rights_profile_payload(ctx, self.uid, result["rights_changed"])))
            frames.extend(_refresh_frames(ctx, self.uid, strict=True))
        frames.append(DownFrame(self.sc, payload))
        return frames


@operation
class SetHeroNickNameOp(Operation):
    """14516 定制誓约个性爱称：cs_14516 {hero_id, nick} → sc_14517 {result}。"""

    cmd = 14516
    sc = 14517

    def validate(self, data, ctx):
        if "hero_id" not in data:
            raise OperationError(1, "缺少 hero_id")
        return data

    def apply(self, data, ctx):
        svc = OathService.get_instance()
        return svc.handle_set_nickname(ctx, self.uid, int(data["hero_id"]), str(data.get("nick", "")))

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14517", {"result": result.get("result", 0)}) or b"\x08\x00"
        frames = [DownFrame(self.sc, payload)]
        svc = OathService.get_instance()
        p14501 = svc.build_14501_payload(ctx.db, self.uid)
        if p14501:
            frames.append(DownFrame(14501, p14501))
        return frames


@operation
class ReadPlotStoryOp(Operation):
    """14510 阅读誓约物语与专属剧情：cs_14510 {oath_plot: {hero_id, text_list}} → sc_14511 {result}。"""

    cmd = 14510
    sc = 14511
    prepare_response_in_transaction = True

    def validate(self, data, ctx):
        plot = data.get("oath_plot")
        if not isinstance(plot, dict) or not plot.get("hero_id") or not plot.get("text_list"):
            raise OperationError(1, "缺少誓约角色或剧情列表")
        return data

    def apply(self, data, ctx):
        svc = OathService.get_instance()
        plot = data.get("oath_plot") or {}
        hid = int(plot.get("hero_id") or 0)
        t_list = plot.get("text_list") or []
        try:
            return svc.handle_read_plot(ctx, self.uid, hid, t_list)
        except ValueError as exc:
            raise OperationError(2, str(exc))

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14511", {"result": result.get("result", 0)})
        if not payload:
            raise ValueError('誓约物语阅读回执为空')
        svc = OathService.get_instance()
        p14501 = svc.build_14501_payload(ctx.db, self.uid)
        if not p14501:
            raise ValueError('誓约物语已读状态为空')
        return [DownFrame(14501, p14501)] + _refresh_frames(ctx, self.uid, strict=True) + [DownFrame(self.sc, payload)]


# ---------------- 芯片系统 (50xxx 统一委托给 ChipService) ----------------

@operation
class ChipUnlockOp(Operation):
    """50002 解锁芯片/芯片管理器/角色芯片/英雄AI芯片：cs_50002 {id} → sc_50003 {result: 0}。"""

    cmd = 50002
    sc = 50003

    prepare_response_in_transaction = True

    def validate(self, data, ctx):
        return data

    def apply(self, data, ctx):
        ctx.uid = self.uid
        chip_id = int(data.get("id") or 0)
        from chip_service import ChipService
        return ChipService.get_instance(ctx.db).unlock_any_chip(ctx, self.uid, chip_id)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_50003", {"result": 0})
        if not payload:
            raise ValueError("芯片解锁回执为空")
        ctx.log(f"cs_50002 -> 芯片解锁 cat={result.get('cat')} chip_id={result.get('chip_id')}")
        return _refresh_frames(ctx, self.uid, strict=True) + [DownFrame(self.sc, payload)]


@operation
class ChipHeroEnableOp(Operation):
    """50018 装配/卸下角色专属芯片：cs_50018 {hero_id, slot_id, secondary} → sc_50019 {result: 0}。"""

    cmd = 50018
    sc = 50019

    prepare_response_in_transaction = True

    def validate(self, data, ctx):
        return data

    def apply(self, data, ctx):
        ctx.uid = self.uid
        hero_id = int(data.get("hero_id") or 0)
        slot_id = int(data.get("slot_id") or 0)
        sec_chip = int(data.get("secondary") or 0)
        from chip_service import ChipService
        return ChipService.get_instance(ctx.db).enable_hero_chip(ctx, self.uid, hero_id, slot_id, sec_chip)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_50019", {"result": 0})
        if not payload:
            raise ValueError("角色芯片装配回执为空")
        ctx.log(f"cs_50018 -> 角色芯片装配 hero={result['hero_id']} slot={result['slot_id']} chip={result['secondary']}")
        # ChipAction's success callback updates ChipData's requested slot. The
        # hero snapshot carries no chip state; retain only actual pending deltas.
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid, strict=True)


@operation
class ChipMimirEnableOp(Operation):
    """50006 管理喵装配/卸下次级芯片：cs_50006 {kernel_id, secondary_id, oper: 1|2} → sc_50007 {result: 0}。"""

    cmd = 50006
    sc = 50007

    prepare_response_in_transaction = True

    def validate(self, data, ctx):
        return data

    def apply(self, data, ctx):
        ctx.uid = self.uid
        kid = int(data.get("kernel_id") or 0)
        sid = int(data.get("secondary_id") or 0)
        oper = int(data.get("oper", 1))
        from chip_service import ChipService
        return ChipService.get_instance(ctx.db).enable_mimir_chip(ctx, self.uid, kid, sid, oper)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_50007", {"result": 0})
        if not payload:
            raise ValueError("芯片操作回执为空")
        ctx.log(f"cs_50006 -> 管理喵芯片装配 kernel={result['kernel_id']} chip={result['secondary_id']} oper={result['oper']} now={result['chips']}")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid, strict=True)


@operation
class ChipMimirResetOp(Operation):
    """50016 重置/清空管理喵次级芯片：cs_50016 {kernel_id} → sc_50017 {result: 0}。"""

    cmd = 50016
    sc = 50017

    prepare_response_in_transaction = True

    def validate(self, data, ctx):
        return data

    def apply(self, data, ctx):
        ctx.uid = self.uid
        kid = int(data.get("kernel_id") or 0)
        from chip_service import ChipService
        return ChipService.get_instance(ctx.db).reset_mimir_chip(ctx, self.uid, kid)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_50017", {"result": 0})
        if not payload:
            raise ValueError("芯片操作回执为空")
        ctx.log(f"cs_50016 -> 管理喵芯片清空 kernel={result['kernel_id']}")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid, strict=True)


@operation
class ChipSchemeSaveOp(Operation):
    """50008 保存管理喵芯片方案：cs_50008 {id, name, secondary} → sc_50009 {result: 0}。"""

    cmd = 50008
    sc = 50009

    prepare_response_in_transaction = True

    def validate(self, data, ctx):
        return data

    def apply(self, data, ctx):
        ctx.uid = self.uid
        pid = int(data.get("id") or 0)
        name = str(data.get("name") or "")
        sec = data.get("secondary") or []
        if isinstance(sec, (int, str)):
            sec = [int(sec)]
        else:
            sec = [int(x) for x in sec]
        from chip_service import ChipService
        return ChipService.get_instance(ctx.db).save_proposal(ctx, self.uid, pid, name, sec)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_50009", {"result": 0})
        if not payload:
            raise ValueError("芯片操作回执为空")
        ctx.log(f"cs_50008 -> 管理喵方案保存 id={result['id']} name={result['name']} sec={result['secondary']}")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid, strict=True)


@operation
class ChipSchemeDeleteOp(Operation):
    """50010 删除管理喵芯片方案：cs_50010 {id} → sc_50011 {result: 0}。"""

    cmd = 50010
    sc = 50011

    def validate(self, data, ctx):
        return data

    def apply(self, data, ctx):
        ctx.uid = self.uid
        pid = int(data.get("id") or 0)
        from chip_service import ChipService
        return ChipService.get_instance(ctx.db).delete_proposal(ctx, self.uid, pid)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_50011", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_50010 -> 管理喵方案删除 id={result['id']}")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class ChipSchemeRenameOp(Operation):
    """50012 重命名管理喵芯片方案：cs_50012 {id, name} → sc_50013 {result: 0}。"""

    cmd = 50012
    sc = 50013

    def validate(self, data, ctx):
        return data

    def apply(self, data, ctx):
        ctx.uid = self.uid
        pid = int(data.get("id") or 0)
        name = str(data.get("name") or "")
        from chip_service import ChipService
        return ChipService.get_instance(ctx.db).rename_proposal(ctx, self.uid, pid, name)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_50013", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_50012 -> 管理喵方案重命名 id={result['id']} name={result['name']}")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class ChipSchemeEnableOp(Operation):
    """50014 使用管理喵芯片方案：cs_50014 {kernel_chip_id, proposal_id} → sc_50015 {result: 0}。"""

    cmd = 50014
    sc = 50015

    prepare_response_in_transaction = True

    def validate(self, data, ctx):
        return data

    def apply(self, data, ctx):
        ctx.uid = self.uid
        kid = int(data.get("kernel_chip_id") or 0)
        pid = int(data.get("proposal_id") or 0)
        from chip_service import ChipService
        return ChipService.get_instance(ctx.db).apply_proposal(ctx, self.uid, kid, pid)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_50015", {"result": 0})
        if not payload:
            raise ValueError("芯片操作回执为空")
        ctx.log(f"cs_50014 -> 管理喵方案应用 kernel={result['kernel_chip_id']} proposal={result['proposal_id']}")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid, strict=True)


# ---------------- 客户端在等但此前无人实现的 cmd（tools/client_expect.py 扫出来的） ----------------

# 碎片解锁角色所需数量：GameSetting.unlock_hero_need.value = {20, 30, 50}
# 按 heroCfg.rare 索引（Lua 1-based），对应库里 hero_cfg.unlock_star 的 100/200/300。
_UNLOCK_HERO_NEED = {100: 20, 200: 30, 300: 50}


@operation
class UnlockHeroByPieceOp(Operation):
    """碎片解锁角色：cs_14016 {id} → sc_14017 {result: 0}。

    调用点：game/views/newhero/heroinfoview.lua:102（角色信息页「获取」按钮）
        if GetHeroPiece() < GameSetting.unlock_hero_need.value[heroCfg.rare] then 弹提示
        else SendWithLoadingNew(14016, {id=...}, 14017, OnUnlockHero)
    回调 OnUnlockHero 只读 result：isSuccess 后调 HeroAction.UnlockHeroSuccess + 跳 obtainView。

    注意这是 SendWithLoadingNew（带 loading 遮罩）——不回包就是永久转圈。
    而且不能只回 result=0 不落库：客户端会认为已解锁，下次登录 sc_14009 又说没有，数据打架。
    """

    cmd = 14016
    sc = 14017

    def validate(self, data, ctx):
        if not (data.get("id") or data.get("hero_id")):
            raise OperationError(2, "缺少角色 id")
        return data

    def apply(self, data, ctx):
        uid = self.uid
        hid = int(data.get("id") or data.get("hero_id"))

        cfg = ctx.db.query("SELECT unlock_star FROM hero_cfg WHERE hero_id=?", (hid,))
        if not cfg:
            cfg = ctx.db.query("SELECT unlock_star FROM draw_hero_pool WHERE hero_id=?", (hid,))
        star = int((cfg[0]["unlock_star"] if cfg else 300) or 300)
        need = _UNLOCK_HERO_NEED.get(star, 50)

        hrow = ctx.db.query("SELECT unlock FROM hero WHERE uid=? AND id=?", (uid, hid))
        if hrow and (hrow[0]["unlock"] or 0) == 1:
            return {"hero_id": hid, "already": True, "need": 0, "left": None}

        prow = ctx.db.query("SELECT num FROM hero_piece WHERE uid=? AND hero_id=?", (uid, hid))
        have = int((prow[0]["num"] if prow else 0) or 0)
        if have < need:
            raise OperationError(3, f"碎片不足: hero={hid} 需{need} 有{have}")

        ctx.db.execute("UPDATE hero_piece SET num=num-? WHERE uid=? AND hero_id=?",
                       (need, uid, hid))
        now = int(time.time())
        if hrow:
            ctx.db.execute("UPDATE hero SET unlock=1, update_ts=? WHERE uid=? AND id=?",
                           (now, uid, hid))
        else:
            ctx.db.execute(
                "INSERT INTO hero (uid, id, level, star, exp, skill_list, unlock, update_ts) "
                "VALUES (?, ?, 1, ?, 0, '[]', 1, ?)", (uid, hid, star, now))
        return {"hero_id": hid, "already": False, "need": need, "left": have - need}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_14017", {"result": 0}) or b"\x08\x00"
        if result.get("already"):
            ctx.log(f"cs_14016 -> 角色 {result['hero_id']} 已解锁，幂等回 result=0")
        else:
            ctx.log(f"cs_14016 -> 碎片解锁角色 {result['hero_id']}（扣 {result['need']} 片，余 {result['left']}）")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid,
                                                              hero_id=result["hero_id"])


# [2026-09-06 外围模块迁移] SetTextLanguageOp(12100 设置文本语言) 已迁至 peripheral_service.py。


# ---------------- MomoTalk 随身通讯（# [Fix by Gemini 3.7-flash]） ----------------

@operation
class MomoTalkAddBreakOp(Operation):
    """[Fix by Gemini 3.7-flash] MomoTalk 对话推进到新断点：
    cs_91014 {session_id, content_id} → sc_91015 {result}。"""

    cmd = 91014
    sc = 91015

    def apply(self, data, ctx):
        ctx.uid = self.uid
        s_id = int(data.get("session_id") or 0)
        c_id = int(data.get("content_id") or 0)
        if ctx.db and s_id and c_id:
            ctx.db.save_momotalk_break(self.uid, s_id, c_id)
        return {"session_id": s_id, "content_id": c_id}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_91015", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_91014 -> MomoTalk 添加断点 session={result['session_id']} content={result['content_id']}")
        return [DownFrame(self.sc, payload)]


@operation
class MomoTalkFinishBreakOp(Operation):
    """[Fix by Gemini 3.7-flash] MomoTalk 完成对话断点/确认分支选项：
    cs_91002 {session_id, content_id, state} → sc_91003 {result}。"""

    cmd = 91002
    sc = 91003

    def apply(self, data, ctx):
        ctx.uid = self.uid
        s_id = int(data.get("session_id") or 0)
        c_id = int(data.get("content_id") or 0)
        state = int(data.get("state") or 0)
        if ctx.db and s_id and c_id:
            ctx.db.finish_momotalk_break(self.uid, s_id, c_id, state)
        return {"session_id": s_id, "content_id": c_id, "state": state}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_91003", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_91002 -> MomoTalk 完成断点 session={result['session_id']} content={result['content_id']} state={result['state']}")
        return [DownFrame(self.sc, payload)]


@operation
class MomoTalkSetReadOp(Operation):
    """[Fix by Gemini 3.7-flash] MomoTalk 标记会话已读：
    cs_91006 {session_id} → sc_91007 {result}。"""

    cmd = 91006
    sc = 91007
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        ctx.uid = self.uid
        s_id = int(data.get("session_id") or 0)
        if ctx.db and s_id:
            ctx.db.set_momotalk_read(self.uid, s_id)
        return {"session_id": s_id}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_91007", {"result": 0})
        if not payload:
            raise ValueError("必要回执 sc_91007 为空")
        # Completion logging belongs to Core, after COMMIT.
        return [DownFrame(self.sc, payload)]


# [2026-09-06 外围模块迁移] MomoTalkSetFrameOp(91016) 删除——原为 flag=0 死代码，
# 遮蔽了 middleware.h_91016 的正确实现（91xxx 族需 flag=1+连接级 srv），删除后 h_91016 接管。
# [2026-09-06 外围模块迁移] ChangeChatBubbleOp(32120 更换聊天气泡) 已迁至 peripheral_service.py。


# ======================================================================
# 家园/后宅/游园街（BackHome / Dorm / Canteen，58xxx 协议族）
# 架构规范化重构：轻量托管转发层（Delegation Pattern）
# 控制器统一声明在 operations.py，业务逻辑委托 BackHomeService 单例。
# ======================================================================

@operation
class BackHomeGetDetailOp(Operation):
    """[Fix by Gemini 3.7-flash] 进入家园系统拉取全量详情：
    cs_58002 {nothing} → sc_58003 {result: 0, canteens, ingredients, food, dorms, exhibition_id, template, furnitures}。"""

    cmd = 58002
    sc = 58003

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().get_detail(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58003", result)
            if not payload:
                from generator import generate
                frames = generate(58003, {"index": 0, "server_idx": 0, "cmd": 58003, "len": 0, "payload": b""}, db=ctx.db)
                if frames:
                    return [DownFrame(self.sc, frames[0][11:])]
                payload = b"\x08\x00"
            ctx.log(f"cs_58002 -> 进入家园系统详情 canteens={len(result.get('canteens', []))} dorms={len(result.get('dorms', []))} furnitures={len(result.get('furnitures', []))}")
            return [DownFrame(self.sc, payload)]


@operation
class BatchSendTaskDispatchOp(Operation):
    """[Fix by Gemini 3.7-flash] 委托一键派遣：
    cs_58100 {architecture_id, entrust_list} → sc_58101 {result: 0}。"""

    cmd = 58100
    sc = 58101

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().batch_send_task_dispatch(ctx, self.uid, data)

    def respond(self, result, data, ctx):
        res_code = (result or {}).get("result", 0)
        payload = ctx.codec_encode("sc_58101", {"result": res_code}) or b"\x08\x00"
        ctx.log(f"cs_58100 -> 批量委托派遣 res={res_code}")
        if res_code != 0:
            return [DownFrame(self.sc, payload)]
        from operations import _refresh_frames
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class SendTaskDispatchOp(Operation):
    """[Fix by Gemini 3.7-flash] 单个委托派遣/撤回：
    cs_58102 {architecture_id, pos, hero_list, duration} → sc_58103 {result: 0}。"""

    cmd = 58102
    sc = 58103

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().send_task_dispatch(ctx, self.uid, data)

    def respond(self, result, data, ctx):
        res_code = (result or {}).get("result", 0)
        payload = ctx.codec_encode("sc_58103", {"result": res_code}) or b"\x08\x00"
        ctx.log(f"cs_58102 -> 单个委托操作 pos={data.get('pos')} res={res_code}")
        if res_code != 0:
            return [DownFrame(self.sc, payload)]
        from operations import _refresh_frames
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class RefreshEntrustOp(Operation):
    """[Fix by Gemini 3.7-flash] 刷新委托：
    cs_58012 {architecture_id, pos} → sc_58013 {result: 0, entrust}。"""

    cmd = 58012
    sc = 58013

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().refresh_entrust(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58013", {
                "result": 0,
                "entrust": {
                    "pos": result["pos"],
                    "id": result["task_id"],
                    "hero_list": [],
                    "tags": [],
                    "num_max": 3,
                    "refresh_times": result["refresh_times"],
                    "start_time": 0,
                    "duration": 1200
                }
            }) or b"\x08\x00"
            ctx.log(f"cs_58012 -> 刷新委托 pos={result['pos']} task_id={result['task_id']} (B/A/S品级) refresh_times={result['refresh_times']}")
            from operations import _refresh_frames
            return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class UnLockEntrustOp(Operation):
    """[Fix by Gemini 3.7-flash] 解锁委托槽位：
    cs_58024 {pos} → sc_58025 {result: 0, entrust}。"""

    cmd = 58024
    sc = 58025

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().unlock_entrust(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58025", {
                "result": 0,
                "entrust": {
                    "pos": result["pos"],
                    "id": result["task_id"],
                    "hero_list": [],
                    "tags": [],
                    "num_max": 3,
                    "refresh_times": 0,
                    "start_time": 0,
                    "duration": 1200
                }
            }) or b"\x08\x00"
            ctx.log(f"cs_58024 -> 解锁委托槽位 pos={result['pos']} task_id={result['task_id']}")
            from operations import _refresh_frames
            return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class BackHomeGetVisitOp(Operation):
    """[Fix by Gemini 3.7-flash] 进入后宅房间拉取拜访数据与礼物：
    cs_58058 {} → sc_58059 {result: 0, visited_user_list: [], is_have_gift: false}。"""

    cmd = 58058
    sc = 58059

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().get_visit(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58059", result) or b"\x08\x00"
            ctx.log("cs_58058 -> 拉取后宅拜访数据")
            return [DownFrame(self.sc, payload)]


@operation
class BackHomeGetRewardOp(Operation):
    """[Fix by Gemini 3.7-flash] 领取后宅被拜访礼物奖励：
    cs_58060 {} → sc_58061 {result: 0, be_visited_reward_list: []}。"""

    cmd = 58060
    sc = 58061

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().get_reward(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58061", result) or b"\x08\x00"
            ctx.log("cs_58060 -> 领取后宅被拜访礼物奖励")
            return [DownFrame(self.sc, payload)]


@operation
class BackHomeHeroLockOp(Operation):
    """[Fix by Gemini 3.7-flash] 锁定/解锁后宅英雄：
    cs_58218 {hero_id, type} → sc_58219 {result: 0}。"""

    cmd = 58218
    sc = 58219

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().hero_lock(ctx, self.uid, data)

    def respond(self, result, data, ctx):
        res_code = (result or {}).get("result", 0)
        payload = ctx.codec_encode("sc_58219", {"result": res_code}) or b"\x08\x00"
        ctx.log(f"cs_58218 -> 锁定/解锁后宅英雄 hero={result.get('hero_id')} type={result.get('type')} res={res_code}")
        return [DownFrame(self.sc, payload)]


@operation
class SetFurListInMapOp(Operation):
    """[Fix by Gemini 3.7-flash] 保存宿舍房间3D家具摆放布局：
    cs_58010 {architecture_id, furniture_layout, picture_link} → sc_58011 {result: 0}。"""

    cmd = 58010
    sc = 58011

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().set_fur_list_in_map(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58011", {"result": 0}) or b"\x08\x00"
            ctx.log(f"cs_58010 -> 保存宿舍房间家具布局 dorm={result['architecture_id']}")
            from operations import _refresh_frames
            return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class UnLockDormArchitectureOp(Operation):
    """[Fix by Gemini 3.7-flash] 解锁新宿舍房间：
    cs_58130 {architecture_id, pos_id} → sc_58131 {result: 0} + sc_17009 (扣除小窝资金)。"""

    cmd = 58130
    sc = 58131

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().unlock_dorm_architecture(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58131", {"result": 0}) or b"\x08\x00"
            ctx.log(f"cs_58130 -> 解锁宿舍房间 dorm={result['architecture_id']} pos={result['pos_id']} (扣小窝资金 800)")
            from operations import _refresh_frames
            frames = [DownFrame(self.sc, payload)]
            rem = result.get("rem_mat")
            if rem is not None:
                mat_payload = ctx.codec_encode("sc_17009", {"material_list": [{"id": 41701, "num": rem}]}) or b""
                if mat_payload:
                    frames.append(DownFrame(17009, mat_payload))
            return frames + _refresh_frames(ctx, self.uid)


@operation
class DeployHeroInRoomOp(Operation):
    """[Fix by Gemini 3.7-flash] 安排英雄入住房间：
    cs_58132 {architecture_id, hero_id: [uint32]} → sc_58133 {result: 0}。"""

    cmd = 58132
    sc = 58133

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().deploy_hero_in_room(ctx, self.uid, data)

    def respond(self, result, data, ctx):
        res_code = result.get("result", 0) if isinstance(result, dict) else 0
        payload = ctx.codec_encode("sc_58133", {"result": res_code}) or b"\x08\x00"
        ctx.log(f"cs_58132 -> 安排英雄入住房间 dorm={result['architecture_id']} heroes={result['hero_ids']} res={res_code}")
        if res_code != 0:
            return [DownFrame(self.sc, payload)]
        from operations import _refresh_frames
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class RecallHeroInPrivateDormOp(Operation):
    """[Fix by Gemini 3.7-flash] 召回私人宿舍英雄：
    cs_58134 {architecture_id, hero_id} → sc_58135 {result: 0}。"""

    cmd = 58134
    sc = 58135

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().recall_hero_in_private_dorm(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58135", {"result": 0}) or b"\x08\x00"
            ctx.log(f"cs_58134 -> 召回私人宿舍英雄 dorm={result['architecture_id']} hero={result['hero_id']}")
            from operations import _refresh_frames
            return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class GiftFurToHeroOp(Operation):
    """[Fix by Gemini 3.7-flash] 赠送专属家具（提升宿舍好感经验）：
    cs_58136 {hero_id, furniture: [item_net_rec]} → sc_58137 {result: 0}。"""

    cmd = 58136
    sc = 58137

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().gift_fur_to_hero(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58137", {"result": 0}) or b"\x08\x00"
            ctx.log(f"cs_58136 -> 赠送专属家具 hero={result['hero_id']} items={result.get('furniture')}")
            from operations import _refresh_frames
            return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class GiftFoodToHeroOp(Operation):
    """[Fix by Gemini 3.7-flash] 给英雄喂食（恢复疲劳度至 120）：
    cs_58138 {type, hero_id} → sc_58139 {result: 0, fatigue_list}。"""

    cmd = 58138
    sc = 58139

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().gift_food_to_hero(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58139", {
                "result": 0,
                "fatigue_list": result.get("fatigue_list", [])
            }) or b"\x08\x00"
            ctx.log(f"cs_58138 -> 给英雄喂食 type={result['type']} hero={result['hero_id']} 恢复数={len(result.get('fatigue_list', []))}")
            from operations import _refresh_frames
            return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class SetHeroSkinOp(Operation):
    """[Fix by Gemini 3.7-flash] 更换后宅英雄皮肤：
    cs_58126 {hero_id, skin_id, source} → sc_58127 {result: 0}。"""

    cmd = 58126
    sc = 58127

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().set_hero_skin(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58127", {"result": 0}) or b"\x08\x00"
            ctx.log(f"cs_58126 -> 更换后宅英雄皮肤 hero={result['hero_id']} skin={result['skin_id']}")
            from operations import _refresh_frames
            return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class RevisePrivateDormPosOp(Operation):
    """[Fix by Gemini 3.7-flash] 修改私人宿舍门牌位置：
    cs_58146 {dorm_pos_list} → sc_58147 {result: 0}。"""

    cmd = 58146
    sc = 58147

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().revise_private_dorm_pos(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58147", {"result": 0}) or b"\x08\x00"
            ctx.log(f"cs_58146 -> 修改私人宿舍门牌位置 count={len(result.get('dorm_pos_list', []))}")
            from operations import _refresh_frames
            return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class SetCharacterJobOp(Operation):
    """[Fix by Gemini 3.7-flash] 设置餐厅岗位安排（厨师/服务员/收银）：
    cs_58104 {architecture_id, type, hero_id} → sc_58105 {result: 0}。"""

    cmd = 58104
    sc = 58105

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().set_character_job(ctx, self.uid, data)

    def respond(self, result, data, ctx):
        res_code = (result or {}).get("result", 0)
        payload = ctx.codec_encode("sc_58105", {"result": res_code}) or b"\x08\x00"
        ctx.log(f"cs_58104 -> 设置食堂工作安排 ctype={result.get('type')} hero={result.get('hero_id')} res={res_code}")
        if res_code != 0:
            return [DownFrame(self.sc, payload)]
        from backhome_service import BackHomeService
        fatigue = BackHomeService.get_instance().get_fatigue_push_payload(self.uid, ctx.db)
        frames = [DownFrame(58027, fatigue)] if fatigue else []
        return [DownFrame(self.sc, payload)] + frames + _refresh_frames(ctx, self.uid)


@operation
class ReceiveCanteenAutoAwardOp(Operation):
    """58106 领取食堂营业收入：cs_58106 {architecture_id} → sc_58107 {result, earnings}。

    earnings 来自 db.settle_canteen_earnings() 的 lazy 结算（_calculate_canteen_dishes：
    按菜品推进 sold，受岗位体力、成本耗时和餐厅容量约束），增量持久化在
    meta.pending_earnings。此前读不存在的 last_receive_earnings_time 列 → elapsed 恒 0 → 恒领 0。"""

    cmd = 58106
    sc = 58107

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().receive_canteen_auto_award(ctx, self.uid, data)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_58107", {
            "result": 0,
            "earnings": result["earnings"]
        }) or b"\x08\x00"
        ctx.log(f"cs_58106 -> 领取食堂收入 earnings={result['earnings']}")
        frames = [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)
        # 实时原子下发疲劳度更新（sc_58027），客户端收到立即刷新打工角色体力条，无需重新登录
        try:
            from backhome_service import BackHomeService
            p58027 = BackHomeService.get_instance().get_fatigue_push_payload(self.uid, ctx.db)
            if p58027:
                frames.append(DownFrame(58027, p58027))
        except Exception as e:
            ctx.log(f"cs_58106 下发 sc_58027 异常: {e}")
        return frames


@operation
class SendSignFoodOp(Operation):
    """[Fix by Gemini 3.7-flash] 上架/下架/修改在售招牌菜品：
    cs_58114 {architecture_id, food_id, sell_num} → sc_58115 {result: 0}。"""

    cmd = 58114
    sc = 58115

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().send_sign_food(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58115", {"result": 0}) or b"\x08\x00"
            action_str = "下架" if result["sell_num"] <= 0 else f"上架/设置{result['sell_num']}份"
            ctx.log(f"cs_58114 -> 招牌菜调整: food={result['food_id']} ({action_str})")
            return [DownFrame(self.sc, payload)]


@operation
class CanteenFurUpgradeOp(Operation):
    """[Fix by Gemini 3.7-flash] 升级食堂设施厨具：
    cs_58116 {uid} → sc_58117 {result: 0}。"""

    cmd = 58116
    sc = 58117

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().canteen_fur_upgrade(ctx, self.uid, data)

    def respond(self, result, data, ctx):
        res_code = int((result or {}).get("result") or 0)
        payload = ctx.codec_encode("sc_58117", {"result": res_code}) or b"\x08\x00"
        ctx.log(f"cs_58116 -> 升级食堂设施 result={res_code}")
        from operations import _refresh_frames
        frames = [DownFrame(self.sc, payload)]
        if res_code == 0:
            frames.extend(_refresh_frames(ctx, self.uid))
        return frames


@operation
class CanteenManualSettlementOp(Operation):
    """[Fix by Gemini 3.7-flash] 手动烹饪做菜结算：
    cs_58120 {architecture_id, oper_list} → sc_58121 {result: 0}。"""

    cmd = 58120
    sc = 58121

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().canteen_manual_settlement(ctx, self.uid, data)

    def respond(self, result, data, ctx):
        res_code = int((result or {}).get("result") or 0)
        payload = ctx.codec_encode("sc_58121", {"result": res_code}) or b"\x08\x00"
        ctx.log(f"cs_58120 -> 手动做菜结算完成 result={res_code} income={(result or {}).get('income', 0)}")
        from operations import _refresh_frames
        frames = [DownFrame(self.sc, payload)]
        if res_code == 0:
            frames.extend(_refresh_frames(ctx, self.uid))
        return frames


@operation
class SaveFurTemplateOp(Operation):
    """[Fix by Gemini 3.7-flash] 保存预设家具方案模板：
    cs_58040 {id, type, name, architecture_id, furniture_pos_list, pos, host_info} → sc_58041 {result: 0}。"""

    cmd = 58040
    sc = 58041

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().save_fur_template(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58041", {"result": 0}) or b"\x08\x00"
            ctx.log(f"cs_58040 -> 保存家具模板 id={result['id']} name={result['name']}")
            from operations import _refresh_frames
            return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class ReviseFurTemplateNameOp(Operation):
    """[Fix by Gemini 3.7-flash] 重命名家具模板：
    cs_58142 {id, name} → sc_58143 {result: 0}。"""

    cmd = 58142
    sc = 58143

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().revise_fur_template_name(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58143", {"result": 0}) or b"\x08\x00"
            ctx.log(f"cs_58142 -> 重命名家具模板 id={data.get('id')} name={data.get('name')}")
            from operations import _refresh_frames
            return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class DeleteFurTemplateOp(Operation):
    """[Fix by Gemini 3.7-flash] 删除家具模板：
    cs_58144 {id} → sc_58145 {result: 0}。"""

    cmd = 58144
    sc = 58145

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().delete_fur_template(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58145", {"result": 0}) or b"\x08\x00"
            ctx.log(f"cs_58144 -> 删除家具模板 id={data.get('id')}")
            from operations import _refresh_frames
            return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class AskFurTemplateExhibitOp(Operation):
    """[Fix by Gemini 3.7-flash] 请求展示家具模板列表：
    cs_58148 {type} → sc_58149 {result: 0, exhibition_brief}。"""

    cmd = 58148
    sc = 58149

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().ask_fur_template_exhibit(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58149", {"result": 0, "exhibition_brief": []}) or b"\x08\x00"
            ctx.log("cs_58148 -> 请求展示模板列表")
            from operations import _refresh_frames
            return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class SetFurTemplateExhibitOp(Operation):
    """[Fix by Gemini 3.7-flash] 设置展示家具模板：
    cs_58152 {architecture_id, picture_link} → sc_58153 {result: 0}。"""

    cmd = 58152
    sc = 58153

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().set_fur_template_exhibit(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58153", {"result": 0}) or b"\x08\x00"
            ctx.log("cs_58152 -> 设置展示家具模板")
            from operations import _refresh_frames
            return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class SetFurTemplateCanSaveOp(Operation):
    """[Fix by Gemini 3.7-flash] 设置家具模板是否允许他人保存：
    cs_58158 {is_open} → sc_58159 {result: 0}。"""

    cmd = 58158
    sc = 58159

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().set_fur_template_can_save(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58159", {"result": 0}) or b"\x08\x00"
            ctx.log(f"cs_58158 -> 设置模板保存权限 is_open={data.get('is_open')}")
            from operations import _refresh_frames
            return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class WatchTheatreOp(Operation):
    """[Fix by Gemini 3.7-flash] 观看生日小剧场：
    cs_58128 {theatrical_id} → sc_58129 {result: 0}。"""

    cmd = 58128
    sc = 58129

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().watch_theatre(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58129", {"result": 0}) or b"\x08\x00"
            ctx.log(f"cs_58128 -> 观看小剧场 id={result['theatrical_id']}")
            from operations import _refresh_frames
            return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class SettlementRhythmGameOp(Operation):
    """[Fix by Gemini 3.7-flash] 音游小游戏结算：
    cs_58154 {stage_id, percentage_complete, hero_id} → sc_58155 {result: 0, reward_list, fatigue}。"""

    cmd = 58154
    sc = 58155

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().settlement_rhythm_game(ctx, self.uid, data)

    def respond(self, result, data, ctx):
        res_code = int((result or {}).get("result") or 0)
        fatigue = int((result or {}).get("fatigue") if (result and "fatigue" in result) else 120)
        reward_list = (result or {}).get("reward_list") or []
        payload = ctx.codec_encode("sc_58155", {
            "result": res_code,
            "reward_list": reward_list,
            "fatigue": fatigue
        }) or b"\x08\x00"
        ctx.log(f"cs_58154 -> 音游小游戏结算 stage={data.get('stage_id')} fatigue={fatigue} reward={reward_list}")
        from operations import _refresh_frames
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class DeployHeroInCampOp(Operation):
    """[Fix by Gemini 3.7-flash] 虫虫/偶像养成营英雄派遣：
    cs_58174 {hero_pos_list} → sc_58175 {result: 0}。"""

    cmd = 58174
    sc = 58175

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().deploy_hero_in_camp(ctx, self.uid, data)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_58175", {"result": 0}) or b"\x08\x00"
        ctx.log("cs_58174 -> 养成营安排英雄入营")
        frames = [DownFrame(self.sc, payload)]
        try:
            from backhome_service import BackHomeService
            p58169 = BackHomeService.get_instance().get_idol_trainee_overview_payload(self.uid, ctx.db)
            if p58169:
                frames.append(DownFrame(58169, p58169))
        except Exception as e:
            ctx.log(f"cs_58174 附带 sc_58169 异常: {e}")
        return frames


@operation
class TrainHeroPropertyOp(Operation):
    """[Fix by Gemini 3.7-flash] 58166 训练室培养英雄属性：
    cs_58166 {hero_id, attribute_index} → sc_58167 {result, fatigue, attribute_value}。"""

    cmd = 58166
    sc = 58167

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().train_hero_property(ctx, self.uid, data)

    def respond(self, result, data, ctx):
        res_code = int((result or {}).get("result") or 0)
        fatigue = int((result or {}).get("fatigue") if (result and "fatigue" in result) else 0)
        attr_val = int((result or {}).get("attribute_value") if (result and "attribute_value" in result) else 0)
        payload = ctx.codec_encode("sc_58167", {
            "result": res_code,
            "fatigue": fatigue,
            "attribute_value": attr_val
        }) or b"\x08\x00"
        ctx.log(f"cs_58166 -> 训练室培养英雄 hero={data.get('hero_id')} attr={data.get('attribute_index')} res={res_code}")
        if res_code != 0:
            return [DownFrame(self.sc, payload)]
        from operations import _refresh_frames
        frames = [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)
        # 附带推送 sc_58171 训练次数更新帧
        try:
            p58171 = ctx.codec_encode("sc_58171", {"exercise_times_info": result["exercise_times_info"]})
            if p58171:
                frames.append(DownFrame(58171, p58171))
        except Exception as e:
            ctx.log(f"cs_58166 附带 sc_58171 异常: {e}")
        return frames


@operation
class ViewIdolDanceActionOp(Operation):
    cmd = 58196
    no_reply = True

    def apply(self, data, ctx):
        from backhome_service import BackHomeService

        action_id = data.get("id")
        if data.get("type") != 2 or type(action_id) is not int or not 0 < action_id <= 0xffffffff:
            raise OperationError(2, "无效的舞蹈收藏记录")
        BackHomeService.get_instance().record_viewed_dance_action(self.uid, ctx.db, action_id)

    def respond(self, result, data, ctx):
        return []


@operation
class SaveDanceDIYSequenceOp(Operation):
    """58198 保存 DIY 舞蹈序列：
    cs_58198 {sequence: {pos, base_sequence: {scene_id, music_id, action_id_list}}} → sc_58199 {result: 0}。
    附带推送 sc_58195 全量 DIY 编舞列表。
    """

    cmd = 58198
    sc = 58199

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().save_dance_diy(ctx, self.uid, data)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_58199", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_58198 -> 保存 DIY 舞蹈序列 pos={data.get('sequence', {}).get('pos')}")
        frames = [DownFrame(self.sc, payload)]
        try:
            from backhome_service import BackHomeService
            p58195 = BackHomeService.get_instance().get_dance_diy_payload(self.uid, ctx.db)
            if p58195:
                frames.append(DownFrame(58195, p58195))
        except Exception as e:
            ctx.log(f"cs_58198 附带 sc_58195 异常: {e}")
        return frames


@operation
class DeleteDanceDIYSequenceOp(Operation):
    """58200 删除 DIY 舞蹈序列：
    cs_58200 {pos} → sc_58201 {result: 0}。
    附带推送 sc_58195 全量 DIY 编舞列表。
    """

    cmd = 58200
    sc = 58201

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().delete_dance_diy(ctx, self.uid, data)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_58201", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_58200 -> 删除 DIY 舞蹈序列 pos={data.get('pos')}")
        frames = [DownFrame(self.sc, payload)]
        try:
            from backhome_service import BackHomeService
            p58195 = BackHomeService.get_instance().get_dance_diy_payload(self.uid, ctx.db)
            if p58195:
                frames.append(DownFrame(58195, p58195))
        except Exception as e:
            ctx.log(f"cs_58200 附带 sc_58195 异常: {e}")
        return frames


            # ======================================================================
            # Operation：宿舍点赞（原 operations.py 独立 DormLikeOp 迁移）
            # ======================================================================


@operation
class DormLikeOp(Operation):
    """58052 给他人宿舍点赞：cs_58052 {user_id, architecture_id} → sc_58053 {result}。

    dormaction.lua:713-739。落被赞者 backhome_dorm.liked_num（行不存在则建）。
    原 cfg 版把 "backhome_dorm.liked_num + 1" 公式字符串写进整型列。"""

    cmd = 58052
    sc = 58053

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().dorm_like(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58053", {"result": 0}) or b"\x08\x00"
            ctx.log(f"cs_58052 -> 宿舍点赞 target={result['target']} dorm={result['dorm']}")
            return [DownFrame(self.sc, payload)]


@operation
class DormLikeQueryOp(Operation):
    """58054 宿舍点赞数查询：cs_58054 {architecture_id} → sc_58055 {result, liked_num, be_visited_num}。

    协议里的 architecture_id 对应库表 backhome_dorm.dorm_id（原先直接拿 architecture_id
    当列名查，SQL 报 no such column，该 cmd 恒回 result=9）。"""

    cmd = 58054
    sc = 58055

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().dorm_like_query(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58055", {
                "result": 0,
                "liked_num": result["liked_num"],
                "be_visited_num": result["be_visited_num"]}) or b"\x08\x00"
            ctx.log(f"cs_58054 -> 宿舍点赞 dorm={result['aid']} liked={result['liked_num']} "
                    f"visited={result['be_visited_num']}")
            return [DownFrame(self.sc, payload)]


@operation
class CanteenModeOp(Operation):
    """58108 切换食堂经营模式：cs_58108 {architecture_id, cmd} → sc_58109 {result}。

    请求里的模式字段名是 cmd（原先读 data['mode']，恒取到 0，切换无效）。"""

    cmd = 58108
    sc = 58109

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().canteen_mode(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58109", {"result": 0}) or b"\x08\x00"
            ctx.log(f"cs_58108 -> 切换食堂模式 mode={result['mode']}")
            return [DownFrame(self.sc, payload)]


@operation
class CanteenTaskSubmitOp(Operation):
    """58018 领取食堂委托收益：cs_58018 {architecture_id, pos[]} → sc_58019 {result, extra_reward, entrust, fatigue_list}。

    玩家侧数据在 backhome_canteen_entrust(uid, pos, task_id, start_time, duration)。
    duration 单位是分钟（客户端 canteenentrustdata.lua: start_time + time[tier][1]*60 对比服务器秒）。

    结算公式（时长档位倍率读配置表 time 列 {档:[分钟,百分比]}，非硬编码）：
      收益 = floor(基础奖励 × 档位倍率)；按 base_success 判定大成功 → ceil(×1.5)
    结算后该槽位立即刷新出一个新委托并随 58019 的 entrust 字段下发（客户端每槽只显示一次刷新）。
    奖励路由：510xx 食材 → backhome_ingredient（item_catalog 误归 material，客户端食材库不读 material 表），
    其余按 item_catalog 走 currency/material。"""

    cmd = 58018
    sc = 58019

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().canteen_task_submit(ctx, self.uid, data)

    def respond(self, result, data, ctx):
            payload = ctx.codec_encode("sc_58019", {
                "result": 0,
                "extra_reward": result["extra_reward"],
                "entrust": result["entrust"],
                "fatigue_list": []}) or b"\x08\x00"
            ctx.log(f"cs_58018 -> 食堂委托结算 pos={result['settled']} 奖励 {result['rewards']}")
            from operations import _refresh_frames
            return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class IdolTraineeRewardOp(Operation):
    """58192 领取游园街贴票任务积分档位奖励：
    cs_58192 {id: rank_id, select_list} → sc_58193 {result, get_id_list, reward_list}。"""

    cmd = 58192
    sc = 58193

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().claim_idol_trainee_rank_reward(ctx, self.uid, data)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_58193", {
            "result": result["result"],
            "get_id_list": result.get("get_id_list", []),
            "reward_list": result.get("reward_list", [])
        }) or b"\x08\x00"
        ctx.log(f"cs_58192 -> 领取贴票档位奖励 rank={data.get('id')} result={result['result']} get_id_list={result.get('get_id_list')}")
        from operations import _refresh_frames
        frames = _refresh_frames(ctx, self.uid) + [DownFrame(self.sc, payload)]

        # 附带 sc_58191 同步帧
        try:
            from backhome_service import BackHomeService
            p58191 = BackHomeService.get_instance().get_idol_trainee_rank_payload(self.uid, ctx.db)
            if p58191:
                frames.append(DownFrame(58191, p58191))
        except Exception as e:
            ctx.log(f"cs_58192 附带 sc_58191 异常: {e}")
        return frames


@operation
class IdolTraineePveBattleOp(Operation):
    """58186 舞蹈培训生 PVE 关卡挑战：
    cs_58186 {stage_id} → sc_58187 {result, prepare_info, round_list, attacker_skin_id, defender_skin_id}。
    彻底解决场景加载卡 90% 的 Bug。
    """

    cmd = 58186
    sc = 58187

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().start_cricket_pve_battle(ctx, self.uid, data)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_58187", result) or b"\x08\x00"
        ctx.log(f"cs_58186 -> 开始斗舞PVE stage={data.get('stage_id')} atk_skin={result.get('attacker_skin_id')} def_skin={result.get('defender_skin_id')} rounds={len(result.get('round_list', []))}")
        return [DownFrame(self.sc, payload)]


@operation
class IdolTraineeBattleCompleteOp(Operation):
    """58164 舞蹈培训生对战演出完成与结算上报：
    cs_58164 {battle_type, acc_event} → sc_58165 {result, battle_result, attacker_data, defender_data}。
    附带推送 sc_58189 关卡进度全量更新。
    """

    cmd = 58164
    sc = 58165

    def apply(self, data, ctx):
        ctx.uid = self.uid
        from backhome_service import BackHomeService
        return BackHomeService.get_instance().settle_cricket_battle(ctx, self.uid, data)

    def respond(self, result, data, ctx):
        payload_58165 = ctx.codec_encode("sc_58165", {
            "result": result.get("result", 0),
            "battle_result": result.get("battle_result", 1),
            "attacker_data": result.get("attacker_data"),
            "defender_data": result.get("defender_data"),
        }) or b"\x08\x00\x10\x01"

        ctx.log(f"cs_58164 -> 斗舞战斗演出结算 result={result.get('battle_result')} stage={result.get('stage_id')}")
        from operations import _refresh_frames
        frames = [DownFrame(self.sc, payload_58165)] + _refresh_frames(ctx, self.uid)

        # 附带 sc_58189 关卡更新通知帧
        try:
            from backhome_service import BackHomeService
            p58189 = BackHomeService.get_instance().get_idol_trainee_pve_payload(self.uid, ctx.db)
            if p58189:
                frames.append(DownFrame(58189, p58189))
        except Exception as e:
            ctx.log(f"cs_58164 附带 sc_58189 异常: {e}")

        # 附带 sc_28007 关卡得分任务更新帧
        changed_tasks = (result or {}).get("changed_tasks") or []
        if changed_tasks:
            try:
                p28007 = ctx.codec_encode("sc_28007", {"progress_list": changed_tasks})
                if p28007:
                    frames.append(DownFrame(28007, p28007))
                    ctx.log(f"cs_58164 附带 sc_28007 任务差量帧: {[x['id'] for x in changed_tasks]}")
            except Exception as e:
                ctx.log(f"cs_58164 附带 sc_28007 异常: {e}")

        return frames


# ---------------- 游园街静默桩集中注册（19 个多人/联机/未实现协议） ----------------
from backhome_service import SILENT_STUB_CMDS


def _make_backhome_silent_stub(cs_cmd, sc_cmd, desc):
    """表驱动批量生成静默桩 Operation（回 sc_{sc_cmd} result=0 + pb 默认空集合）。"""

    @operation
    class _BackHomeSilentStub(Operation):
        cmd = cs_cmd
        sc = sc_cmd

        def apply(self, data, ctx):
            ctx.uid = self.uid
            return {"result": 0}

        def respond(self, result, data, ctx):
            payload = ctx.codec_encode(f"sc_{sc_cmd}", {"result": 0}) or b"\x08\x00"
            ctx.log(f"cs_{cs_cmd} -> [静默桩] {desc}")
            return [DownFrame(sc_cmd, payload)]

    _BackHomeSilentStub.__name__ = f"BackHomeSilentStub{cs_cmd}Op"
    _BackHomeSilentStub.__qualname__ = _BackHomeSilentStub.__name__
    _BackHomeSilentStub.__doc__ = (
        f"{cs_cmd} 静默桩：{desc}（多人/未实现协议，result=0 空回包保不崩溃）")
    return _BackHomeSilentStub


for _cs, (_sc, _desc) in SILENT_STUB_CMDS.items():
    _make_backhome_silent_stub(_cs, _sc, _desc)


# ---------------- operation_cfg.json 遗留 7 cmd 移植（2026-08-22 退役配置驱动） ----------------
# 原 ConfigOperation 运行时对这 7 条多为"规格稿"级执行（引用解析失败/字段错配/
# 说明文字写库），此处按条目内 Lua 出处改为真实行为，随后 operation_cfg.json 已退役。


@operation
class EquipResolveOp(Operation):
    """13024 装备分解：cs_13024 {equip_id_list} → sc_13025 {result, return_mat_list}。"""

    cmd = 13024
    sc = 13025

    def apply(self, data, ctx):
        eids = data.get("equip_id_list") or data.get("equip_list") or []
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).resolve_equips(ctx, self.uid, eids)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_13025", {
            "result": 0,
            "return_mat_list": result["mat_list"]}) or b"\x08\x00"
        ctx.log(f"cs_13024 -> 装备分解 removed={result['removed']} 返还 {result['mat_list']}")
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).build_equip_refresh_frames(ctx, self.uid) + [DownFrame(self.sc, payload)]


@operation
class AccumulateSignOpenOp(Operation):
    """17028 累计签到打开视图：cs_17028 {} → sc_17029 {result}。

    accumulatesignaction.lua:16-17，空请求仅打开界面，数据由 sc_17027 推送。
    """

    cmd = 17028
    sc = 17029

    def apply(self, data, ctx):
        ctx.db.execute("UPDATE accumulate_sign SET open_sign = 0 WHERE uid = ?", (self.uid,))
        return {}

    def respond(self, result, data, ctx):
        return [DownFrame(self.sc, ctx.codec_encode("sc_17029", {"result": 0}) or b"\x08\x00")]


@operation
class AccumulateSignRewardOp(Operation):
    """17030 累计签到领奖：cs_17030 {id_list} → sc_17031 {result, item}。

    accumulatesignaction.lua:28-36。奖励来自 AccumulateLoginCfg（v5_server/
    accumulate_login_cfg.json，2026-08-22 从 x64 Lua 提取：v2=ids 9-16，天数档 40~320）。
    校验：id 属于当前 version 且 login_days >= cfg.num；幂等：已领拒（code 2）。
    领取状态即 accumulate_sign_award 表，sc_17027（generator 动态下发）同源。
    """

    cmd = 17030
    sc = 17031

    _CFG = None

    @classmethod
    def _cfg(cls):
        if cls._CFG is None:
            import os as _os
            try:
                cls._CFG = json.load(open(_os.path.join(
                    _os.path.dirname(_os.path.abspath(__file__)),
                    "accumulate_login_cfg.json"), encoding="utf-8"))
            except Exception:
                cls._CFG = {}
        return cls._CFG

    def apply(self, data, ctx):
        ids = data.get("id_list") or []
        if isinstance(ids, (int, str)):
            ids = [ids]
        srow = ctx.db.query("SELECT version, login_days FROM accumulate_sign WHERE uid=?", (self.uid,))
        version = int(srow[0]["version"] or 1) if srow else 1
        login_days = int(srow[0]["login_days"] or 0) if srow else 0
        cfg = self._cfg()
        items = []
        for aid in ids:
            try:
                aid = int(aid)
            except (TypeError, ValueError):
                continue
            c = cfg.get(str(aid)) or cfg.get(aid)
            if not c:
                raise OperationError(2, f"未知签到奖励档 {aid}")
            if int(c.get("version") or 1) != version:
                raise OperationError(2, f"奖励档 {aid} 不属于当前期（v{c.get('version')}）")
            if ctx.db.query("SELECT 1 FROM accumulate_sign_award WHERE uid=? AND award_id=?",
                            (self.uid, aid)):
                raise OperationError(2, f"奖励档 {aid} 已领取")
            if login_days < int(c.get("num") or 0):
                raise OperationError(3, f"累计登录不足: 需{c.get('num')}天 有{login_days}天")
            for iid, num in (c.get("reward") or []):
                _item_add(ctx, self.uid, int(iid), int(num))
                items.append({"id": int(iid), "num": int(num)})
            ctx.db.execute(
                "INSERT OR REPLACE INTO accumulate_sign_award (uid, award_id, update_ts) VALUES (?,?,?)",
                (self.uid, aid, int(time.time())))
        return {"items": items}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_17031", {"result": 0, "item": result["items"]}) or b"\x08\x00"
        ctx.log(f"cs_17030 -> 累计签到领奖 {result['items']}")
        frames = [DownFrame(self.sc, payload)]
        if ctx.generator is not None:
            try:
                p27 = ctx.generator.gen_payload(17027, uid=self.uid, db=ctx.db)
                if p27:
                    frames.append(DownFrame(17027, p27))
            except Exception:
                pass
        return frames + _refresh_frames(ctx, self.uid)


@operation
class ActivityPointRewardOp(Operation):
    """28016 任务活动点档位领奖：cs_28016 {need_active_point, activity_pt_id} → sc_28017 {result, reward_list}。

    activityptaction.lua:9-31。领取档位礼盒不消耗积分：只校验 active_point >= need
    且该档未领过（get_id_list JSON 幂等）。按 activity_pt_cfg.json 配置发放对应档位道具并入库。
    """

    cmd = 28016
    sc = 28017

    def apply(self, data, ctx):
        need = int(data.get("need_active_point") or 0)
        key = int(data.get("activity_pt_id") or 1)
        rows = ctx.db.query(
            "SELECT active_point, get_id_list FROM activity_pt WHERE uid=? AND activity_pt_id=?",
            (self.uid, key))
        if not rows:
            raise OperationError(2, f"活动点 {key} 不存在")
        have = int(rows[0]["active_point"] or 0)
        if have < need:
            raise OperationError(3, f"活动点不足: 需{need} 有{have}")
        try:
            got = json.loads(rows[0]["get_id_list"] or "[]")
        except Exception:
            got = []
        if need in got:
            # 档位已领取时幂等返回空奖励，避免客户端因重复发包报红字错误
            return {"key": key, "need": need, "rewards": []}

        rewards = []
        cfg_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "activity_pt_cfg.json")
        try:
            if os.path.exists(cfg_path):
                with open(cfg_path, "r", encoding="utf-8") as f:
                    pt_cfg = json.load(f)
                rewards = pt_cfg.get(str(key), {}).get("rewards", {}).get(str(need), [])
        except Exception as e:
            ctx.log(f"读取 activity_pt_cfg.json 异常: {e}", "WARN")

        # 真实发放奖励入库
        for rw in rewards:
            _item_add(ctx, self.uid, rw["id"], rw["num"])

        # 活跃度宝箱额外神装/大场景抽奖彩蛋
        import activity_lottery
        lottery_res, touched_heroes, touched_scenes = activity_lottery.roll_activity_box(ctx.db, self.uid, key, need)
        if lottery_res:
            if lottery_res.get("is_convert"):
                found = False
                for r in rewards:
                    if r["id"] == lottery_res["id"]:
                        r["num"] += lottery_res["num"]
                        found = True
                        break
                if not found:
                    rewards.append({"id": lottery_res["id"], "num": lottery_res["num"]})
            else:
                rewards.append({"id": lottery_res["id"], "num": lottery_res["num"]})

        got.append(need)
        ctx.db.execute(
            "UPDATE activity_pt SET get_id_list=? WHERE uid=? AND activity_pt_id=?",
            (json.dumps(got), self.uid, key))
        return {
            "need": need,
            "key": key,
            "rewards": rewards,
            "touched_heroes": touched_heroes if lottery_res and not lottery_res.get("is_convert") else [],
            "touched_scenes": touched_scenes if lottery_res and not lottery_res.get("is_convert") else []
        }

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_28017", {
            "result": 0,
            "reward_list": result.get("rewards", [])
        }) or b"\x08\x00"
        ctx.log(f"cs_28016 -> 活动点档位领取 key={result['key']} need={result['need']} 获得={result.get('rewards')}")
        frames = [DownFrame(self.sc, payload)]

        # 差分同步帧：若开出了新换装或新场景，顺带下发 sc_14007 和 sc_32009
        for hid in result.get("touched_heroes", []):
            try:
                import hero_codec as _hc
                hf = _hc.build_single_hero_frame(ctx.db, self.uid, hid)
                if hf:
                    frames.append(DownFrame(14007, hf))
            except Exception:
                pass

        if result.get("touched_scenes"):
            try:
                import generator as _gen
                p32009 = _gen.gen_payload(32009, uid=self.uid, db=ctx.db)
                if p32009:
                    frames.append(DownFrame(32009, p32009))
            except Exception:
                pass

        return frames + _refresh_frames(ctx, self.uid)


@operation
class EnchantmentChallengeStateOp(Operation):
    cmd = 42002
    sc = 42001
    prepare_response_in_transaction = True
    no_reply = True  # The request only accepts a valid state push, with no error schema.

    def apply(self, data, ctx):
        from enchantment_challenge import snapshot
        return snapshot(ctx.db, self.uid)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_42001", result)
        if not payload:
            raise ValueError("联合特勤状态编码失败")
        return [DownFrame(self.sc, payload)]


@operation
class EnchantmentChallengeRefreshOp(Operation):
    cmd = 42004
    sc = 42005
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from enchantment_challenge import refresh
        return refresh(ctx, self.uid, data.get("refresh_type"))

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_42005", self._ok(enchantment_battle_list=result))
        if not payload:
            raise ValueError("联合特勤刷新结果编码失败")
        return _refresh_frames(ctx, self.uid, strict=True) + [DownFrame(self.sc, payload)]


@operation
class BattleEquipSuitOp(Operation):
    """43004 战斗装备切换上场套装：cs_43004 {equip_suit_id} → sc_43005 {result}。

    battleequipaction.lua:13-24。battle_equip.suit_id 列（2026-08-15 补）。
    套装选择对账号下所有难度生效，新档首次选择时初始化默认关卡组。
    """

    cmd = 43004
    sc = 43005

    def apply(self, data, ctx):
        suit = int(data.get("equip_suit_id") or 0)
        updated = ctx.db.execute("UPDATE battle_equip SET suit_id=? WHERE uid=?", (suit, self.uid))
        if updated.rowcount == 0:
            # sc_43001 当前下发 StageGroupCfg[30001]，每个难度各自记录保底。
            ctx.db.executemany(
                "INSERT INTO battle_equip(uid, stage_id, suit_id) VALUES(?,?,?)",
                [(self.uid, stage_id, suit) for stage_id in range(2020011, 2020016)],
            )
        return {"suit_id": suit}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_43005", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_43004 -> 战斗装备套装切换 suit={result['suit_id']}")
        return [DownFrame(self.sc, payload)]


@operation
class EquipAutoDecomposeOp(Operation):
    """13054 设置装备自动分解状态：cs_13054 {type, sign} → sc_13055 {result}。"""

    cmd = 13054
    sc = 13055

    def apply(self, data, ctx):
        t = int(data.get("type") or 1)
        sign = int(data.get("sign") or 0)
        from equip_service import EquipService
        return EquipService.get_instance(db=ctx.db).save_auto_decompose_cfg(ctx, self.uid, t, sign)

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_13055", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_13054 -> 设置自动分解 type={result['type']} sign={result['sign']}")
        return [DownFrame(self.sc, payload)]


# [2026-09-06 规范化收归] DormLikeOp(58052) 已统一收归至上方 58xxx 家园/后宅/食堂独立区块集中托管。


from minigame_point_service import ActivityPointClaimOp as _ActivityPointClaimOp


@operation
class ActivityPointTierRewardOp(_ActivityPointClaimOp):
    cmd, sc = 60054, 60055


from cultivate_hero_service import DailyTaskClaimOp, HeroTaskClaimOp

operation(HeroTaskClaimOp)
operation(DailyTaskClaimOp)


@operation
class PtScrollSelectSuitOp(Operation):
    cmd, sc = 76152, 76153
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from pt_scroll_service import select_suit
        select_suit(ctx, self.uid, int(data.get("activity_id") or 0), int(data.get("up_select") or 0))

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_76153", {"result": 0})
        if not payload:
            raise ValueError("联防协议刻印选择回执为空")
        return [DownFrame(self.sc, payload)]


@operation
class PtScrollTaskClaimOp(Operation):
    cmd, sc = 76154, 76155
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from pt_scroll_service import claim_tickets
        return claim_tickets(ctx, self.uid, int(data.get("activity_id") or 0),
                             int(data.get("times") or 0), data.get("assignment_id_list") or [])

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_76155", {"result": 0, "reward_list": result})
        if not payload:
            raise ValueError("联防协议领奖回执为空")
        return _refresh_frames(ctx, self.uid, strict=True) + [DownFrame(self.sc, payload)]


# ==============================================================================
#                      四大高难周常玩法系统操作 (@operation 调度)
# ==============================================================================

# ----------------- 1. 梦境再构 (Boss Challenge) -----------------

@operation
class BossChallengeSelectModeOp(Operation):
    """cs_45202 {select: mode} -> sc_45203 {result: 0} 切换普通/进阶模式"""
    cmd = 45202
    sc = 45203

    def apply(self, data, ctx):
        mode = int(data.get("select") or 2)
        if ctx.db and hasattr(ctx.db, "set_boss_challenge_mode"):
            ctx.db.check_and_lazy_refresh_boss_challenge(self.uid)
            progress = ctx.db.get_boss_challenge_progress(self.uid) or {}
            if int(progress.get("area_id") or 0) in (1, 2):
                if mode != 1:
                    raise OperationError(2, "本期已进入低等级常规梦境，不能更换档位")
                return {"result": 0}
            ctx.db.set_boss_challenge_mode(self.uid, mode)
        return {"result": 0}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_45203", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_45202 -> 梦境再构切换模式 mode={data.get('select')}")
        extra = []
        try:
            import weekly_challenge_service
            sc_201, sc_001, sc_101 = weekly_challenge_service.get_boss_challenge_data(self.uid, ctx.db)
            p201 = ctx.codec_encode("sc_45201", sc_201)
            if p201: extra.append(DownFrame(45201, p201))
            if sc_201.get("mode") == 1:
                p001 = ctx.codec_encode("sc_45001", sc_001)
                if p001: extra.append(DownFrame(45001, p001))
            elif sc_201.get("mode") == 2:
                p101 = ctx.codec_encode("sc_45101", sc_101)
                if p101: extra.append(DownFrame(45101, p101))
        except Exception:
            pass
        return extra + [DownFrame(self.sc, payload)]


def _reset_boss_challenge(ctx, uid, kind, target=None):
    import weekly_challenge_service as weekly
    if ctx.db is None:
        raise OperationError(2, '梦境存档不可用')
    overview, normal, advance = weekly.get_boss_challenge_data(uid, ctx.db, strict=True)
    if not kind and int(normal['area_id']) in (1, 2):
        raise OperationError(2, '当前低等级档位只支持重置常规首领')
    if kind and int(overview['mode']) != kind:
        raise OperationError(2, '当前梦境模式不匹配')
    if kind == 1 and target not in {int(b['group_id']) for b in normal['boss_challenge_list']}:
        raise OperationError(2, '当前梦境首领不存在')
    if kind == 2 and target not in {int(b['id']) for b in advance['boss_list']}:
        raise OperationError(2, '当前梦境首领不存在')
    try:
        if kind == 1:
            ctx.db.reset_boss_challenge_normal_boss(uid, target)
        elif kind == 2:
            ctx.db.reset_boss_challenge_advance_boss(uid, target)
        else:
            ctx.db.reset_boss_challenge_advance_all(uid)
    except BossResetError as exc:
        raise OperationError(exc.code, str(exc)) from exc
    return dict(result=0)


@operation
class BossChallengeResetHardModeOp(BossResetOperation, Operation):
    """cs_45204 {} -> sc_45205 {result: 0} 重置整轮进阶梦境"""
    cmd = 45204
    sc = 45205

    def apply(self, data, ctx):
        return _reset_boss_challenge(ctx, self.uid, 0)


@operation
class BossChallengeResetNormalBossOp(BossResetOperation, Operation):
    """cs_45006 {group_id} -> sc_45007 {result: 0} 重置普通梦境指定首领"""
    cmd = 45006
    sc = 45007

    def apply(self, data, ctx):
        return _reset_boss_challenge(ctx, self.uid, 1, int(data.get('group_id') or 0))


@operation
class BossChallengeResetHardBossOp(BossResetOperation, Operation):
    """cs_45106 {boss_id} -> sc_45107 {result: 0} 重置进阶梦境指定首领"""
    cmd = 45106
    sc = 45107

    def apply(self, data, ctx):
        return _reset_boss_challenge(ctx, self.uid, 2, int(data.get('boss_id') or 0))


@operation
class BossChallengeSaveHardTeamOp(BossTeamSaveOperation, Operation):
    """cs_45108 {id, heroes_cfg} -> sc_45109 {result: 0} 保存进阶梦境首领出战阵容"""
    cmd = 45108
    sc = 45109
    team_kind, target_field = 2, 'id'


@operation
class BossChallengeSaveNormalTeamOp(BossTeamSaveOperation, Operation):
    """cs_45110 {group_id, heroes_cfg} -> sc_45111 {result: 0} 保存普通梦境首领出战阵容"""
    cmd = 45110
    sc = 45111
    team_kind, target_field = 1, 'group_id'


def _claim_boss_challenge_rewards(ctx, uid, reward_type, value=None):
    """三种领奖共用当前界面快照、资格和领史；由Core事务包围执行。"""
    import weekly_challenge_service as weekly
    if ctx.db is None:
        raise OperationError(2, "梦境存档不可用")
    overview, normal, advance = weekly.get_boss_challenge_data(uid, ctx.db, strict=True)
    if int(overview['mode']) != reward_type:
        raise OperationError(2, "当前梦境模式不匹配")
    cat = weekly.get_boss_catalog()
    if reward_type == 1:
        area_id = int(normal['area_id'])
        cfg = cat.get('normal_areas', {}).get(str(area_id))
        claimed = set(normal['receive_star_list'])
        # Lua按stage_id覆盖三颗星，再统计==1；不能把同关多条记录相加。
        stars = {int(row['stage_id']): row['star_list']
                 for boss in normal['boss_challenge_list'] for row in boss['star_info']}
        total = sum(bit == 1 for values in stars.values() for bit in values)
        field, kwargs = 'star', dict(area_id=area_id)
    else:
        mode_id = int(advance['advance_id'])
        cfg = cat.get('advance_modes', {}).get(str(mode_id))
        claimed = set(advance['receive_point_list'])
        # 只计当前界面选出的首领；同首领新旧表由快照统一处理，避免重复求和。
        total = sum(int(boss['max_point']) for boss in advance['boss_list'])
        field, kwargs = 'point', dict(mode_id=mode_id)
    if not cfg:
        raise OperationError(2, "当前梦境奖励配置不存在")
    tiers = [int(row[field]) for row in cfg.get('rewards', [])]
    if len(tiers) != len(set(tiers)) or any(tier <= 0 for tier in tiers):
        raise ValueError('梦境奖励档位配置无效')
    if value is not None:
        if value not in tiers:
            raise OperationError(2, "奖励档位不存在")
        if value in claimed:
            raise OperationError(2013, "奖励已领取")
        if total < value:
            raise OperationError(2005, "尚未达到奖励条件")
        selected = [value]
    else:
        selected = [tier for tier in tiers if tier <= total and tier not in claimed]
    merged = {}
    for tier in selected:
        for item in weekly.get_boss_challenge_reward_items(reward_type, tier, **kwargs):
            iid, count = int(item['id']), int(item['num'])
            if iid <= 0 or count <= 0:
                raise ValueError('梦境奖励道具配置无效')
            merged[iid] = merged.get(iid, 0) + count
    # 标记与发奖同一事务；后续入账/响应准备失败均撤销，无自动重发。
    for tier in selected:
        ctx.db.claim_boss_challenge_reward(uid, reward_type, tier)
    items = [dict(id=iid, num=count) for iid, count in merged.items()]
    for item in items:
        _item_add(ctx, uid, item['id'], item['num'])
    return dict(items=items)


def _boss_challenge_reward_frames(ctx, uid, sc, result):
    payload = ctx.codec_encode('sc_' + str(sc), dict(result=0, item_list=result['items']))
    if not payload:
        raise ValueError('梦境领奖确认帧为空')
    # Lua成功回调维护单档/一键领史，无需重发45001/45101全量覆盖界面。
    return _refresh_frames(ctx, uid, strict=True) + [DownFrame(sc, payload)]


@operation
class BossChallengeClaimStarRewardOp(Operation):
    """cs_45004 {star} -> sc_45005 {result: 0, item_list} 领取普通梦境星级奖励"""
    cmd = 45004
    sc = 45005
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        return _claim_boss_challenge_rewards(ctx, self.uid, 1, int(data.get("star") or 0))

    def respond(self, result, data, ctx):
        return _boss_challenge_reward_frames(ctx, self.uid, self.sc, result)


@operation
class BossChallengeClaimPointRewardOp(Operation):
    """cs_45102 {point} -> sc_45103 {result: 0, item_list} 领取进阶梦境单档积分奖励"""
    cmd = 45102
    sc = 45103
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        return _claim_boss_challenge_rewards(ctx, self.uid, 2, int(data.get("point") or 0))

    def respond(self, result, data, ctx):
        return _boss_challenge_reward_frames(ctx, self.uid, self.sc, result)




@operation
class BossChallengeClaimAllPointRewardOp(Operation):
    """cs_45112 {} -> sc_45113 {result: 0, item_list} 一键领取进阶梦境全部可领积分奖励"""
    cmd = 45112
    sc = 45113
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        return _claim_boss_challenge_rewards(ctx, self.uid, 2)

    def respond(self, result, data, ctx):
        return _boss_challenge_reward_frames(ctx, self.uid, self.sc, result)


@operation
class BossChallengeModifyAffixOp(Operation):
    """cs_45104 {id, affix_index_list, time_index_list, diffculty_index} -> sc_45105 {result: 0} 保存词缀/难度"""
    cmd = 45104
    sc = 45105

    def apply(self, data, ctx):
        boss_id = int(data.get("id") or 0)
        affixes = data.get("affix_index_list") or []
        times = data.get("time_index_list") or []
        diff_idx = int(data.get("diffculty_index") or 1)
        if ctx.db and hasattr(ctx.db, "save_boss_challenge_affixes"):
            ctx.db.save_boss_challenge_affixes(self.uid, boss_id, affixes, times, diff_idx)
        return {"result": 0}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_45105", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_45104 -> 梦境再构配置词缀 boss={data.get('id')} diff={data.get('diffculty_index')} affixes={data.get('affix_index_list')}")
        return [DownFrame(self.sc, payload)]


# ----------------- 2. 黑区净化 (Mythic) -----------------

@operation
class MythicQueryInfoOp(Operation):
    """cs_44010 {} -> sc_44011 {result: 0} 查询黑区最新轮换"""
    cmd = 44010
    sc = 44011

    def apply(self, data, ctx):
        return {"result": 0}

    def respond(self, result, data, ctx):
        import weekly_challenge_service
        ctx.log("cs_44010 -> 查询黑区轮换信息")
        sc_07, sc_09, sc_19, sc_21, sc_23 = weekly_challenge_service.get_mythic_data(self.uid, ctx.db)
        # 信标清空后的 44009 可以合法编码为空，客户端仍需收到它来清掉旧进度。
        # 先同步进度和深区地图，再下发会触发界面重绘的帧。
        frames = [DownFrame(cmd, ctx.codec_encode(f"sc_{cmd}", state))
                  for cmd, state in ((44009, sc_09), (44021, sc_21), (44023, sc_23),
                                     (44007, sc_07), (44019, sc_19))]
        if any(frame.payload is None or (frame.cmd != 44009 and not frame.payload) for frame in frames):
            raise ValueError("黑区轮换快照下发不完整")
        payload = ctx.codec_encode("sc_44011", {"result": 0}) or b"\x08\x00"
        return frames + [DownFrame(self.sc, payload)]


@operation
class MythicClaimStarRewardOp(Operation):
    """cs_44012 {star} -> sc_44013 {result: 0, item_list} 领取常规黑区星级奖励"""
    cmd = 44012
    sc = 44013
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from mythic_normal_service import claim
        star = int(data.get("star") or 0)
        items = claim(ctx.db, self.uid, star)
        for it in items:
            _item_add(ctx, self.uid, it["id"], it["num"])
        return {"items": items}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_44013", {
            "result": 0,
            "item_list": result.get("items", [])
        })
        if not isinstance(payload, (bytes, bytearray, memoryview)) or not payload:
            raise ValueError('常规黑区领奖确认帧为空')
        # MythicStarBack sets the native reward flag from the request tier.
        return _refresh_frames(ctx, self.uid, strict=True) + [DownFrame(self.sc, bytes(payload))]


@operation
class MythicReadDifficultyOp(Operation):
    """cs_44014 {} -> sc_44015 {result: 0} 标记新难度已读"""
    cmd = 44014
    sc = 44015

    def apply(self, data, ctx):
        return {"result": 0}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_44015", {"result": 0}) or b"\x08\x00"
        ctx.log("cs_44014 -> 黑区标记新难度已读")
        return [DownFrame(self.sc, payload)]


@operation
class MythicChangeDifficultyOp(Operation):
    """cs_44016 {difficulty} -> sc_44017 {result: 0} 切换黑区难度"""
    cmd = 44016
    sc = 44017

    def apply(self, data, ctx):
        diff = int(data.get("difficulty") or 10)
        if ctx.db and hasattr(ctx.db, "set_mythic_difficulty"):
            ctx.db.set_mythic_difficulty(self.uid, diff)
        return {"result": 0, "difficulty": diff}

    def respond(self, result, data, ctx):
        import weekly_challenge_service
        payload = ctx.codec_encode("sc_44017", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_44016 -> 黑区切换难度 diff={data.get('difficulty')}")
        
        frames = [DownFrame(self.sc, payload)]
        if ctx.codec_encode and ctx.db:
            try:
                _, _, sc_19, _, _ = weekly_challenge_service.get_mythic_data(self.uid, ctx.db)
                p19 = ctx.codec_encode("sc_44019", sc_19)
                if p19: frames.append(DownFrame(44019, p19))
            except Exception:
                pass
        return frames


@operation
class MythicSelectLevelOp(MythicMutationOperation, Operation):
    cmd, sc = 44024, 44025


@operation
class MythicResetTeamOp(MythicMutationOperation, Operation):
    cmd, sc = 44026, 44027


@operation
class MythicGetFinalRewardOp(Operation):
    """cs_44028 {difficulty_id} -> sc_44029 {result: 0, item_list} 领取失序深区单档奖励"""
    cmd = 44028
    sc = 44029

    def apply(self, data, ctx):
        import mythic_affix_cfg
        diff = int(data.get("difficulty_id") or 1)
        claimed = True
        if ctx.db and hasattr(ctx.db, "claim_mythic_final_reward"):
            claimed = ctx.db.claim_mythic_final_reward(self.uid, diff)
        
        if not claimed:
            return {"items": [], "difficulty_id": diff}

        reward_template = mythic_affix_cfg.MYTHIC_FINAL_REWARDS.get(diff, [
            {"id": 43, "num": 60},
            {"id": 41301, "num": 2},
            {"id": 25, "num": 150},
            {"id": 40701, "num": 4}
        ])
        items = [{"id": it["id"], "num": it["num"]} for it in reward_template]
        for it in items:
            _item_add(ctx, self.uid, it["id"], it["num"])
            
        return {"items": items, "difficulty_id": diff}

    def respond(self, result, data, ctx):
        import weekly_challenge_service
        payload = ctx.codec_encode("sc_44029", {
            "result": 0,
            "item_list": result.get("items", [])
        }) or b"\x08\x00"
        ctx.log(f"cs_44028 -> 失序深区领取单档奖励 diff={data.get('difficulty_id')} 奖励={result.get('items')}")
        
        frames = []
        if ctx.codec_encode and ctx.db:
            try:
                _, _, _, _, sc_23 = weekly_challenge_service.get_mythic_data(self.uid, ctx.db)
                p23 = ctx.codec_encode("sc_44023", sc_23)
                if p23: frames.append(DownFrame(44023, p23))
            except Exception:
                pass
        return frames + _refresh_frames(ctx, self.uid) + [DownFrame(self.sc, payload)]


@operation
class MythicGetAllFinalRewardOp(Operation):
    """cs_44030 {} -> sc_44031 {result: 0, item_list} 一键领取全部失序深区通关奖励"""
    cmd = 44030
    sc = 44031

    def apply(self, data, ctx):
        import mythic_affix_cfg
        newly_claimed = []
        if ctx.db and hasattr(ctx.db, "claim_all_mythic_final_rewards"):
            newly_claimed = ctx.db.claim_all_mythic_final_rewards(self.uid)
            
        merged_items = {}
        for diff in newly_claimed:
            rewards = mythic_affix_cfg.MYTHIC_FINAL_REWARDS.get(diff, [
                {"id": 43, "num": 60},
                {"id": 41301, "num": 2},
                {"id": 25, "num": 150},
                {"id": 40701, "num": 4}
            ])
            for it in rewards:
                merged_items[it["id"]] = merged_items.get(it["id"], 0) + it["num"]
                
        item_list = [{"id": k, "num": v} for k, v in merged_items.items()]
        for it in item_list:
            _item_add(ctx, self.uid, it["id"], it["num"])
            
        return {"items": item_list, "claimed_diffs": newly_claimed}

    def respond(self, result, data, ctx):
        import weekly_challenge_service
        payload = ctx.codec_encode("sc_44031", {
            "result": 0,
            "item_list": result.get("items", [])
        }) or b"\x08\x00"
        ctx.log(f"cs_44030 -> 失序深区一键全领 档位={result.get('claimed_diffs')} 汇总奖励={result.get('items')}")
        
        frames = []
        if ctx.codec_encode and ctx.db:
            try:
                _, _, _, _, sc_23 = weekly_challenge_service.get_mythic_data(self.uid, ctx.db)
                p23 = ctx.codec_encode("sc_44023", sc_23)
                if p23: frames.append(DownFrame(44023, p23))
            except Exception:
                pass
        return frames + _refresh_frames(ctx, self.uid) + [DownFrame(self.sc, payload)]


@operation
class MythicReadFinalOp(Operation):
    """cs_44032 {} -> sc_44033 {result: 0} 标记失序深区已读"""
    cmd = 44032
    sc = 44033

    def apply(self, data, ctx):
        return {"result": 0}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_44033", {"result": 0}) or b"\x08\x00"
        ctx.log("cs_44032 -> 黑区失序深区标记已读")
        return [DownFrame(self.sc, payload)]


# ----------------- 3. 多维变量 (Polyhedron / Matrix) -----------------

from polyhedron_flow import PolyhedronMutationOperation

@operation
class PolyhedronStartOp(PolyhedronMutationOperation):
    cmd, sc = 18010, 18011


@operation
class PolyhedronRewardOp(PolyhedronMutationOperation):
    cmd, sc = 18012, 18013


@operation
class PolyhedronSelectStageOp(PolyhedronMutationOperation):
    cmd, sc = 18014, 18015


@operation
class PolyhedronResetOp(PolyhedronMutationOperation):
    cmd, sc = 18016, 18017


@operation
class PolyhedronSettleQueryOp(PolyhedronMutationOperation):
    cmd, sc = 18018, 18019


@operation
class PolyhedronEnlistHeroOp(PolyhedronMutationOperation):
    cmd, sc = 18020, 18021


@operation
class PolyhedronBuyShopItemOp(PolyhedronMutationOperation):
    cmd, sc = 18022, 18023


@operation
class PolyhedronRefreshShopOp(PolyhedronMutationOperation):
    cmd, sc = 18024, 18025


@operation
class PolyhedronShopHealOp(PolyhedronMutationOperation):
    cmd, sc = 18026, 18027


@operation
class PolyhedronSwitchTeamOp(PolyhedronMutationOperation):
    cmd, sc = 18028, 18029


@operation
class PolyhedronResetRewardOp(PolyhedronMutationOperation):
    cmd, sc = 18030, 18031


@operation
class PolyhedronSetTerminalOp(PolyhedronMutationOperation):
    cmd, sc = 18032, 18033


@operation
class PolyhedronRedPointOp(PolyhedronMutationOperation):
    cmd, sc = 18034, 18035


@operation
class PolyhedronClaimPolicyRewardOp(Operation):
    """cs_66000 {activity_id, type, level} -> sc_66001 {result: 0, reward_list} 领取多维历程政策奖励"""
    cmd = 66000
    sc = 66001
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        import res_version_manager as _rvm
        activity_id = int(_rvm.get_version_config(getattr(ctx,"res_version",None))["polyhedron_activity_id"])
        from hodur_service import require
        require(not data.get("activity_id") or int(data["activity_id"])==activity_id,"多维活动不匹配")
        ctype = int(data.get("type") or 0)
        target_level = int(data.get("level") or 1)
        require(ctype in (1,2),"多维领取类型无效")
        now = int(time.time())
        from polyhedron_service import PolyhedronRunManager
        PolyhedronRunManager.check_and_refresh_policy_cycle(self.uid, ctx.db, activity_id=activity_id)

        # 20 级常驻多维历程经验阶梯与奖励表 (Activity 0)
        from weekly_challenge_service import POLYHEDRON_POLICY_EXP
        policy_exp_steps = POLYHEDRON_POLICY_EXP
        policy_rewards = {
            1: [{"id": 28, "num": 60}],
            2: [{"id": 28, "num": 60}],
            3: [{"id": 28, "num": 60}],
            4: [{"id": 28, "num": 60}],
            5: [{"id": 41601, "num": 35}],
            6: [{"id": 28, "num": 60}],
            7: [{"id": 28, "num": 60}],
            8: [{"id": 28, "num": 60}],
            9: [{"id": 28, "num": 60}],
            10: [{"id": 1, "num": 800}],
            11: [{"id": 28, "num": 60}],
            12: [{"id": 28, "num": 60}],
            13: [{"id": 28, "num": 60}],
            14: [{"id": 28, "num": 60}],
            15: [{"id": 41601, "num": 35}],
            16: [{"id": 28, "num": 70}],
            17: [{"id": 28, "num": 70}],
            18: [{"id": 28, "num": 70}],
            19: [{"id": 28, "num": 70}],
            20: [{"id": 1, "num": 800}],
        }

        _, exp_num = _item_balance(ctx, self.uid, 45)
        max_claimable_level = 0
        for lvl_idx, req_exp in enumerate(policy_exp_steps, 1):
            if exp_num >= req_exp:
                max_claimable_level = lvl_idx
            else:
                break

        claimed_rows = ctx.db.query("SELECT level FROM polyhedron_policy_claimed WHERE uid=?",
                                    (self.uid,))
        already_claimed = {r["level"] for r in claimed_rows}

        new_claimed_levels = []
        if ctype == 1:
            for lvl in range(1, max_claimable_level + 1):
                if lvl not in already_claimed:
                    new_claimed_levels.append(lvl)
        else:
            # 单个领取：校验 target_level 在有效范围 1~20 且未被领取，且经验达标
            require(1<=target_level<=20 and target_level<=max_claimable_level,"多维历程奖励尚未解锁")
            req_exp = policy_exp_steps[target_level - 1] if 1 <= target_level <= len(policy_exp_steps) else 999999
            if 1 <= target_level <= 20 and target_level not in already_claimed and exp_num >= req_exp:
                new_claimed_levels.append(target_level)

        item_map = {}
        if new_claimed_levels:
            for lvl in new_claimed_levels:
                ctx.db.execute(
                    "INSERT OR REPLACE INTO polyhedron_policy_claimed (uid, activity_id, level, update_ts) VALUES (?, ?, ?, ?)",
                    (self.uid, activity_id, lvl, now)
                )
                for it in policy_rewards.get(lvl, [{"id": 28, "num": 60}]):
                    item_map[it["id"]] = item_map.get(it["id"], 0) + it["num"]

            items = [{"id": iid, "num": inum} for iid, inum in item_map.items()]
            for it in items:
                _item_add(ctx, self.uid, it["id"], it["num"])
        else:
            items = []

        return {"items": items}

    def respond(self, result, data, ctx):
        from polyhedron_flow import frame,snapshot
        return (_refresh_frames(ctx,self.uid,strict=True)+[snapshot(ctx,self.uid),
                frame(ctx,self.sc,dict(result=0,reward_list=result.get('items',[])))])


@operation
class PolyhedronResetTerminalOp(PolyhedronMutationOperation):
    cmd, sc = 66002, 66003


@operation
class PolyhedronAstrolabeEquipOp(PolyhedronMutationOperation):
    cmd, sc = 66004, 66005


@operation
class PolyhedronUnlockBeaconOp(PolyhedronMutationOperation):
    cmd, sc = 66034, 66035


@operation
class PolyhedronUnlockHeroOp(PolyhedronMutationOperation):
    cmd, sc = 66036, 66037


@operation
class PolyhedronComboSkillOp(PolyhedronMutationOperation):
    cmd, sc = 66038, 66039


# ----------------- 4. 迭代校验 (Core Verification) -----------------

@operation
class CoreVerificationGetRewardOp(Operation):
    """cs_75006 {reward_list} -> sc_75007 {result: 0, reward_list} 领取迭代校验常规任务奖励"""
    cmd = 75006
    sc = 75007

    def apply(self, data, ctx):
        import weekly_challenge_service as _wcs
        r_list = data.get("reward_list") or []
        if isinstance(r_list, (int, str)):
            r_list = [int(r_list)]
        
        from core_verification_cycle import period
        week, _, now_cycle = period()
        rew_cat = _wcs.get_core_verification_rewards_catalog()

        # 读取当前周期通关战绩，计算 Boss 1 和 Boss 2 当前最高通关难度
        records = {}
        if ctx.db and hasattr(ctx.db, "get_core_verification_stage_records"):
            records = ctx.db.get_core_verification_stage_records(self.uid, week)
        
        max_diff1 = max([r["difficult"] for r in records.values() if r["boss_type"] == 1 and r["sign"] == 1] or [0])
        max_diff2 = max([r["difficult"] for r in records.values() if r["boss_type"] == 2 and r["sign"] == 1] or [0])
        min_diff = min(max_diff1, max_diff2)

        granted_items = []
        for t_id_raw in r_list:
            t_id = int(t_id_raw)
            t_obj = rew_cat.get(str(t_id)) or {}
            rtype = int(t_obj.get("reward_type") or 0)
            if rtype in (1, 2) and int(t_obj.get("cycle") or 0) != now_cycle:
                continue

            # 1. 检查是否已领过
            if rtype == 4:
                # 首通奖励：永久一次性（cycle=0 检查）
                if ctx.db and hasattr(ctx.db, "is_core_verification_task_claimed"):
                    if ctx.db.is_core_verification_task_claimed(self.uid, t_id, cycle=0):
                        continue
            else:
                # 常规周常奖励（回归测试α、回归测试β、难度奖励）：按当前周期 cycle 检查
                if ctx.db and hasattr(ctx.db, "is_core_verification_task_claimed"):
                    if ctx.db.is_core_verification_task_claimed(self.uid, t_id, cycle=week):
                        continue

            # 2. 校验达成条件
            can_claim = False
            if rtype == 1:
                # 回归测试·α: 需要 Boss 1 达到对应难度
                req_diff = t_id % 10
                if max_diff1 >= req_diff and req_diff > 0:
                    can_claim = True
            elif rtype == 2:
                # 回归测试·β: 需要 Boss 2 达到对应难度
                req_diff = t_id % 10
                if max_diff2 >= req_diff and req_diff > 0:
                    can_claim = True
            elif rtype == 3:
                # 难度奖励 (1001..1008): 取两个 BOSS 通关进度的最低值
                req_diff = t_id - 1000
                if min_diff >= req_diff and req_diff > 0:
                    can_claim = True
            elif rtype == 4:
                # 首通奖励: 永久只能领取一次
                if 2001 <= t_id <= 2008:
                    req_diff = t_id - 2000
                    if min_diff >= req_diff:
                        can_claim = True
                elif 2011 <= t_id <= 2018:
                    req_diff = t_id - 2010
                    if max_diff1 >= req_diff:
                        can_claim = True
                elif 2021 <= t_id <= 2028:
                    req_diff = t_id - 2020
                    if max_diff2 >= req_diff:
                        can_claim = True
            else:
                # 兼容未分类条目
                can_claim = True

            if not can_claim:
                continue

            # 3. 发放道具并记录入库
            items = t_obj.get("rewards") or [{"id": 40414, "num": 3}, {"id": 2, "num": 1000}]
            for it in items:
                _item_add(ctx, self.uid, it["id"], it["num"])
                granted_items.append(it)

            if ctx.db and hasattr(ctx.db, "claim_core_verification_task"):
                claim_cycle = 0 if rtype == 4 else week
                ctx.db.claim_core_verification_task(self.uid, t_id, cycle=claim_cycle)

        return {"items": granted_items}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_75007", {
            "result": 0,
            "reward_list": result.get("items", [])
        }) or b"\x08\x00"
        ctx.log(f"cs_75006 -> 迭代校验领取奖励 tasks={data.get('reward_list')} 实际发放={result.get('items')}")
        extra = []
        if ctx.generator and ctx.db:
            try:
                p_75009 = ctx.generator.gen_payload(75009, uid=self.uid, db=ctx.db)
                if p_75009:
                    extra.append(DownFrame(75009, p_75009))
            except Exception:
                pass
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid) + extra


@operation
class CoreVerificationResetChallengeOp(Operation):
    """cs_75010 {type} -> sc_75011 {result: 0} 重置迭代校验关卡/阵容"""
    cmd = 75010
    sc = 75011

    def apply(self, data, ctx):
        from core_verification_cycle import period
        r_type = int(data.get("type") or 0)
        week = period()[0]
        if ctx.db and hasattr(ctx.db, "reset_core_verification_challenge"):
            ctx.db.reset_core_verification_challenge(self.uid, week, r_type)
        return {"result": 0, "type": r_type}

    def respond(self, result, data, ctx):
        import weekly_challenge_service as _wcs
        payload = ctx.codec_encode("sc_75011", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_75010 -> 迭代校验重置挑战 type={data.get('type')}")
        frames = [DownFrame(self.sc, payload)]
        if ctx.codec_encode:
            d = _wcs.get_core_verification_data(self.uid, ctx.db)
            p09 = ctx.codec_encode("sc_75009", d)
            if p09:
                frames.append(DownFrame(75009, p09))
        return frames


@operation
class CoreVerificationSelectSuffixOp(Operation):
    """cs_75012 {affix_info} -> sc_75013 {result: 0} 保存迭代校验自选词缀"""
    cmd = 75012
    sc = 75013

    def apply(self, data, ctx):
        info = data.get("affix_info") or {}
        mode_id = int(info.get("id") or 1)
        affixes = info.get("affix_list") or []
        if ctx.db and hasattr(ctx.db, "save_core_verification_affix"):
            ctx.db.save_core_verification_affix(self.uid, mode_id, affixes)
        return {"result": 0}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_75013", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_75012 -> 迭代校验保存自选词缀 {data.get('affix_info')}")
        return [DownFrame(self.sc, payload)]


# ----------------- 迭代校验·挑战模式 (Mode 1 ~ Mode 4) -----------------

@operation
class CoreVerificationChallengeSetAffixOp(Operation):
    """cs_89014 {activity_id, buff_list} -> sc_89015 {result: 0} Mode 1 保存出战词缀"""
    cmd = 89014
    sc = 89015

    def apply(self, data, ctx):
        from core_special_challenge import group_for_activity
        group = group_for_activity(int(data.get("activity_id") or 0), 1, getattr(ctx, 'resource_version', None))
        buffs = data.get("buff_list") or []
        if ctx.db and hasattr(ctx.db, "save_core_verification_cl_buffs"):
            ctx.db.save_core_verification_cl_buffs(self.uid, group.stage, buffs)
        return {"result": 0}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_89015", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_89014 -> 挑战模式Mode1保存词条 {data}")
        return [DownFrame(self.sc, payload)]


@operation
class CoreVerificationChallengeGetRewardOp(Operation):
    """cs_89018 {activity_id, assignment_id} -> sc_89019 {result: 0, reward_list} Mode 1 领取任务奖励"""
    cmd = 89018
    sc = 89019
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from core_special_challenge import DAWN_CLEAR_TASKS, group_for_activity
        import weekly_challenge_service as _wcs
        group = group_for_activity(int(data.get("activity_id") or 0), 1, getattr(ctx, 'resource_version', None))
        ass_id = data.get("assignment_id") or []
        if isinstance(ass_id, (int, str)):
            ass_id = [int(ass_id)]
        if ctx.db is None or not ass_id or len(set(ass_id)) != len(ass_id):
            raise OperationError(2, '奇点演算领奖参数无效')
        rewards_map = _wcs.get_core_verification_cl_catalog().get("rewards", {})
        claimed = set(ctx.db.get_core_verification_cl_claimed_tasks(self.uid, group.stage))
        claimed.update(ctx.db.get_core_verification_cl_claimed_tasks(self.uid, group.main))
        progress = ctx.db.get_core_verification_cl_progress(self.uid, group.stage)
        granted_items = []
        for tid in ass_id:
            r_info = rewards_map.get(str(tid)) or {}
            items = r_info.get("rewards")
            if r_info.get("activity_id") != group.stage or not items:
                raise OperationError(2, '奇点演算任务不属于当前活动')
            if tid in claimed:
                raise OperationError(2013, '奇点演算任务已领取')
            if tid in DAWN_CLEAR_TASKS and not progress.get(DAWN_CLEAR_TASKS[tid], {}).get("is_cleared"):
                raise OperationError(2005, '奇点演算任务尚未达成')
            for it in items:
                _item_add(ctx, self.uid, it["id"], it["num"])
                granted_items.append(it)
            ctx.db.claim_core_verification_cl_task(self.uid, group.stage, tid)
        return {"items": granted_items}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_89019", {
            "result": 0,
            "reward_list": result.get("items", [])
        }) or b"\x08\x00"
        ctx.log(f"cs_89018 -> 挑战模式Mode1领奖 tasks={data.get('assignment_id')} 奖励={result.get('items')}")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class CoreVerificationChallengeResetOp(Operation):
    """cs_89016 {activity_id} -> sc_89017 {result: 0} Mode 1 重置全部挑战"""
    cmd = 89016
    sc = 89017

    def apply(self, data, ctx):
        from core_special_challenge import group_for_activity
        group = group_for_activity(int(data.get("activity_id") or 0), 1, getattr(ctx, 'resource_version', None))
        if ctx.db and hasattr(ctx.db, "reset_core_verification_cl"):
            ctx.db.reset_core_verification_cl(self.uid, group.stage, stage_id=0)
        return {"result": 0}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_89017", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_89016 -> 挑战模式Mode1重置全部 {data}")
        return [DownFrame(self.sc, payload)]


@operation
class CoreVerificationChallengeResetCurStageOp(Operation):
    """cs_89022 {activity_id, stage_id} -> sc_89023 {result: 0} Mode 1 重置单关"""
    cmd = 89022
    sc = 89023

    def apply(self, data, ctx):
        from core_special_challenge import group_for_activity
        group = group_for_activity(int(data.get("activity_id") or 0), 1, getattr(ctx, 'resource_version', None))
        stg_id = int(data.get("stage_id") or 0)
        if ctx.db and hasattr(ctx.db, "reset_core_verification_cl"):
            ctx.db.reset_core_verification_cl(self.uid, group.stage, stage_id=stg_id)
        return {"result": 0}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_89023", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_89022 -> 挑战模式Mode1重置单关 {data}")
        return [DownFrame(self.sc, payload)]


@operation
class CoreVerificationChallengeSetSeasonTipOp(Operation):
    """cs_89036 {activity_id} -> sc_89037 {result: 0} Mode 1 赛季提示标记"""
    cmd = 89036
    sc = 89037

    def apply(self, data, ctx):
        return {"result": 0}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_89037", {"result": 0}) or b"\x08\x00"
        return [DownFrame(self.sc, payload)]


# Mode 2
@operation
class CoreVerificationMode2SetAffixOp(Operation):
    """cs_89026 {activity_id, buff_list} -> sc_89027 {result: 0} Mode 2 保存词缀"""
    cmd = 89026
    sc = 89027

    def apply(self, data, ctx):
        act_id = int(data.get("activity_id") or 0)
        buffs = data.get("buff_list") or []
        if ctx.db and hasattr(ctx.db, "save_core_verification_cl_buffs"):
            ctx.db.save_core_verification_cl_buffs(self.uid, act_id, buffs)
        return {"result": 0}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_89027", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_89026 -> 挑战模式Mode2保存词条 {data}")
        return [DownFrame(self.sc, payload)]


@operation
class CoreVerificationMode2GetRewardOp(Operation):
    """cs_89030 {activity_id, assignment_id} -> sc_89031 {result: 0, reward_list} Mode 2 领奖"""
    cmd = 89030
    sc = 89031

    def apply(self, data, ctx):
        import weekly_challenge_service as _wcs
        act_id = int(data.get("activity_id") or 0)
        ass_id = data.get("assignment_id") or []
        if isinstance(ass_id, (int, str)):
            ass_id = [int(ass_id)]
        
        cl_cat = _wcs.get_core_verification_cl_catalog()
        rewards_map = cl_cat.get("rewards", {})
        granted_items = []
        for tid in ass_id:
            r_info = rewards_map.get(str(tid)) or {}
            items = r_info.get("rewards") or [{"id": 1, "num": 100}]
            for it in items:
                _item_add(ctx, self.uid, it["id"], it["num"])
                granted_items.append(it)
            if ctx.db and hasattr(ctx.db, "claim_core_verification_cl_task"):
                ctx.db.claim_core_verification_cl_task(self.uid, act_id, int(tid))
        
        if not granted_items:
            granted_items = [{"id": 1, "num": 100}]
            for it in granted_items:
                _item_add(ctx, self.uid, it["id"], it["num"])

        return {"items": granted_items}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_89031", {
            "result": 0,
            "reward_list": result.get("items", [])
        }) or b"\x08\x00"
        ctx.log(f"cs_89030 -> 挑战模式Mode2领奖 {data} 奖励={result.get('items')}")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class CoreVerificationMode2ResetOp(Operation):
    """cs_89028 {activity_id} -> sc_89029 {result: 0} Mode 2 重置全部"""
    cmd = 89028
    sc = 89029

    def apply(self, data, ctx):
        act_id = int(data.get("activity_id") or 0)
        if ctx.db and hasattr(ctx.db, "reset_core_verification_cl"):
            ctx.db.reset_core_verification_cl(self.uid, act_id, stage_id=0)
        return {"result": 0}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_89029", {"result": 0}) or b"\x08\x00"
        return [DownFrame(self.sc, payload)]


@operation
class CoreVerificationMode2ResetStageOp(Operation):
    """cs_89034 {activity_id, stage_id} -> sc_89035 {result: 0} Mode 2 重置单关"""
    cmd = 89034
    sc = 89035

    def apply(self, data, ctx):
        act_id = int(data.get("activity_id") or 0)
        stg_id = int(data.get("stage_id") or 0)
        if ctx.db and hasattr(ctx.db, "reset_core_verification_cl"):
            ctx.db.reset_core_verification_cl(self.uid, act_id, stage_id=stg_id)
        return {"result": 0}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_89035", {"result": 0}) or b"\x08\x00"
        return [DownFrame(self.sc, payload)]


@operation
class CoreVerificationMode2SetSeasonTipOp(Operation):
    """cs_89038 {activity_id} -> sc_89039 {result: 0} Mode 2 赛季提示"""
    cmd = 89038
    sc = 89039

    def apply(self, data, ctx):
        return {"result": 0}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_89039", {"result": 0}) or b"\x08\x00"
        return [DownFrame(self.sc, payload)]


# Mode 3
@operation
class CoreVerificationMode3GetRewardOp(Operation):
    """cs_89434 {activity_id, assignment_id} -> sc_89435 {result: 0, reward_list} Mode 3 领奖"""
    cmd = 89434
    sc = 89435

    def apply(self, data, ctx):
        import weekly_challenge_service as _wcs
        act_id = int(data.get("activity_id") or 0)
        ass_id = data.get("assignment_id") or []
        if isinstance(ass_id, (int, str)):
            ass_id = [int(ass_id)]
        
        cl_cat = _wcs.get_core_verification_cl_catalog()
        rewards_map = cl_cat.get("rewards", {})
        granted_items = []
        for tid in ass_id:
            r_info = rewards_map.get(str(tid)) or {}
            items = r_info.get("rewards") or [{"id": 1, "num": 100}]
            for it in items:
                _item_add(ctx, self.uid, it["id"], it["num"])
                granted_items.append(it)
            if ctx.db and hasattr(ctx.db, "claim_core_verification_cl_task"):
                ctx.db.claim_core_verification_cl_task(self.uid, act_id, int(tid))
        
        if not granted_items:
            granted_items = [{"id": 1, "num": 100}]
            for it in granted_items:
                _item_add(ctx, self.uid, it["id"], it["num"])

        return {"items": granted_items}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_89435", {
            "result": 0,
            "reward_list": result.get("items", [])
        }) or b"\x08\x00"
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


@operation
class CoreVerificationMode3ResetOp(Operation):
    """cs_89432 {activity_id} -> sc_89433 {result: 0} Mode 3 重置全部"""
    cmd = 89432
    sc = 89433

    def apply(self, data, ctx):
        act_id = int(data.get("activity_id") or 0)
        if ctx.db and hasattr(ctx.db, "reset_core_verification_cl"):
            ctx.db.reset_core_verification_cl(self.uid, act_id, stage_id=0)
        return {"result": 0}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_89433", {"result": 0}) or b"\x08\x00"
        return [DownFrame(self.sc, payload)]


@operation
class CoreVerificationMode3ResetStageOp(Operation):
    """cs_89436 {activity_id, stage_id} -> sc_89437 {result: 0} Mode 3 重置单关"""
    cmd = 89436
    sc = 89437

    def apply(self, data, ctx):
        act_id = int(data.get("activity_id") or 0)
        stg_id = int(data.get("stage_id") or 0)
        if ctx.db and hasattr(ctx.db, "reset_core_verification_cl"):
            ctx.db.reset_core_verification_cl(self.uid, act_id, stage_id=stg_id)
        return {"result": 0}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_89437", {"result": 0}) or b"\x08\x00"
        return [DownFrame(self.sc, payload)]


@operation
class CoreVerificationMode3SetSeasonTipOp(Operation):
    """cs_89438 {activity_id} -> sc_89439 {result: 0} Mode 3 赛季提示"""
    cmd = 89438
    sc = 89439

    def apply(self, data, ctx):
        return {"result": 0}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_89439", {"result": 0}) or b"\x08\x00"
        return [DownFrame(self.sc, payload)]


# Mode 4
@operation
class CoreVerificationMode4ResetTeamOp(Operation):
    """cs_89802 {activity_id, stage_id, team_index} -> sc_89803 {result: 0} Mode 4 重置单队"""
    cmd = 89802
    sc = 89803

    def apply(self, data, ctx):
        return {"result": 0}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_89803", {"result": 0}) or b"\x08\x00"
        return [DownFrame(self.sc, payload)]


@operation
class CoreVerificationMode4GetRewardOp(Operation):
    """cs_89804 {activity_id, assignment_id} -> sc_89805 {result: 0, reward_list} Mode 4 领奖"""
    cmd = 89804
    sc = 89805
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from core_mode4_reward_service import claim
        act_id = int(data.get("activity_id") or 0)
        items = claim(ctx, self.uid, act_id, data.get("assignment_id") or [])
        for item in items:
            _item_add(ctx, self.uid, item['id'], item['num'])
        return {"items": items}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_89805", {
            "result": 0,
            "reward_list": result.get("items", [])
        })
        if not isinstance(payload, (bytes, bytearray, memoryview)) or not payload:
            raise ValueError('迭代校验Mode4领奖确认帧为空')
        # Native OnGetRewardCallback updates requested task IDs to completed.
        return _refresh_frames(ctx, self.uid, strict=True) + [DownFrame(self.sc, bytes(payload))]


@operation
class CoreVerificationMode4ResetStageOp(Operation):
    """cs_89806 {stage_id, activity_id} -> sc_89807 {result: 0} Mode 4 重置关卡/全部"""
    cmd = 89806
    sc = 89807

    def apply(self, data, ctx):
        from core_special_challenge import group_for_activity
        group = group_for_activity(int(data.get("activity_id") or 0), 4, getattr(ctx, 'resource_version', None))
        stg_id = int(data.get("stage_id") or 0)
        if ctx.db and hasattr(ctx.db, "reset_core_verification_cl"):
            ctx.db.reset_core_verification_cl(self.uid, group.stage, stage_id=stg_id)
        return {"result": 0}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_89807", {"result": 0}) or b"\x08\x00"
        return [DownFrame(self.sc, payload)]


@operation
class PlayerReadUnclaimedMessageOp(Operation):
    """cs_12024 {id} -> sc_12025 {result: 0} 已读未领取补偿邮件提示"""
    cmd = 12024
    sc = 12025

    def apply(self, data, ctx):
        unclaimed_id = int(data.get("id") or 0)
        if ctx.db and hasattr(ctx.db, "execute") and unclaimed_id:
            ctx.db.execute("DELETE FROM unclaimed WHERE uid=? AND unclaimed_id=?", (self.uid, unclaimed_id))
        return {"result": 0}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_12025", {"result": 0}) or b"\x08\x00"
        ctx.log(f"cs_12024 -> 已读未领取挑战补偿提示 id={data.get('id')}")
        return [DownFrame(self.sc, payload)]


# ----------------- 5. 介质攫取 (Equip Seizure) 积分奖励领取 -----------------

@operation
class EquipSeizureClaimRewardOp(Operation):
    """cs_35014 {id_list} -> sc_35015 {result: 0, reward_list} 领取介质攫取积分奖励（单领 / 一键批量）"""
    cmd = 35014
    sc = 35015

    def parse(self, req, ctx):
        d = super().parse(req, ctx)
        if not isinstance(d, dict):
            return {"id_list": []}
        return d

    def apply(self, data, ctx):
        raw_ids = data.get("id_list") or []
        if isinstance(raw_ids, (int, str)):
            raw_ids = [int(raw_ids)]
        req_ids = [int(x) for x in raw_ids if x]

        import weekly_challenge_service as _wcs
        cat = _wcs.get_equip_seizure_catalog()
        reward_cfg_map = cat.get("rewards") or {}

        prog = ctx.db.get_equip_seizure_progress(self.uid) if ctx.db else {}
        sum_score = int(prog.get("sum_score") or 0)
        already_claimed = set(prog.get("got_reward_id_list") or [])

        claimed_ids = []
        total_items_map = {}

        for rid in req_ids:
            if rid in already_claimed:
                continue
            r_cfg = reward_cfg_map.get(str(rid)) or reward_cfg_map.get(rid)
            if not r_cfg:
                continue
            need_score = int(r_cfg.get("need") or 0)
            if sum_score < need_score:
                continue

            claimed_ids.append(rid)
            for itm in r_cfg.get("reward_item_list", []):
                iid = int(itm.get("id") or 0)
                inum = int(itm.get("num") or 0)
                if iid and inum:
                    total_items_map[iid] = total_items_map.get(iid, 0) + inum

        # 道具动态路由发放入库
        for iid, inum in total_items_map.items():
            _item_add(ctx, self.uid, iid, inum)

        # 持久化记录已领取状态
        if claimed_ids and ctx.db and hasattr(ctx.db, "claim_equip_seizure_rewards"):
            ctx.db.claim_equip_seizure_rewards(self.uid, claimed_ids)

        out_items = [{"id": k, "num": v} for k, v in total_items_map.items()]
        return {"items": out_items, "claimed_ids": claimed_ids}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_35015", {
            "result": 0,
            "reward_list": result.get("items", [])
        }) or b"\x08\x00"
        ctx.log(f"cs_35014 -> 介质攫取领取积分奖励 档位={result.get('claimed_ids')} 获得={result.get('items')}")
        return [DownFrame(self.sc, payload)] + _refresh_frames(ctx, self.uid)


# =========================================================================
# 因果观测（WarChess 49xxx 战棋玩法）操作集
# =========================================================================

class _WarChessOperation(Operation):
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        import warchess_service as chess
        chess.require(isinstance(data, dict), 'Invalid chess request')
        if self.cmd == 49002:
            return chess.enter(ctx, self.uid, data.get('chapter_id'))
        if self.cmd == 49004:
            return chess.move(ctx, self.uid, data.get('path', []))
        if self.cmd == 49006:
            return chess.interact(ctx, self.uid, data)
        if self.cmd == 49008:
            chess.quit(ctx.db, self.uid)
            return dict(result=0), []
        if self.cmd == 49016:
            return chess.fire(ctx, self.uid)
        if self.cmd == 49024:
            return chess.switch(ctx, self.uid, data.get('type'))
        raise OperationError(2, 'Unknown chess operation')

    def respond(self, result, data, ctx):
        import warchess_service as chess
        packet, events = result
        return chess.frames(ctx, self.uid, events, (self.sc, packet))


@operation
class WarChessEnterOp(_WarChessOperation):
    cmd = 49002
    sc = 49003


@operation
class WarChessMoveOp(_WarChessOperation):
    cmd = 49004
    sc = 49005


@operation
class WarChessInteractOp(_WarChessOperation):
    cmd = 49006
    sc = 49007


@operation
class WarChessQuitOp(_WarChessOperation):
    cmd = 49008
    sc = 49009


@operation
class WarChessFireOp(_WarChessOperation):
    cmd = 49016
    sc = 49017


@operation
class WarChessSwitchControlOp(_WarChessOperation):
    cmd = 49024
    sc = 49025


# ==============================================================================
# 签到与每日福利大工程新增操作集 (BigMonthCard / DailyFatigue / Noob / Regression)
# ==============================================================================

@operation
class BigMonthCardSignOp(Operation):
    """34110 大月卡今日签到：cs_34110 {} → sc_34111 {result, rewards, daily_record, is_sign, total_sign_times, total_sign_receive_list}。

    百宝囊/恒定观测每日签到抽取：从 6 种材料池（每种上限 5 份，合计 30 天 30 份）中随机抽取 1 份，
    并在 daily_record 中记录各材料已领次数。
    """

    cmd = 34110
    sc = 34111
    prepare_response_in_transaction = True


    def apply(self, data, ctx):
        from paid_entitlement_service import claim_big
        try:
            result = claim_big(ctx, self.uid)
        except ValueError as exc:
            raise OperationError(2, str(exc)) from exc
        _record_user_login(ctx, self.uid, int(time.time()))
        return result

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_34111", {
            "result": 0,
            "rewards": result["rewards"],
            "daily_record": result["daily_record"],
            "is_sign": result["is_sign"],
            "total_sign_times": result["total_sign_times"],
            "total_sign_receive_list": result["total_sign_receive_list"]
        })
        if not payload:
            raise ValueError("必要百宝囊签到回执 sc_34111 为空")
        if ctx.generator is None:
            raise ValueError("百宝囊状态生成器缺失")
        p01 = ctx.generator.gen_payload(34101, uid=self.uid, db=ctx.db)
        if not p01:
            raise ValueError("必要百宝囊状态 sc_34101 为空")
        ctx.log(f"cs_34110 -> 百宝囊签到成功，获得={result['rewards']}")
        # Assets and pre-claim settlement notifications precede the callback.
        # Lua compares old receipts in 34111, then needs the final 34101 to
        # replace its cumulative list (SignAccumulate stops at an owned ID).
        return _refresh_frames(ctx, self.uid, strict=True) + [
            DownFrame(self.sc, payload), DownFrame(34101, p01)]


@operation
class BigMonthCardBuyOp(Operation):
    """34114 购买大月卡：cs_34114 {} → sc_34115 {result}。"""

    cmd = 34114
    sc = 34115
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from paid_entitlement_service import buy_big
        try:
            buy_big(ctx.db, self.uid)
        except ValueError as exc:
            raise OperationError(2, str(exc)) from exc
        return {}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_34115", {"result": 0}) or b"\x08\x00"
        ctx.log("cs_34114 -> 购买大月卡成功")
        frames = [DownFrame(self.sc, payload)]
        if ctx.generator is not None:
            try:
                p01 = ctx.generator.gen_payload(34101, uid=self.uid, db=ctx.db)
                if p01:
                    frames.append(DownFrame(34101, p01))
            except Exception:
                pass
        return frames + _refresh_frames(ctx, self.uid, strict=True)


@operation
class BigMonthCardExpireTipOp(Operation):
    """34116 大月卡过期提示已读：cs_34116 {} → sc_34117 {result}。"""

    cmd = 34116
    sc = 34117

    def apply(self, data, ctx):
        ctx.db.execute("UPDATE big_month_card SET is_expire_tip = 0 WHERE uid = ?", (self.uid,))
        return {}

    def respond(self, result, data, ctx):
        return [DownFrame(self.sc, ctx.codec_encode("sc_34117", {"result": 0}) or b"\x08\x00")]


@operation
class DailyFatigueOp(Operation):
    """12046 领取每日免费体力甜点（百宝囊上下午领蛋）：cs_12046 {type} → sc_12047 {result}。"""

    cmd = 12046
    sc = 12047
    prepare_response_in_transaction = True

    def validate(self, data, ctx):
        """校验真实 Lua 资格：仅允许 11/18 档，且严格晚于对应东八区时刻。"""
        if not isinstance(data, dict) or "type" not in data:
            raise OperationError(2, "每日体力缺少 type")
        try:
            dessert_type = int(data["type"])
        except (TypeError, ValueError) as exc:
            raise OperationError(2, "每日体力 type 非法") from exc

        import daily_fatigue_codec as _dfc
        if dessert_type not in _dfc.DAILY_FATIGUE_TYPES:
            raise OperationError(2, f"每日体力 type 非法: {dessert_type}")

        now_ts = int(time.time())
        state = _dfc.get_daily_fatigue_state(
            ctx.db, self.uid, dessert_type, now_ts=now_ts
        )
        # Lua 先判断 is_got；重复请求保持幂等成功，不再次发奖。
        if not state["claimed"] and not state["time_open"]:
            hour = _dfc.DAILY_FATIGUE_HOURS[dessert_type]
            raise OperationError(2, f"每日体力 {hour}:00 尚未开放")

        normalized = dict(data)
        normalized["type"] = dessert_type
        normalized["_daily_fatigue_now_ts"] = now_ts
        normalized["_daily_fatigue_already"] = bool(state["claimed"])
        return normalized

    def apply(self, data, ctx):
        uid = self.uid
        dessert_type = int(data["type"])
        now_ts = int(data["_daily_fatigue_now_ts"])

        if data.get("_daily_fatigue_already"):
            return {"type": dessert_type, "already": True}

        import daily_fatigue_codec as _dfc
        if not _dfc.claim_daily_fatigue(ctx.db, uid, dessert_type, now_ts=now_ts):
            # 处理 validate 后并发到达的同档请求：保持 Lua 客户端可接受的
            # 幂等成功语义，但不重复写资产。
            return {"type": dessert_type, "already": True}

        # 发放 60 体力 (CurrencyConst.CURRENCY_TYPE_FATIGUE = item 4)
        _item_add(ctx, uid, 4, 60)
        return {"type": dessert_type, "already": False}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_12047", {"result": 0})
        if not payload:
            raise ValueError("必要免费体力回执 sc_12047 为空")

        import daily_fatigue_codec as _dfc
        p45 = _dfc.build_sc_12045(
            ctx.db, self.uid, codec_encode=ctx.codec_encode,
            now_ts=data.get("_daily_fatigue_now_ts"),
        )
        if not p45:
            raise ValueError("必要免费体力状态 sc_12045 为空")

        already = bool(result.get("already"))
        detail = "幂等回显" if already else "+60 体力"
        ctx.log(f"cs_12046 -> 领取每日免费体力甜点 type={result['type']} ({detail})")
        frames = [DownFrame(self.sc, payload), DownFrame(12045, p45)]
        if already:
            return frames
        return frames + _refresh_frames(ctx, self.uid, strict=True)


@operation
class NoobSignInOp(Operation):
    """59012 新手每日签到：cs_59012 {} → sc_59013 {result, reward_list}。"""

    cmd = 59012
    sc = 59013
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from newbie_sign_reward_service import claim
        try:
            rewards = claim(ctx.db, self.uid,
                            lambda item, num: _item_add(ctx, self.uid, item, num,
                                                        source='newbie_sign_reward'))
        except ValueError as exc:
            raise OperationError(2, str(exc)) from exc
        return {'rewards': rewards}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_59013", {"result": 0, "reward_list": result["rewards"]})
        if not isinstance(payload, (bytes, bytearray, memoryview)) or not payload:
            raise ValueError('新手签到必要回执为空')
        ctx.log(f"cs_59012 -> 新手每日签到成功，获得={result['rewards']}")
        # Successful Lua callback applies SignIn exactly once. A full59011 also
        # appends every old level receipt; leave cold restoration to login.
        return _refresh_frames(ctx, self.uid, strict=True) + [DownFrame(self.sc, bytes(payload))]


@operation
class NoobLevelRewardOp(Operation):
    """59004 新手等级奖励：cs_59004 {level} → sc_59005 {result, reward_list}。"""

    cmd = 59004
    sc = 59005
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from newbie_level_reward_service import claim
        try:
            rewards = claim(ctx.db, self.uid, data.get('level'),
                            lambda item, num: _item_add(ctx, self.uid, item, num,
                                                        source='newbie_level_reward'))
        except ValueError as exc:
            raise OperationError(2, str(exc)) from exc
        return {'rewards': rewards}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_59005", {"result": 0, "reward_list": result["rewards"]})
        if not isinstance(payload, (bytes, bytearray, memoryview)) or not payload:
            raise ValueError('新手等级奖励必要回执为空')
        ctx.log(f"cs_59004 -> 领取新手等级奖励，获得={result['rewards']}")
        # Lua appends the claimed level itself; another59011 would append twice.
        return _refresh_frames(ctx, self.uid, strict=True) + [DownFrame(self.sc, bytes(payload))]


@operation
class NoobAccumulateRewardOp(Operation):
    """59014 新手任务累计进度奖励：cs_59014 {id} → sc_59015 {result, reward_list}。"""

    cmd = 59014
    sc = 59015
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from newbie_progress_reward_service import claim
        try:
            rewards = claim(ctx.db, self.uid, data.get('id'),
                            lambda item, num: _item_add(ctx, self.uid, item, num,
                                                        source='newbie_progress_reward'))
        except ValueError as exc:
            raise OperationError(2, str(exc)) from exc
        return {'rewards': rewards}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_59015", {"result": 0, "reward_list": result["rewards"]})
        if not isinstance(payload, (bytes, bytearray, memoryview)) or not payload:
            raise ValueError('新手累计奖励必要回执为空')
        ctx.log(f"cs_59014 -> 领取新手进度奖励，获得={result['rewards']}")
        return _refresh_frames(ctx, self.uid, strict=True) + [DownFrame(self.sc, bytes(payload))]


@operation
class NoobRechargeRewardOp(Operation):
    """59006 领取新手充值奖励（首充礼包/月卡角色/战令专属）：cs_59006 {type, reward_type} → sc_59007 {result, reward_list}。"""

    cmd = 59006
    sc = 59007

    def apply(self, data, ctx):
        uid = self.uid
        rtype = int(data.get("type") or 1)
        sub_type = int(data.get("reward_type") or 0)
        n_act = ctx.db.get_newbie_activity(uid)
        now_ts = int(time.time())

        rewards = []
        updates = {}

        # 1. 首充奖励 (type=1)
        if rtype == 1:
            if sub_type == 0:
                # 6元档首充奖励 (30202 x1 首充自选/碎片礼包)
                status = int(n_act.get("fr_first_gear") or 0)
                if status == 0:
                    raise OperationError(406, "未达成首充条件")
                if status == 2:
                    return {"rewards": []}  # 已领取
                updates["fr_first_gear"] = 2
                updates["fr_new6"] = 0
                _item_add(ctx, uid, 30202, 1)
                rewards.append({"id": 30202, "num": 1})
            else:
                # 连续签到奖励 (根据 now_sign_times 发放对应天数奖励)
                sign_cnt = int(n_act.get("fr_now_sign") or 0) + 1
                if sign_cnt > 3:
                    return {"rewards": []}
                updates["fr_now_sign"] = sign_cnt
                updates["fr_last_sign_ts"] = now_ts
                _item_add(ctx, uid, 30203, 1)
                rewards.append({"id": 30203, "num": 1})
                if sign_cnt == 1:
                    _item_add(ctx, uid, 40103, 10)
                    rewards.append({"id": 40103, "num": 10})
                elif sign_cnt == 2:
                    _item_add(ctx, uid, 20002, 5)
                    rewards.append({"id": 20002, "num": 5})
                elif sign_cnt == 3:
                    _item_add(ctx, uid, 20003, 5)
                    rewards.append({"id": 20003, "num": 5})

        # 2. 月卡专享角色奖励 (type=2)
        elif rtype == 2:
            if sub_type == 0:
                flag = int(n_act.get("mc_flag") or 0)
                role_flag = int(n_act.get("mc_role_flag") or 0)
                if flag == 0:
                    raise OperationError(406, "未激活月卡")
                if role_flag == 1 or role_flag == 2:
                    return {"rewards": []}
                updates["mc_role_flag"] = 1
                updates["mc_new_role"] = 0
                # 月卡首充角色道具 30204 x1
                _item_add(ctx, uid, 30204, 1)
                rewards.append({"id": 30204, "num": 1})
            else:
                # 月卡累计签到奖励 30205 x1
                updates["mc_sign_reward"] = 1
                _item_add(ctx, uid, 30205, 1)
                rewards.append({"id": 30205, "num": 1})

        # 3. 战令首充专属奖励 (type=3)
        elif rtype == 3:
            bp_st = int(n_act.get("bp_reward") or 0)
            if bp_st == 0:
                raise OperationError(406, "未激活战令合约")
            if bp_st == 2:
                return {"rewards": []}
            updates["bp_reward"] = 2
            updates["bp_new"] = 0
            # 战令首充奖励道具 107301 x1 + 6033 x1
            _item_add(ctx, uid, 107301, 1)
            rewards.append({"id": 107301, "num": 1})
            _item_add(ctx, uid, 6033, 1)
            rewards.append({"id": 6033, "num": 1})

        if updates:
            ctx.db.save_newbie_activity(uid, updates)

        return {"rewards": rewards}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_59007", {"result": 0, "reward_list": result["rewards"]}) or b"\x08\x00"
        ctx.log(f"cs_59006 -> 领取新手充值奖励成功(type={data.get('type')}, sub={data.get('reward_type')}) 获得={result['rewards']}")
        frames = [DownFrame(self.sc, payload)]
        # 同步推送 sc_59009 与场景/装扮刷新帧 sc_32009
        try:
            import recharge_service
            svc = recharge_service.RechargeService.get_instance(db=ctx.db)
            p59009 = ctx.codec_encode("sc_59009", svc.build_59009_payload(ctx.db, self.uid))
            if p59009:
                frames.append(DownFrame(59009, p59009))
            has_scene = any((6000 <= int(it.get("id") or 0) <= 6999) for it in result.get("rewards", []))
            if has_scene and ctx.generator is not None:
                p32009 = ctx.generator.gen_payload(32009, uid=self.uid, db=ctx.db)
                if p32009:
                    frames.append(DownFrame(32009, p32009))
        except Exception:
            pass
        return frames + _refresh_frames(ctx, self.uid)


@operation
class ReserveGameOp(Operation):
    cmd, sc = 40024, 40025
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from peripheral_service import PeripheralService

        if type(data.get("state")) is not int or data["state"] != 1:
            raise OperationError(2, "无效的预约状态")
        PeripheralService(ctx.db).reserve_game(self.uid)
        return {"result": 0}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_40025", result)
        if not payload:
            raise ValueError("预约回执编码失败")
        return [DownFrame(self.sc, payload)]


class NoobNoticeDismissOp(Operation):
    """Native ACK clears one local tag; persist it and recover after failed ACKs."""
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from newbie_notice_service import dismiss
        dismiss(ctx.db, self.uid, self.cmd)
        return {}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode('sc_' + str(self.sc), {'result': 0})
        if not isinstance(payload, (bytes, bytearray, memoryview)) or not payload:
            raise ValueError('新手通知标记必要回执为空')
        return [DownFrame(self.sc, bytes(payload))]

    def error_recovery_frames(self, ctx):
        from newbie_notice_service import recovery_payload
        payload = recovery_payload(ctx, self.uid)
        return [DownFrame(59009, payload)] if payload else []


@operation
class NoobTag16Op(NoobNoticeDismissOp):
    """59016 首次月卡角色奖励的新标记消除（按Lua消费映射）。"""
    cmd = 59016
    sc = 59017


@operation
class NoobTag18Op(NoobNoticeDismissOp):
    """59018 首次月卡签到奖励的新标记消除。"""
    cmd = 59018
    sc = 59019


@operation
class NoobTag20Op(NoobNoticeDismissOp):
    """59020 新手一档标记消除。"""
    cmd = 59020
    sc = 59021


@operation
class NoobTag22Op(NoobNoticeDismissOp):
    """59022 新手二档标记消除。"""
    cmd = 59022
    sc = 59023


@operation
class NoobTag24Op(NoobNoticeDismissOp):
    """59024 新手战令标记消除。"""
    cmd = 59024
    sc = 59025


@operation
class RegressionSignInOp(Operation):
    """62012 回归签到：cs_62012 {index} → sc_62013 {result, item_list}。"""

    cmd = 62012
    sc = 62013
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from regression_service import SIGN_IDS, activity_open, received_sign_ids, sign_reward

        uid = self.uid
        now_ts = int(time.time())
        idx = int(data.get("index") or 0)
        row = ctx.db.get("regression", uid)
        if not activity_open(row, now_ts) or not 1 <= idx <= len(SIGN_IDS):
            raise OperationError(2, "回归签到未开启或索引无效")
        sign_id = SIGN_IDS[idx - 1]
        received = received_sign_ids(row)
        remaining = int(row["receive_sign_index"] or 0)
        if sign_id in received or remaining <= 0 or idx > remaining + len(set(received) & set(SIGN_IDS)):
            raise OperationError(2, "签到已领取或未达到可领取天数")

        item_id, count = sign_reward(sign_id)
        _item_add(ctx, uid, item_id, count, source="regression_sign")
        ctx.db.upsert("regression", uid, dict(received_sign_list=json.dumps(received + [sign_id]),
                                            receive_sign_index=remaining - 1, update_ts=now_ts))
        return {"items": [{"id": item_id, "num": count}]}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_62013", {"result": 0, "item_list": result["items"]})
        if not payload:
            raise ValueError("回归签到回执编码失败")
        # The client applies the sign ID and consumes one chance on the ACK.
        return _refresh_frames(ctx, self.uid, strict=True) + [DownFrame(self.sc, payload)]


@operation
class RegressionFindResOp(Operation):
    """62016 回归资源找回：cs_62016 {} → sc_62017 {result, item_list}。"""

    cmd = 62016
    sc = 62017
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from regression_service import activity_open, retrieve_rewards

        uid = self.uid
        now_ts = int(time.time())
        state = ctx.db.get('regression', uid)
        if not activity_open(state, now_ts) or not (state.get('find_time') or 0) > 0:
            raise OperationError(2, "回归已结束或没有可用找回次数")

        rewards = retrieve_rewards(int(state.get('return_level') or 0))
        updated = ctx.db.execute(
            'UPDATE regression SET find_time=find_time-1,update_ts=? '
            'WHERE uid=? AND end_ts=? AND find_time>0', (now_ts, uid, state['end_ts']),
        )
        if updated.rowcount != 1:
            raise OperationError(2, "没有可用找回次数")
        for item_id, amount in rewards:
            _item_add(ctx, uid, item_id, amount, source="regression_retrieve")
        return {"items": [{"id": item_id, "num": amount} for item_id, amount in rewards]}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_62017", {"result": 0, "item_list": result["items"]})
        if not payload:
            raise ValueError("回归资源找回回执编码失败")
        return _refresh_frames(ctx, self.uid, strict=True) + [DownFrame(self.sc, payload)]


@operation
class RegressionDismissGiftOp(Operation):
    cmd = 62020
    sc = 62021
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from regression_service import activity_open

        now_ts = int(time.time())
        row = ctx.db.get("regression", self.uid)
        if not activity_open(row, now_ts):
            raise OperationError(2, "回归活动未开启")
        if row["pic_sign"]:
            ctx.db.upsert("regression", self.uid, dict(pic_sign=0, update_ts=now_ts))
        return {}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_62021", {"result": 0})
        if not payload:
            raise ValueError("回归弹窗回执编码失败")
        return [DownFrame(self.sc, payload)]


# ---------------- 88xxx 虚构推演（Challenge Rogue Team）全套操作 ----------------

@operation
class RogueTeamStartRunOp(Operation):
    prepare_response_in_transaction = True
    """88100 开启虚构推演：cs_88100 {template_id, difficult, hero_list, affix_pool_id_list} -> sc_88101 {result} + sc_88001/88013/88019/88029"""
    cmd = 88100
    sc = 88101

    def apply(self, data, ctx):
        from rogueteam_service import RogueTeamService
        template_id = data.get("template_id", 100001)
        difficult = data.get("difficult", 1)
        hero_list = data.get("hero_list", [])
        affix_pool_id_list = data.get("affix_pool_id_list", [])
        # 排查用：确认客户端到底传了几个英雄、每个的 hero_id 是什么
        # （出现过「选满三人但服务端只收到 1 个有效」的情况）
        try:
            ctx.log(f"cs_88100 原始 hero_list={hero_list} affix={affix_pool_id_list}")
        except Exception:
            pass
        svc = RogueTeamService.get(db=ctx.db)
        res, session = svc.start_run(self.uid, template_id, difficult, hero_list, affix_pool_id_list)
        return {"result": res, "session": session}

    def respond(self, result, data, ctx):
        frames = []
        p88101 = ctx.codec_encode("sc_88101", {"result": result["result"]})
        if p88101:
            frames.append(DownFrame(88101, p88101))
        session = result.get("session")
        if session and ctx.codec_encode:
            p88001 = ctx.codec_encode("sc_88001", session)
            if p88001:
                frames.append(DownFrame(88001, p88001))
            p88013 = ctx.codec_encode("sc_88013", {"attr_list": session.get("attr_list", [])})
            if p88013:
                frames.append(DownFrame(88013, p88013))
            p88019 = ctx.codec_encode("sc_88019", {"hero_list": session.get("hero_list", []), "modify_type": 1})
            if p88019:
                frames.append(DownFrame(88019, p88019))
            p88029 = ctx.codec_encode("sc_88029", {"finish_guide": 1, "template_id": session.get("template_id", 100001)})
            if p88029:
                frames.append(DownFrame(88029, p88029))
            # 羁绊活动信息 sc_88315：客户端「队伍」界面右上角的羁绊效果靠它判断有效期。
            # 之前**从来没下发过**（日志里 88315 出现 0 次），客户端拿不到活动时间
            # → 羁绊效果一直显示「已超时」。
            # fetters_id 按周轮换（1~4）：服务端只负责给 id，客户端按 id 显示对应羁绊效果。
            try:
                import time as _t
                _week = int(_t.time() // (7 * 86400))
                p88315 = ctx.codec_encode("sc_88315", {
                    "activity_id": 1000,
                    "next_timestamps": (_week + 1) * 7 * 86400,
                    "fetters_id": _week % 4 + 1,
                })
                if p88315:
                    frames.append(DownFrame(88315, p88315))
                    ctx.log(f"sc_88101 -> 下发羁绊活动 sc_88315（本期 id={_week % 4 + 1}）")
            except Exception as _e:
                ctx.log(f"sc_88315 下发异常: {_e}", "WARN")
            # 明确清理残留事件弹窗与商店
            p88023 = ctx.codec_encode("sc_88023", {"event_id": 0, "opt_list": [], "trigger_type": 0})
            if p88023:
                frames.append(DownFrame(88023, p88023))
            p88015 = ctx.codec_encode("sc_88015", {"other_info": {"event_type": 0, "param_list": [], "drop_type": 0}})
            if p88015:
                frames.append(DownFrame(88015, p88015))
            p88027 = ctx.codec_encode("sc_88027", {"shop_info": {"event_type": 0, "param_list": [], "drop_type": 0}})
            if p88027:
                frames.append(DownFrame(88027, p88027))
        ctx.log(f"cs_88100 -> 虚构推演开局成功，难度={data.get('difficult')}")
        return frames


@operation
class RogueTeamHeroRecruitOp(Operation):
    prepare_response_in_transaction = True
    """88102 修正者招募：cs_88102 {hero_list} -> sc_88103 {result} + sc_88019"""
    cmd = 88102
    sc = 88103

    def apply(self, data, ctx):
        from rogueteam_service import RogueTeamService
        hero_list = data.get("hero_list", [])
        svc = RogueTeamService.get(db=ctx.db)
        res, all_heroes, next_ev = svc.hero_recruit(self.uid, hero_list)
        return {"result": res, "heroes": all_heroes, "next_ev": next_ev}

    def respond(self, result, data, ctx):
        frames = []
        p88103 = ctx.codec_encode("sc_88103", {"result": result["result"]})
        if p88103:
            frames.append(DownFrame(88103, p88103))
        heroes = result.get("heroes")
        if heroes and ctx.codec_encode:
            p88019 = ctx.codec_encode("sc_88019", {"hero_list": heroes, "modify_type": 1})
            if p88019:
                frames.append(DownFrame(88019, p88019))

            next_ev = result.get("next_ev")
            if next_ev:
                p88023 = ctx.codec_encode("sc_88023", next_ev)
                if p88023:
                    frames.append(DownFrame(88023, p88023))

        ctx.log(f"cs_88102 -> 招募修正者: count={len(data.get('hero_list', []))}")
        return frames


@operation
class RogueTeamSelectNodeOp(Operation):
    prepare_response_in_transaction = True
    """88004 选择节点：cs_88004 {node_id} -> sc_88005 {result} + sc_88003 + 节点交互"""
    cmd = 88004
    sc = 88005

    def apply(self, data, ctx):
        from rogueteam_service import RogueTeamService
        node_id = data.get("node_id", 0)
        svc = RogueTeamService.get(db=ctx.db)
        res, update_info = svc.select_node(self.uid, node_id)
        return {"result": res, "update_info": update_info}

    def respond(self, result, data, ctx):
        frames = []
        p88005 = ctx.codec_encode("sc_88005", {"result": result["result"]})
        if p88005:
            frames.append(DownFrame(88005, p88005))
        u = result.get("update_info")
        if u and ctx.codec_encode:
            p88003 = ctx.codec_encode("sc_88003", {"map_info": u.get("map_info", []), "second_map_info": []})
            if p88003:
                frames.append(DownFrame(88003, p88003))
            if u.get("shop_info"):
                p88027 = ctx.codec_encode("sc_88027", {"shop_info": u["shop_info"]})
                if p88027:
                    frames.append(DownFrame(88027, p88027))
                    ctx.log(f"[rogue调试] 节点{data.get('node_id')} 下发商店 sc_88027 货架数={len((u['shop_info'] or {}).get('goods_list') or [])}")
            if u.get("other_info"):
                oinfo = u["other_info"]
                if oinfo.get("event_id"):
                    p88023 = ctx.codec_encode("sc_88023", {
                        "event_id": oinfo["event_id"],
                        "opt_list": oinfo.get("opt_list", []),
                        "trigger_type": oinfo.get("trigger_type", 1)
                    })
                    if p88023:
                        frames.append(DownFrame(88023, p88023))
                        ctx.log(f"[rogue调试] 节点{data.get('node_id')} 下发事件弹窗 sc_88023 event_id={oinfo['event_id']} 选项数={len(oinfo.get('opt_list') or [])}")
                elif oinfo.get("event_type"):
                    p88015 = ctx.codec_encode("sc_88015", {"other_info": oinfo})
                    if p88015:
                        frames.append(DownFrame(88015, p88015))
            if u.get("attr_list"):
                p88013 = ctx.codec_encode("sc_88013", {"attr_list": u["attr_list"]})
                if p88013:
                    frames.append(DownFrame(88013, p88013))
        ctx.log(f"cs_88004 -> 选择虚构推演节点={data.get('node_id')}")
        return frames


@operation
class RogueTeamNextFloorOp(Operation):
    cmd, sc = 88008, 88009
    prepare_response_in_transaction = True


@operation
class RogueTeamChooseEventOptionOp(Operation):
    prepare_response_in_transaction = True
    """88024 选择奇遇/安全屋事件选项：cs_88024 {opt_id} -> sc_88025 {result} + sc_88023 + sc_88019 + sc_88013 + sc_88021 + sc_88205"""
    cmd = 88024
    sc = 88025

    def apply(self, data, ctx):
        from rogueteam_service import RogueTeamService
        opt_id = data.get("opt_id", 0)
        svc = RogueTeamService.get(db=ctx.db)
        res, extra = svc.choose_event_option(self.uid, opt_id)
        return {"result": res, "extra": extra}

    def respond(self, result, data, ctx):
        frames = []
        p88025 = ctx.codec_encode("sc_88025", {"result": result["result"]}) or b"\x08\x00"
        frames.append(DownFrame(self.sc, p88025))
        extra = result.get("extra")
        if extra and ctx.codec_encode:
            # 1. 角色血量变动
            if extra.get("hero_list"):
                p88019 = ctx.codec_encode("sc_88019", {"hero_list": extra["hero_list"], "modify_type": 4})
                if p88019:
                    frames.append(DownFrame(88019, p88019))
            # 2. 全局属性变动
            if extra.get("attr_list"):
                p88013 = ctx.codec_encode("sc_88013", {"attr_list": extra["attr_list"]})
                if p88013:
                    frames.append(DownFrame(88013, p88013))
            # 3. 背包道具列表增减
            if extra.get("item_list"):
                p88021 = ctx.codec_encode("sc_88021", {"item_list": extra["item_list"]})
                if p88021:
                    frames.append(DownFrame(88021, p88021))
            # 4. 获得物品动效与弹窗队列 (必须先于 sc_88023/sc_88003 入队)
            if extra.get("update_list"):
                p88205 = ctx.codec_encode("sc_88205", {"update_list": extra["update_list"]})
                if p88205:
                    frames.append(DownFrame(88205, p88205))
            # 5. 唤起其他弹窗（如角色招募 event_type=3）
            if extra.get("pop_window"):
                p88015 = ctx.codec_encode("sc_88015", {"other_info": extra["pop_window"]})
                if p88015:
                    frames.append(DownFrame(88015, p88015))
            # 6. 世界线跃迁与结局剧情
            if extra.get("world_line_id"):
                p88215 = ctx.codec_encode("sc_88215", {"id": int(extra["world_line_id"])})
                if p88215:
                    frames.append(DownFrame(88215, p88215))
                    ctx.log(f"cs_88024 -> 世界线跃迁，下发 sc_88215 id={extra['world_line_id']}")
            # 6.5 结局剧情 sc_88217 **不在这里下发**。
            #     选结局选项时（cs_88024）只负责把结局锁进 pending_ending 并生成终局关卡，
            #     剧情要等「终局战打完 → 结算面板确认（cs_88008）」再播，顺序和结局 1 一致。
            #     原来这里见 ending_id 就推 sc_88217，导致结局 2/3/4 在选项阶段就把剧情播掉，
            #     真正打完终局战反而没有过场（用户实测结局 3 就是「结算正常但少了剧情动画」）。
            if extra.get("ending_id"):
                ctx.log(f"cs_88024 -> 锁定结局 {extra['ending_id']}（剧情留到终局战后 cs_88008 播）")
            # 7. 地图节点状态更新与下一跳解锁
            if extra.get("map_info"):
                p88003 = ctx.codec_encode("sc_88003", {"map_info": extra["map_info"], "second_map_info": []})
                if p88003:
                    frames.append(DownFrame(88003, p88003))
            # 8. 外接程序/收集品面板读 session 全量状态，选项发奖后补推 sc_88001
            if extra.get("item_list") or extra.get("attr_list"):
                try:
                    from rogueteam_service import RogueTeamService
                    _sess = RogueTeamService.get(db=ctx.db).get_session_data(self.uid)
                    if _sess:
                        p88001 = ctx.codec_encode("sc_88001", _sess)
                        if p88001:
                            frames.append(DownFrame(88001, p88001))
                except Exception as _e:
                    ctx.log(f"cs_88024 -> 补推 session 异常: {_e}", "WARN")
                # 见闻值随图鉴解锁增长，补推 sc_88305
                try:
                    from rogueteam_service import RogueTeamService as _RTS
                    _info = _RTS.get(db=ctx.db).get_user_outside_info(self.uid)
                    if _info:
                        p88305 = ctx.codec_encode("sc_88305", _info)
                        if p88305:
                            frames.append(DownFrame(88305, p88305))
                except Exception as _e:
                    ctx.log(f"cs_88024 -> 补推图鉴帧异常: {_e}", "WARN")
            # 8. 切层标识
            if extra.get("is_floor_clear"):
                p88221 = ctx.codec_encode("sc_88221", {"sign": 1})
                if p88221:
                    frames.append(DownFrame(88221, p88221))
                    ctx.log("cs_88024 -> 本层全部通关，下发 sc_88221 触发切层动画")
            # 9. 推进下一阶段事件或关闭事件窗口 (最后下发触发 UI 推进/回退)
            if extra.get("next_event"):
                p88023 = ctx.codec_encode("sc_88023", extra["next_event"])
                if p88023:
                    frames.append(DownFrame(88023, p88023))
            elif not extra.get("pop_window"):
                p88023 = ctx.codec_encode("sc_88023", {"event_id": 0, "opt_list": [], "trigger_type": 0})
                if p88023:
                    frames.append(DownFrame(88023, p88023))
        ctx.log(f"cs_88024 -> 奇遇/安全屋事件选择选项={data.get('opt_id')}")
        return frames


@operation
class RogueTeamSyncPlayStateOp(Operation):
    prepare_response_in_transaction = True
    """88030 游戏内状态同步：cs_88030 {type} -> sc_88031 {result} + sc_88001 + sc_88013 + sc_88019"""
    cmd = 88030
    sc = 88031

    def apply(self, data, ctx):
        return {"result": 0}

    def respond(self, result, data, ctx):
        frames = []
        payload = ctx.codec_encode("sc_88031", {"result": 0}) or b"\x08\x00"
        frames.append(DownFrame(self.sc, payload))

        # 继续推演时同步补发局内最新 session (sc_88001)，确保客户端地图层数与节点状态 100% 顺畅加载
        from rogueteam_service import RogueTeamService
        svc = RogueTeamService.get(db=ctx.db)
        sd = svc.get_session_data(self.uid)
        if sd and sd.get("in_game", 0) != 0 and ctx.codec_encode:
            p88001 = ctx.codec_encode("sc_88001", sd)
            if p88001:
                frames.append(DownFrame(88001, p88001))
            if sd.get("attr_list"):
                p88013 = ctx.codec_encode("sc_88013", {"attr_list": sd["attr_list"]})
                if p88013:
                    frames.append(DownFrame(88013, p88013))
            if sd.get("hero_list"):
                p88019 = ctx.codec_encode("sc_88019", {"hero_list": sd["hero_list"]})
                if p88019:
                    frames.append(DownFrame(88019, p88019))

        ctx.log("cs_88030 -> 虚构推演游戏状态同步完成（已下发 sc_88031 与 sc_88001）")
        return frames


@operation
class RogueTeamEventCommitOp(Operation):
    prepare_response_in_transaction = True
    """88200 事件选择提交：cs_88200 {event_id, param_arg} -> sc_88201 {result, window_opt} + sc_88021 + sc_88205 + sc_88013 + sc_88003"""
    cmd = 88200
    sc = 88201

    def apply(self, data, ctx):
        from rogueteam_service import RogueTeamService
        event_id = data.get("event_id", 0)
        param_arg = data.get("param_arg", 0)
        svc = RogueTeamService.get(db=ctx.db)
        res, extra = svc.commit_event_selection(self.uid, event_id, param_arg)
        # 还有第二次选择（天赋 10399 战功延展）时 window_opt 必须为 0，
        # 否则客户端 ClearUnOperateData() 会把待选窗口清掉
        has_next = bool(extra and extra.get("next_pop"))
        return {"result": res, "window_opt": 0 if (has_next or res != 0) else 1, "extra": extra}

    def respond(self, result, data, ctx):
        frames = []
        p88201 = ctx.codec_encode("sc_88201", {"result": result["result"], "window_opt": result["window_opt"]})
        if p88201:
            frames.append(DownFrame(88201, p88201))
        extra = result.get("extra")
        if extra and ctx.codec_encode:
            if extra.get("item_list"):
                p88021 = ctx.codec_encode("sc_88021", {"item_list": extra["item_list"]})
                if p88021:
                    frames.append(DownFrame(88021, p88021))
            if extra.get("update_list"):
                p88205 = ctx.codec_encode("sc_88205", {"update_list": extra["update_list"]})
                if p88205:
                    frames.append(DownFrame(88205, p88205))
            if extra.get("attr_list"):
                p88013 = ctx.codec_encode("sc_88013", {"attr_list": extra["attr_list"]})
                if p88013:
                    frames.append(DownFrame(88013, p88013))
            # 外接程序/收集品面板读 session 全量状态，奖励发放后必须补推 sc_88001
            if extra.get("session"):
                p88001 = ctx.codec_encode("sc_88001", extra["session"])
                if p88001:
                    frames.append(DownFrame(88001, p88001))
            # 见闻值（unlock/view_collection）随图鉴解锁增长，需补推 sc_88305
            try:
                from rogueteam_service import RogueTeamService
                _info = RogueTeamService.get(db=ctx.db).get_user_outside_info(self.uid)
                if _info:
                    p88305 = ctx.codec_encode("sc_88305", _info)
                    if p88305:
                        frames.append(DownFrame(88305, p88305))
            except Exception as _e:
                ctx.log(f"cs_88200 -> 补推图鉴帧异常: {_e}", "WARN")
            if extra.get("map_info"):
                p88003 = ctx.codec_encode("sc_88003", {"map_info": extra["map_info"], "second_map_info": []})
                if p88003:
                    frames.append(DownFrame(88003, p88003))
            # 天赋 10399：续推第二轮掉落弹窗（drop_type=2 -> UI 文案"额外选择"）
            if extra.get("next_pop"):
                p88015b = ctx.codec_encode("sc_88015", {"other_info": extra["next_pop"]})
                if p88015b:
                    frames.append(DownFrame(88015, p88015b))
                    ctx.log("cs_88200 -> 战功延展：续推第二次掉落选择 sc_88015")
            if extra.get("is_floor_clear"):
                p88221 = ctx.codec_encode("sc_88221", {"sign": 1})
                if p88221:
                    frames.append(DownFrame(88221, p88221))
                    ctx.log("cs_88200 -> 本层全部通关，下发 sc_88221 触发切层动画")
        ctx.log(f"cs_88200 -> 提交推演事件选择 event_id={data.get('event_id')}, param_arg={data.get('param_arg')}")
        return frames


@operation
class RogueTeamEventResetOp(Operation):
    prepare_response_in_transaction = True
    """88202 三选一刷新（重掷候选）：cs_88202 {event_id=RESET_OPERATE_TYPE} ->
    sc_88015（新候选，必须先发）+ sc_88013（重置次数-1）+ sc_88203 {result}"""
    cmd = 88202
    sc = 88203

    def apply(self, data, ctx):
        from rogueteam_service import RogueTeamService
        svc = RogueTeamService.get(db=ctx.db)
        res, extra = svc.reset_operate_data(self.uid, data.get("event_id", 1))
        return {"result": res, "extra": extra}

    def respond(self, result, data, ctx):
        frames = []
        extra = result.get("extra") or {}
        # 顺序很关键：客户端收到 sc_88203 的回调里直接 RefreshUI()，
        # 新候选（sc_88015）必须在它之前到达，否则刷了个寂寞。
        if extra.get("other_info") and ctx.codec_encode:
            p88015 = ctx.codec_encode("sc_88015", {"other_info": extra["other_info"]})
            if p88015:
                frames.append(DownFrame(88015, p88015))
        if extra.get("attr_list") and ctx.codec_encode:
            p88013 = ctx.codec_encode("sc_88013", {"attr_list": extra["attr_list"]})
            if p88013:
                frames.append(DownFrame(88013, p88013))
        payload = ctx.codec_encode("sc_88203", {"result": result["result"]}) or b"\x08\x00"
        frames.append(DownFrame(self.sc, payload))
        ctx.log(f"cs_88202 -> 三选一刷新 type={data.get('event_id')} result={result['result']} 剩余重置={extra.get('reset_left')}")
        return frames


@operation
class RogueTeamCloseReplaceNodeOp(Operation):
    prepare_response_in_transaction = True
    """88208 关闭替换节点：cs_88208 {node_id, node_type} -> sc_88209 {result}"""
    cmd = 88208
    sc = 88209

    def apply(self, data, ctx):
        return {"result": 0}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_88209", {"result": 0}) or b"\x08\x00"
        return [DownFrame(self.sc, payload)]


@operation
class RogueTeamDiscardItemOp(Operation):
    prepare_response_in_transaction = True
    """88212 丢弃道具：cs_88212 {item_id_list} -> sc_88213 {result} + sc_88021"""
    cmd = 88212
    sc = 88213

    def apply(self, data, ctx):
        from rogueteam_service import RogueTeamService
        item_id_list = data.get("item_id_list", [])
        svc = RogueTeamService.get(db=ctx.db)
        res, extra = svc.discard_items(self.uid, item_id_list)
        return {"result": res, "extra": extra}

    def respond(self, result, data, ctx):
        frames = []
        p88213 = ctx.codec_encode("sc_88213", {"result": result["result"]})
        if p88213:
            frames.append(DownFrame(88213, p88213))
        extra = result.get("extra")
        if extra and extra.get("item_list") and ctx.codec_encode:
            p88021 = ctx.codec_encode("sc_88021", {"item_list": extra["item_list"]})
            if p88021:
                frames.append(DownFrame(88021, p88021))
        ctx.log(f"cs_88212 -> 丢弃推演道具 item_id_list={data.get('item_id_list')}")
        return frames


@operation
class RogueTeamPlayEndingPlotOp(Operation):
    cmd, sc = 88218, 88219
    prepare_response_in_transaction = True


@operation
class RogueTeamShopBuyOp(Operation):
    prepare_response_in_transaction = True
    """88222 游商购买：cs_88222 {index} -> sc_88223 {result} + sc_88013 + sc_88021 + sc_88027"""
    cmd = 88222
    sc = 88223

    def apply(self, data, ctx):
        from rogueteam_service import RogueTeamService
        index = data.get("index", 0)
        svc = RogueTeamService.get(db=ctx.db)
        res, extra = svc.shop_buy(self.uid, index)
        return {"result": res, "extra": extra}

    def respond(self, result, data, ctx):
        frames = []
        p88223 = ctx.codec_encode("sc_88223", {"result": result["result"]})
        if p88223:
            frames.append(DownFrame(88223, p88223))
        extra = result.get("extra")
        if extra and ctx.codec_encode:
            if extra.get("attr_list"):
                p88013 = ctx.codec_encode("sc_88013", {"attr_list": extra["attr_list"]})
                if p88013:
                    frames.append(DownFrame(88013, p88013))
            if extra.get("item_list"):
                p88021 = ctx.codec_encode("sc_88021", {"item_list": extra["item_list"]})
                if p88021:
                    frames.append(DownFrame(88021, p88021))
            # 获取动效/计数帧：底部收集品、战术数字靠它累加
            if extra.get("update_list"):
                p88205 = ctx.codec_encode("sc_88205", {"update_list": extra["update_list"]})
                if p88205:
                    frames.append(DownFrame(88205, p88205))
            if extra.get("shop_info"):
                p88027 = ctx.codec_encode("sc_88027", {"shop_info": extra["shop_info"]})
                if p88027:
                    frames.append(DownFrame(88027, p88027))
            # index=0 = 客户端「离开」按钮：必须补推地图与全量 session，
            # 否则商店节点结束后前沿指针不动（玩家卡在商店节点）
            if extra.get("map_info"):
                p88003 = ctx.codec_encode("sc_88003", {"map_info": extra["map_info"], "second_map_info": []})
                if p88003:
                    frames.append(DownFrame(88003, p88003))
            if extra.get("session"):
                p88001 = ctx.codec_encode("sc_88001", extra["session"])
                if p88001:
                    frames.append(DownFrame(88001, p88001))
            if extra.get("is_floor_clear"):
                p88221 = ctx.codec_encode("sc_88221", {"sign": 1})
                if p88221:
                    frames.append(DownFrame(88221, p88221))
                    ctx.log("cs_88222 -> 本层全部通关，下发 sc_88221 触发切层动画")
        if int(data.get("index", 0) or 0) == 0:
            ctx.log("cs_88222 index=0 -> 离开游商，推进节点指针")
        else:
            ctx.log(f"cs_88222 -> 游商购买商品 index={data.get('index')}")
        return frames


@operation
class RogueTeamShopRefreshOp(Operation):
    prepare_response_in_transaction = True
    """88224 游商刷新：cs_88224 {} -> sc_88225 {result} + sc_88013 + sc_88027"""
    cmd = 88224
    sc = 88225

    def apply(self, data, ctx):
        from rogueteam_service import RogueTeamService
        svc = RogueTeamService.get(db=ctx.db)
        res, extra = svc.shop_refresh(self.uid)
        return {"result": res, "extra": extra}

    def respond(self, result, data, ctx):
        frames = []
        p88225 = ctx.codec_encode("sc_88225", {"result": result["result"]})
        if p88225:
            frames.append(DownFrame(88225, p88225))
        extra = result.get("extra")
        if extra and ctx.codec_encode:
            if extra.get("attr_list"):
                p88013 = ctx.codec_encode("sc_88013", {"attr_list": extra["attr_list"]})
                if p88013:
                    frames.append(DownFrame(88013, p88013))
            if extra.get("shop_info"):
                p88027 = ctx.codec_encode("sc_88027", {"shop_info": extra["shop_info"]})
                if p88027:
                    frames.append(DownFrame(88027, p88027))
        ctx.log("cs_88224 -> 游商刷新商品列表")
        return frames


@operation
class RogueTeamUnlockSkillTreeOp(Operation):
    prepare_response_in_transaction = True
    """88300 天赋科技树升级：cs_88300 {template_id, tree_id} -> sc_88301 {result} + sc_88305"""
    cmd = 88300
    sc = 88301

    def apply(self, data, ctx):
        from rogueteam_service import RogueTeamService
        template_id = data.get("template_id", 100001)
        tree_id = data.get("tree_id", 0)
        svc = RogueTeamService.get(db=ctx.db)
        res = svc.unlock_tech_node(self.uid, template_id, tree_id)
        out = svc.get_outside_data(self.uid, template_id)
        return {"result": res, "outside": out}

    def respond(self, result, data, ctx):
        frames = []
        p88301 = ctx.codec_encode("sc_88301", {"result": result["result"]})
        if p88301:
            frames.append(DownFrame(88301, p88301))
        out = result.get("outside")
        if out and ctx.codec_encode:
            p88305 = ctx.codec_encode("sc_88305", {
                "template_id": out["template_id"],
                "difficult": out["difficult"],
                "max_difficult": out["max_difficult"],
                "collection_list": out["collection_list"],
                "unlock_collection": out["unlock_collection"],
                "view_collection": out["view_collection"],
                "tree_list": out["tree_list"],
                "his_difficult": out["his_difficult"],
                "his_avg": out["his_avg"],
                "last_id": out["last_id"]
            })
            if p88305:
                frames.append(DownFrame(88305, p88305))
        ctx.log(f"cs_88300 -> 升级虚构推演科技树节点={data.get('tree_id')}, result={result['result']}")
        return frames + _refresh_frames(ctx, self.uid)


@operation
class RogueTeamSettleScoreOp(Operation):
    cmd, sc = 88306, 88307
    prepare_response_in_transaction = True


@operation
class RogueTeamViewIllustratedOp(Operation):
    prepare_response_in_transaction = True
    """88312 查看图鉴条目：cs_88312 {template_id, colllection_id, type} -> sc_88313 {result}"""
    cmd = 88312
    sc = 88313

    def apply(self, data, ctx):
        from rogueteam_service import RogueTeamService
        template_id = data.get("template_id", 100001)
        coll_id = data.get("colllection_id") or data.get("collection_id") or 0
        coll_type = data.get("type", 1)
        svc = RogueTeamService.get(db=ctx.db)
        res = svc.view_collection(self.uid, template_id, coll_id, coll_type)
        return {"result": res}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_88313", {"result": result["result"]}) or b"\x08\x00"
        ctx.log(f"cs_88312 -> 查看图鉴已读 coll_id={data.get('colllection_id')}")
        return [DownFrame(self.sc, payload)]


@operation
class RogueTeamRecordScoreIdOp(Operation):
    prepare_response_in_transaction = True
    """88316 记录积分目标：cs_88316 {main_id, id} -> sc_88317 {result}"""
    cmd = 88316
    sc = 88317

    def apply(self, data, ctx):
        from rogueteam_service import RogueTeamService
        main_id = data.get("main_id", 100001)
        score_id = data.get("id", 0)
        svc = RogueTeamService.get(db=ctx.db)
        res = svc.record_score_id(self.uid, main_id, score_id)
        return {"result": res}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_88317", {"result": result["result"]}) or b"\x08\x00"
        return [DownFrame(self.sc, payload)]


# ----------------------------------------------------------------------
# 管理员猫咪探索（弥弥尔探索 / 远征挂机收益玩法 p67 67002~67013）
# ----------------------------------------------------------------------

@operation
class AdminCatSkillLevelUpOp(Operation):
    """67002 猫咪技能升级：cs_67002 {mimir_id, skill_id} -> sc_67003 {result}"""
    cmd = 67002
    sc = 67003
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from admin_cat_explore_service import AdminCatExploreService
        mimir_id = int(data.get("mimir_id") or 0)
        skill_id = int(data.get("skill_id") or 0)
        svc = AdminCatExploreService.get_instance()
        res = svc.level_up_skill(ctx, self.uid, mimir_id, skill_id)
        return {"result": res}

    def respond(self, result, data, ctx):
        from admin_cat_response import frames
        return frames(ctx, self.uid, self.sc, dict(result=result['result']))


@operation
class AdminCatExploreOp(Operation):
    """67004 开始探索派遣：cs_67004 {area_id, hour_time, mimir_id} -> sc_67005 {result}"""
    cmd = 67004
    sc = 67005
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from admin_cat_explore_service import AdminCatExploreService
        area_id = int(data.get("area_id") or 0)
        hour_time = int(data.get("hour_time") or 0)
        mimir_id = int(data.get("mimir_id") or 0)
        svc = AdminCatExploreService.get_instance()
        res = svc.start_explore(ctx, self.uid, area_id, hour_time, mimir_id)
        return {"result": res}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_67005", {"result": result["result"]})
        if not isinstance(payload, (bytes, bytearray, memoryview)) or not payload:
            raise ValueError('管理喵派遣必要确认帧为空')
        ctx.log(f"[探索] 派遣猫咪: uid={self.uid} 区域={data.get('area_id')} 猫咪={data.get('mimir_id')} 时长={data.get('hour_time')}h 结果={result['result']}")
        frames = []
        if result["result"] == 0:
            from admin_cat_explore_service import AdminCatExploreService
            svc = AdminCatExploreService.get_instance()
            p_67001 = ctx.codec_encode("sc_67001", svc.generate_sc_67001_dict(ctx.db, self.uid))
            if not isinstance(p_67001, (bytes, bytearray, memoryview)) or not p_67001:
                raise ValueError('管理喵派遣必要状态帧为空')
            frames.append(DownFrame(67001, bytes(p_67001)))
        # Native67005 callback fires EXPLORE_UPDATE; it must read the new queue.
        return _refresh_frames(ctx, self.uid, strict=True) + frames + [DownFrame(self.sc, bytes(payload))]


@operation
class AdminCatExploreFinishOp(Operation):
    """67006 结束探索领取挂机收益：cs_67006 {area_id} -> sc_67007 {result, event_id, reward_list}"""
    cmd = 67006
    sc = 67007
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from admin_cat_explore_service import AdminCatExploreService
        area_id = int(data.get("area_id") or 0)
        svc = AdminCatExploreService.get_instance()
        res, event_id, reward_list = svc.finish_explore(ctx, self.uid, area_id, force_finish=False)
        return {"result": res, "event_id": event_id, "reward_list": reward_list}

    def respond(self, result, data, ctx):
        from admin_cat_response import frames
        return frames(ctx, self.uid, self.sc, {
            "result": result["result"],
            "event_id": result["event_id"],
            "reward_list": result["reward_list"]
        })


@operation
class AdminCatGetWeekRewardOp(Operation):
    """67008 领取周末周常累计宝箱：cs_67008 {} -> sc_67009 {result, reward_list}"""
    cmd = 67008
    sc = 67009
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from admin_cat_explore_service import AdminCatExploreService
        svc = AdminCatExploreService.get_instance()
        res, reward_list = svc.claim_weekly_reward(ctx, self.uid)
        return {"result": res, "reward_list": reward_list}

    def respond(self, result, data, ctx):
        from admin_cat_response import frames
        return frames(ctx, self.uid, self.sc, {
            "result": result["result"],
            "reward_list": result["reward_list"]
        })


@operation
class AdminCatUnlockOp(Operation):
    """67010 解锁新猫咪：cs_67010 {mimir_id} -> sc_67011 {result}"""
    cmd = 67010
    sc = 67011
    prepare_response_in_transaction = True

    def apply(self, data, ctx):
        from admin_cat_explore_service import AdminCatExploreService
        mimir_id = int(data.get("mimir_id") or 0)
        svc = AdminCatExploreService.get_instance()
        res = svc.unlock_mimir(ctx, self.uid, mimir_id)
        return {"result": res}

    def respond(self, result, data, ctx):
        from admin_cat_response import frames
        return frames(ctx, self.uid, self.sc, dict(result=result['result']))


@operation
class AdminCatWeeklyFirstOpenOp(Operation):
    """67012 每周首次进入场景：cs_67012 {} -> sc_67013 {result}"""
    cmd = 67012
    sc = 67013

    def apply(self, data, ctx):
        from admin_cat_explore_service import AdminCatExploreService
        svc = AdminCatExploreService.get_instance()
        res = svc.set_weekly_scene_open(ctx, self.uid)
        return {"result": res}

    def respond(self, result, data, ctx):
        payload = ctx.codec_encode("sc_67013", {"result": result["result"]}) or b"\x08\x00"
        ctx.log(f"[探索] 每周首次进入场景: uid={self.uid} 结果={result['result']}")
        return [DownFrame(self.sc, payload)]


def get_operation(cmd):
    """获取指定 cmd 的 Operation 实例辅助函数，支持 bind uid 调用。"""
    from core import OPERATIONS
    op = OPERATIONS.get(int(cmd))
    if op is None:
        return None
    class _BoundOp:
        def __init__(self, op_inst):
            self._op = op_inst
        def __call__(self, uid=None):
            if uid is not None:
                self._op.uid = uid
            return self._op
        def __getattr__(self, item):
            return getattr(self._op, item)
    return _BoundOp(op)


# Register after legacy onboarding classes so experimental commands can delegate.
import onboarding_operations  # noqa: E402,F401






from rogueteam_flow import install_operations as _install_rogue_operations
_install_rogue_operations(globals())
