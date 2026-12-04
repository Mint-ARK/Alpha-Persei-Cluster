# -*- coding: utf-8 -*-
"""
login.py — V5 登录洪流模块（DB 驱动，2026-08-16 大项目阶段2）

职责（替代 replay 的登录洪流角色，重放系统从功能链路退役）：
- 登录洪流帧序列存 DB（login_push 表：seq/cmd/header/payload/dynamic）
- **header = 原素材 11B 帧头整体入库**（size/三字节标志域/cmd/idx/srv 原样零解释）：
  实测教训——标志域第 3 字节(byte2)=压缩标志，只存 byte4 会毁掉全部压缩帧
  （12097/20007/20009/28001/46011/52001/11001），客户端无重同步，一帧坏全流废。
- 构建登录计划时生成业务载荷和派生帧，之后按计划写入 TCP。
- 登录动态帧由 transport 组帧。可回退的旧模板保留原始帧头和录制载荷。
"""
import json
from itertools import chain
import random
import struct
import time
from typing import NamedTuple
import zlib

from login_frame_order import LoginSnapshot, insert_login_rows, replace_login_group
from transport import LOGIN_PLAINTEXT_COMMANDS, ZLIB_MAGIC, maybe_inflate, pack_down


DORM_LOGIN_SNAPSHOTS = (58063, 58173, 58203)
EMPTY_INITIALIZER_FIELDS = {12099: "hide_list", 80115: "value_list", 81001: "info_list"}
ALWAYS_GENERATED = frozenset((
    23015, 12009, 12111, 15009, 16015, 47001, 47003, 24029, 24061, 30001, 11001, 18001, 20007, 20009,
    52001, 52021, 53001, 19029, 34031, 34023, 34025, 34101, 68181, 12119, 89011,
    68171, 24051, 24043, 85035, 49001, 49023, 51001, 83016, 83017, 83020, 83021,
    83026, 79601, 28801, 28837, 86035, 86037, 21001, 32011, 55001, 88309, 40023, 14201, 85101,
)) | frozenset(DORM_LOGIN_SNAPSHOTS)
BOSS_LOGIN_FOLLOWUPS = (45001, 45101)
CAPTURE_STAGE_ARCHIVES_KEY = 'save.capture_stage_archives_sha256'


class LoginPlan(NamedTuple):
    frames: tuple[tuple[int, bytes], ...]
    dynamic_count: int
    generation_timings: dict[int, tuple[int, int]]


class _LoginPerformance:
    """Collect timings for one login without logging inside the frame loop."""

    def __init__(self):
        self.started_ns = self._phase_started_ns = time.perf_counter_ns()
        self.version = None
        self.phases = {}
        self.details = {}
        self.commands = {28001: (0, 0), 16015: (0, 0)}

    def phase(self, name):
        now = time.perf_counter_ns()
        self.phases[name] = now - self._phase_started_ns
        self._phase_started_ns = now

    @staticmethod
    def _measure(timings, key, operation, /, *args, **kwargs):
        started = time.perf_counter_ns()
        try:
            return operation(*args, **kwargs)
        finally:
            elapsed = time.perf_counter_ns() - started
            count, total = timings.get(key, (0, 0))
            timings[key] = (count + 1, total + elapsed)

    def measure(self, name, operation, /, *args, **kwargs):
        return self._measure(self.details, name, operation, *args, **kwargs)

    def generate(self, generator, cmd, /, **kwargs):
        return self._measure(self.commands, cmd, generator.gen_payload, cmd, **kwargs)

    def report(self, log, uid, status, prepared_ns, *, received_ns=None,
               heartbeat_ns=None, sent=0, planned=0, sent_bytes=0, send_ns=None):
        def ms(ns):
            return "-" if ns is None else f"{ns / 1_000_000:.2f}"

        def top(timings, limit, label=str):
            ranked = sorted(timings.items(), key=lambda item: item[1][1], reverse=True)
            return ",".join(f"{label(key)}={ms(total)}({count}次)"
                            for key, (count, total) in ranked[:limit] if count) or "-"

        preparation_ns = prepared_ns - self.started_ns
        phases = [f"{name}={ms(duration)}" for name, duration in self.phases.items()]
        phases.append(f"未分段={ms(preparation_ns - sum(self.phases.values()))}")
        ingress_ns = None if received_ns is None else self.started_ns - received_ns
        log(
            f"[login] 登录性能(ms) uid={uid} Build={self.version or '-'} 状态={status} "
            f"收包到组帧={ms(ingress_ns)} 收包心跳={ms(heartbeat_ns)} "
            f"准备={ms(preparation_ns)} 发送={ms(send_ns)} 帧={sent}/{planned} 字节={sent_bytes} "
            f"阶段=[{','.join(phases)}] 明细=[{top(self.details, 6)}] "
            f"动态生成合计={ms(sum(total for _, total in self.commands.values()))} "
            f"最慢动态帧=[{top(self.commands, 8, lambda cmd: f'sc_{cmd}')}]")


def load_login_push(db):
    """按 seq 读取到首个 sc_10201，包含完成帧。"""
    rows = db.query("""SELECT seq, cmd, header, payload, dynamic, payload_json
                       FROM login_push
                       WHERE seq <= (SELECT MIN(seq) FROM login_push WHERE cmd = 10201)
                       ORDER BY seq""")
    out = []
    for r in rows:
        h, p, pj = r["header"], r["payload"], r.get("payload_json")
        if isinstance(h, str):
            h = h.encode("latin1", errors="ignore")
        if isinstance(p, str):
            p = p.encode("latin1", errors="ignore")
        out.append((r["seq"], r["cmd"], bytes(h), bytes(p), r["dynamic"] or 0, pj))
    return out


def place_login_snapshot(frames, cmd, *, before=None, encoded=None):
    """复用首个模板位置；缺行时按业务锚点补入。"""
    index = next((i for i, row in enumerate(frames) if row[1] == cmd), None)
    if index is None:
        row = ((0, cmd, pack_down(cmd), b"", 1, None) if encoded is None
               else LoginSnapshot.generated(cmd, encoded))
        before_index = next((i for i, frame in enumerate(frames) if frame[1] == before), None)
        if before_index is None:
            insert_login_rows(frames, cmd, [row])
        else:
            frames.insert(before_index, row)
    else:
        if encoded is not None:
            seq, _, header, _, _, _ = frames[index]
            frames[index] = LoginSnapshot(seq, cmd, header, encoded)
        frames[index + 1:] = [row for row in frames[index + 1:] if row[1] != cmd]


def rebuild(header, payload):
    """原帧头 + payload 重组，size 重算（动态帧换 payload 用）。"""
    body = header[2:] + payload          # 保留 flag域/cmd/idx/srv（9B）
    return struct.pack(">H", len(body)) + body


def pack_login_payload(cmd, payload, header):
    """Preserve the template indices and compression policy for live data."""
    index, server_idx = struct.unpack_from(">HH", header, 7)
    precompressed = payload.startswith(ZLIB_MAGIC)
    return pack_down(cmd, bytes(payload), index, server_idx,
                     compress=not precompressed and cmd not in LOGIN_PLAINTEXT_COMMANDS,
                     force=header[2] == 1 and not precompressed)


def single_plot_progress_frame(frames):
    """One authoritative plot snapshot per login, at the full frame's position."""
    matches = [index for index, row in enumerate(frames) if row[1] == 24009]
    if not matches:
        return frames
    dynamic = [index for index in matches if frames[index][4]]
    selected = dynamic[-1] if dynamic else matches[-1]
    result = []
    for index, row in enumerate(frames):
        if row[1] != 24009:
            result.append(row)
        elif index == selected:
            # Static first-stage stubs must never replace account progress.
            seq, cmd, header, blob, _, payload_json = row
            result.append((seq, cmd, header, blob, 1, payload_json))
    return result


def place_resource_progress_frames(frames, db, uid):
    """Send the three resource batches in their recorded login slots."""
    from codec import encode
    from stage_service import StageService

    batches = {201: [], 203: [], 202: []}
    for progress in StageService.get_instance().get_resource_downframe_list(uid, db=db):
        batches[progress["id"] // 10000].append(progress)

    payloads = []
    for batch in batches.values():
        payload = encode("sc_25009", {"daily_battle_list": batch})
        if batch and not payload:
            raise RuntimeError("sc_25009 资源关卡进度编码失败")
        payloads.append(payload)

    slots = [index for index, row in enumerate(frames) if row[1] == 25009]
    for index, payload in zip(slots, payloads):
        seq, cmd, header, _, _, _ = frames[index]
        frames[index] = LoginSnapshot(seq, cmd, header, payload)
    for index in reversed(slots[len(payloads):]):
        del frames[index]

    missing = payloads[len(slots):]
    if missing:
        rows = [LoginSnapshot.generated(25009, payload) for payload in missing]
        if slots:
            after = slots[-1] + 1
            frames[after:after] = rows
        else:
            insert_login_rows(frames, 25009, rows)


def place_enchantment_snapshot(frames, db, uid):
    from codec import encode
    from enchantment_challenge import snapshot

    payload = encode("sc_42001", snapshot(db, uid))
    if not payload:
        raise RuntimeError("联合特勤登录状态编码失败")
    if not any(row[1] == 42001 for row in frames):
        first_batch = next((i for i, row in enumerate(frames) if row[1] == 25009), None)
        if first_batch is not None:
            frames.insert(first_batch + 1, LoginSnapshot.generated(42001, payload))
            return
    place_login_snapshot(frames, 42001, encoded=payload)


def place_resident_point_frames(frames, db, uid, allowed):
    """Keep one live 60201 per resident activity, after its stage state."""
    from ash_service import ACTIVITY as ash_activity
    from codec import decode, encode
    from minigame_point_service import resident_login_snapshots
    from osiris_service import ACTIVITY as osiris_activity

    owned = {ash_activity, osiris_activity}
    pending = {}
    for prerequisite, body in resident_login_snapshots(db, uid, allowed):
        payload = encode("sc_60201", body)
        if not payload:
            raise RuntimeError(f"活动 {body['activity_id']} 积分帧生成失败")
        pending[body["activity_id"]] = prerequisite, payload
    positions = {row[1]: index for index, row in enumerate(frames)}
    result = []
    for index, row in enumerate(frames):
        if row[1] != 60201:
            result.append(row)
            continue
        activity = captured_frame_data(row, decode).get("activity_id", 0)
        if activity in pending and index > positions.get(pending[activity][0], -1):
            _, payload = pending.pop(activity)
            result.append(LoginSnapshot(row[0], 60201, row[2], payload))
        elif activity and activity not in owned:
            result.append(row)
    for prerequisite, payload in pending.values():
        insert_login_rows(result, 60201, [LoginSnapshot.generated(60201, payload)], after=prerequisite)
    return result


def captured_frame_data(row, decode):
    _, cmd, header, payload, _, payload_json = row
    if payload_json:
        return json.loads(payload_json) if isinstance(payload_json, str) else payload_json
    if header[2] == 1:
        payload = zlib.decompress(payload)
    return decode(payload, f'sc_{cmd}')


def recorded_account_snapshots(frames, db, uid):
    from codec import decode
    from generator import LEGACY_UID
    from login_account_snapshots import RECORDED_COMMANDS

    if uid != LEGACY_UID or db.get_system_config('save.profile'):
        return {}
    snapshots = {}
    for row in frames:
        cmd = row[1]
        if cmd not in RECORDED_COMMANDS or cmd in snapshots:
            continue
        try:
            body = captured_frame_data(row, decode)
        except (ValueError, TypeError, zlib.error):
            continue
        if isinstance(body, dict) and body:
            snapshots[cmd] = body
    return snapshots


def place_summer_hint_snapshot(frames, db, uid, encode):
    from codec import decode
    from generator import LEGACY_UID
    from summer_board_service import hint_payload

    templates = [row for row in frames if row[1] == 85105]
    recorded = []
    if uid == LEGACY_UID and not db.get_system_config('save.profile'):
        for row in templates:
            try:
                recorded.append(captured_frame_data(row, decode))
            except (ValueError, TypeError, zlib.error):
                continue
    payload = hint_payload(db, uid, recorded)
    if templates or payload['opt_list']:
        raw = encode('sc_85105', payload)
        if not isinstance(raw, bytes):
            raise RuntimeError('夏日棋盘提示帧编码失败')
        place_login_snapshot(frames, 85105, encoded=raw)


def reconcile_oath_rights_before_login(db, uid, log):
    """Backfill existing eligible marriages atomically before profile snapshots."""
    if not uid or db is None:
        return False
    try:
        from oath_rights_service import grant_eligible_rights
        with db.transaction():
            result = grant_eligible_rights(db, uid, silent=True)
        return result["has_rights"]
    except Exception as exc:
        log(f"[oath] 登录权益补齐失败: {exc}", "WARN")
        return False


def settle_login_state(db, uid, login_policy, log, *, now_ts=None, performance=None):
    """Refresh the account state read by the login snapshots."""
    measure = (performance or _LoginPerformance()).measure
    try:
        from birthday_service import ensure_official_mail
        if now_ts is None:
            delivered = measure("生日邮件", ensure_official_mail, db, uid)
        else:
            from datetime import date
            delivered = measure("生日邮件", ensure_official_mail, db, uid,
                                today=date.fromtimestamp(now_ts))
        if delivered:
            log('[birthday] 官方生日邮件已投递', 'INFO')
    except Exception as exc:
        log(f'[birthday] 官方生日邮件未完成，下次登录再检查: {exc}', 'WARN')
    try:
        from support_cosmetic_service import ensure_support_cosmetic_mails
        extra_mail_ids = measure("装饰补给", ensure_support_cosmetic_mails, db, uid)
        if extra_mail_ids:
            log(f'[support] 装饰补给邮件已补齐: {len(extra_mail_ids)}封', 'INFO')
    except Exception as exc:
        log(f'[support] 装饰补给暂未完成，下次登录重试: {exc}', 'WARN')
    from paid_entitlement_service import settle as settle_paid_rights
    if now_ts is None:
        measure("付费权益", settle_paid_rights, db, uid, notify=False)
    else:
        measure("付费权益", settle_paid_rights, db, uid, now_ts=now_ts, notify=False)
    if login_policy.allows(28801):
        from quanzhou_collection import restore_for_login as restore_quanzhou
        measure("泉州任务恢复", restore_quanzhou, db, uid)

    if uid and db is not None:
        try:
            from lazy_timer import lazy_timer
            from types import SimpleNamespace
            ctx = SimpleNamespace(db=db, log=log, is_login_settlement=True)
            if now_ts is None:
                measure("登录定时器", lazy_timer.pulse, ctx, uid, force=True)
            else:
                measure("登录定时器", lazy_timer.pulse, ctx, uid, now_ts=now_ts, force=True)
        except Exception as exc:
            log(f"[login] 登录前置 lazy_timer 脉冲异常: {exc}", "WARN")
        from lazy_timer import get_daily_5am_ts
        from regression_service import credit_sign_day
        current = int(time.time() if now_ts is None else now_ts)
        measure("回归签到", credit_sign_day, db, uid, current, get_daily_5am_ts(current))
    return measure("誓约权益", reconcile_oath_rights_before_login, db, uid, log)


def prepare_skin_draw_login(db, uid, version):
    from codec import encode
    from skin_draw_service import login_packets
    result = []
    for cmd, data in login_packets(db, uid, version):
        payload = encode(f'sc_{cmd}', data)
        if not payload:
            raise RuntimeError(f'sc_{cmd} 抽取活动进度编码为空')
        result.append(LoginSnapshot.generated(cmd, payload))
    has_draws = bool(db.query('SELECT 1 FROM user_skin_draw_pool WHERE uid=? AND drawn_num>0 LIMIT 1', (uid,)))
    return result, has_draws


def place_skin_draw_frames(frames, skin_frames, commands):
    """Keep compatible activity slots and place new activities with their peers."""
    from codec import decode

    prerequisites = (20007, 20009, 11001)
    first_allowed = max((i for i, row in enumerate(frames) if row[1] in prerequisites), default=-1)
    pending = {(row[1], decode(row[3], f'sc_{row[1]}').get('activity_id')): row for row in skin_frames}
    result = []
    for index, row in enumerate(frames):
        cmd = row[1]
        if cmd not in commands:
            result.append(row)
        elif index > first_allowed and pending:
            try:
                activity_id = captured_frame_data(row, decode).get('activity_id')
            except (AttributeError, IndexError, TypeError, ValueError, zlib.error):
                continue
            replacement = pending.pop((cmd, activity_id), None)
            if replacement is not None:
                result.append(replacement)
    for (cmd, _), row in pending.items():
        peer = max((i for i, frame in enumerate(result) if frame[1] == cmd), default=-1)
        if peer == -1:
            peer = max((i for i, frame in enumerate(result) if frame[1] in commands or frame[1] in prerequisites),
                       default=-1)
        result.insert(peer + 1, row)
    return result


def place_regression_frames(frames, db, uid, now_ts, allowed):
    from codec import encode
    from regression_service import INACTIVE_FLAGS, LOGIN_DEPENDENCIES, RECORDED_LOGIN_COMMANDS, snapshots

    has_flags_slot = any(row[1] == 62019 for row in frames)
    state = snapshots(db, uid, now_ts, include_inactive_flags=has_flags_slot)
    if 62011 in state and not allowed(62011):
        state = {62019: INACTIVE_FLAGS} if has_flags_slot else {}
    rows = []
    for cmd, data in state.items():
        if allowed(cmd):
            payload = encode(f"sc_{cmd}", data)
            if not payload:
                raise RuntimeError(f"sc_{cmd} 回归活动状态编码失败")
            rows.append(LoginSnapshot.generated(cmd, payload))
    dependencies = LOGIN_DEPENDENCIES | {16015}
    after = next((row[1] for row in reversed(frames) if row[1] in dependencies), None)
    return replace_login_group(frames, RECORDED_LOGIN_COMMANDS, 62019, rows, after=after)


def validate_regression_frames(planned, log):
    """The native 62011 callback indexes the return shop immediately."""
    from codec import decode, encode
    from regression_service import INACTIVE_FLAGS, LOGIN_DEPENDENCIES, has_return_shop
    from transport import unpack_down

    group_start = next((idx for idx, (cmd, _) in enumerate(planned) if cmd in (62019, 62011, 62015)), len(planned))
    if not any(cmd == 62011 for cmd, _ in planned):
        return planned
    previous = {cmd: frame for cmd, frame in planned[:group_start] if cmd in LOGIN_DEPENDENCIES}
    if LOGIN_DEPENDENCIES <= previous.keys():
        shop = decode(unpack_down(previous[20009])["payload"], "sc_20009")
        if has_return_shop(shop):
            return planned
    log("[回归] 登录缺少回归商店或基础状态，本次隐藏活动", "WARN")
    return [(cmd, pack_down(cmd, encode("sc_62019", INACTIVE_FLAGS)) if cmd == 62019 else frame)
            for cmd, frame in planned if cmd not in (62011, 62015)]


def build_trust_login_payload(db, uid, cmd, encode):
    if cmd == 73007:
        rows = db.query("SELECT key_id FROM claim_ledger WHERE uid=? AND kind='relation_story' ORDER BY key_id",
                        (uid,)) if uid else ()
        data = {"got_reward_id_list": [int(row["key_id"]) for row in rows]}
    elif db and uid:
        from trust_service import TrustService
        trust = TrustService.get_instance()
        data = (trust.get_displace_limit_payload(db, uid) if cmd == 73005
                else trust.get_combo_skill_payload(db, uid))
    else:
        data = {"limit_list": []} if cmd == 73005 else {"info": {"skill_list": []}}
    payload = encode(f"sc_{cmd}", data)
    if not isinstance(payload, bytes):
        raise ValueError(f"sc_{cmd} 编码结果不是字节")
    return payload


def materialize_matrix_login(frames, db, uid, generator, allowed, *, version, now_ts):
    from matrix_login import COMMANDS

    original = {}
    for row in frames:
        if row[1] in COMMANDS:
            original.setdefault(row[1], row)
    if not original:
        return frames

    rows = []
    if allowed(48001):
        for cmd in COMMANDS:
            if not allowed(cmd):
                continue
            payload = generator.gen_payload(cmd, uid=uid, db=db, res_version=version, now_ts=now_ts)
            if not isinstance(payload, bytes):
                raise RuntimeError(f"sc_{cmd} 矩阵状态生成失败")
            previous = original.get(cmd)
            rows.append(LoginSnapshot(previous[0], cmd, previous[2], payload) if previous else
                        LoginSnapshot.generated(cmd, payload))
    return replace_login_group(frames, COMMANDS, 48001, rows, template_commands=(48001,))


def insert_activity_metadata(planned, slots, metadata, after_directory, encode):
    from activity_login_metadata import FIRST_INSTANCE

    insertions = {}
    used_headers = set()
    for cmd, identity, data in metadata:
        captured = slots[cmd]
        ordinal = int(identity != FIRST_INSTANCE.get(cmd, identity))
        if ordinal < len(captured):
            position, header = captured[ordinal]
        else:
            position, header = (captured[-1][0] if captured else after_directory), None
        payload = encode(f"sc_{cmd}", data)
        if not isinstance(payload, bytes):
            raise RuntimeError(f"sc_{cmd} 活动状态编码失败")
        slot = (cmd, ordinal)
        if header and slot not in used_headers:
            packet = pack_login_payload(cmd, payload, header)
            used_headers.add(slot)
        else:
            packet = pack_down(cmd, payload)
        insertions.setdefault(max(position, after_directory), []).append((cmd, packet))

    for position in sorted(insertions, reverse=True):
        planned[position:position] = insertions[position]


def recorded_archive_ids(payload_json, blob):
    from codec import decode

    try:
        data = json.loads(payload_json) if isinstance(payload_json, str) else payload_json
    except ValueError:
        data = None
    if not isinstance(data, dict):
        try:
            data = decode(maybe_inflate(blob)[0], "sc_24045")
        except (TypeError, ValueError):
            return set()
    ids = (data or {}).get("plot_list", ())
    if not isinstance(ids, (list, tuple)):
        return set()
    return {value for value in ids if type(value) is int and value > 0}


def empty_recorded_initializer(cmd, payload_json, blob):
    field = EMPTY_INITIALIZER_FIELDS[cmd]
    if maybe_inflate(blob)[0]:
        return False
    try:
        data = json.loads(payload_json or "{}")
    except (TypeError, ValueError):
        return False
    return isinstance(data, dict) and data.keys() <= {field} and data.get(field, []) == []


def build_login_plan(db, uid, generator, *, log=None, prewarm=None, performance=None):
    """Settle the account and assemble the ordered wire frames without a socket."""
    log = log or (lambda *a, **k: None)
    performance = performance or _LoginPerformance()
    measure = performance.measure
    prewarmed_hero = getattr(prewarm, "hero_payload", None)
    frames = load_login_push(db)
    performance.phase("登录模板")
    if not frames or frames[-1][1] != 10201:
        log("[login] login_push 缺少 sc_10201，无法发送完整登录流", "WARN")
        return LoginPlan((), 0, {})
    completion = frames[-1]
    frames = [row for row in frames[:-1] if row[1] not in (10039, 10043)]
    original_plot_count = sum(row[1] == 24009 for row in frames)
    frames = single_plot_progress_frame(frames)
    if original_plot_count > 1:
        log(f'[login] sc_24009 合并 {original_plot_count} 帧为一次全量进度', 'INFO')
    from new_player_service import enabled as _fresh_enabled
    from multiplayer_policy import blocks_command
    fresh_save=_fresh_enabled(db,uid)
    from new_player_login_policy import LoginPolicy
    login_policy = LoginPolicy(db, uid)
    login_policy.report(log)
    # Progress is account data even when an older login row is static.
    # Missing snapshots use the neighboring business slots in the recorded flow.
    present_cmds = {row[1] for row in frames}
    for cmd in (*DORM_LOGIN_SNAPSHOTS, 40023, 14201, 85101):
        if cmd in present_cmds:
            place_login_snapshot(frames, cmd)
    if 16015 in present_cmds:
        # Keep the first draw initialization before any later activity frames.
        place_login_snapshot(frames, 16015)
    if fresh_save:
        for cmd in (12009, 12011, 12111, 28001, 41001, 59011):
            if cmd not in present_cmds:
                place_login_snapshot(frames, cmd)
    elif generator is not None and db.get_system_config('save.profile') == 'capture_import_v1':
        place_login_snapshot(frames, 59011)
    for cmd in (23015, 47001, 47003, 24029, 24061, 30001, 19029, 34031, 34023, 34101,
                52021, 53001, 68181, 12119, 89011, 68171, 24051, 24043, 85035,
                51001, 83016, 83017, 83020, 83021, 83026, 21001, 32011):
        if cmd not in present_cmds:
            place_login_snapshot(frames, cmd)
    # Account-owned full snapshots keep their first recorded slots.
    for cmd in (49023, 49001, 79601, 28801, 28837, 86035, 86037):
        if login_policy.allows(cmd):
            place_login_snapshot(frames, cmd)
    # 83017's Lua reader requires the activity initialized by83016 first.
    schedules=[r for r in frames if r[1]==83017]
    if schedules:
        frames=[r for r in frames if r[1]!=83017]
        at=next(i for i,r in enumerate(frames) if r[1]==83016)+1
        frames[at:at]=schedules[:1]
    # 一次登录洪流固定一个资源版本，避免发送途中混发 229/311 活动 ID。
    import res_version_manager as _rvm
    login_res_version = _rvm.get_current_version()
    performance.version = login_res_version
    # 311_CORE_VERIFICATION_GUARD:
    # Theme 44+ (Build 311, 321, 322...) 的活动根 111 只开放 template=433 (Mode 4)。旧登录表仍含 sc_89013
    # (Mode 1)；若让它回退到库内 blob，311+ 会在 CoreVerificationChallengeData.InitTaskInfo
    # 中索引 ActivityCfg[nil] 并卡死大厅 Loading。这里必须跳过整帧，不能返回 None 走 blob 兜底。
    login_ver_cfg = _rvm.get_version_config(login_res_version)
    suppressed_cmds = set(login_ver_cfg.get("suppressed_cmds", set()))
    if getattr(login_policy, 'mode', None) == 'unlocked':
        suppressed_cmds.add(83401)
    dyn_hit = 0
    performance.phase("登录策略")

    oath_rights_profile = settle_login_state(db, uid, login_policy, log, performance=performance)
    performance.phase("账号结算")
    if login_policy.allows(25009):
        place_resource_progress_frames(frames, db, uid)
    if login_policy.allows(42001) and 42001 not in suppressed_cmds:
        place_enchantment_snapshot(frames, db, uid)
    if login_policy.allows(60201) and 60201 not in suppressed_cmds:
        frames = place_resident_point_frames(frames, db, uid,
            lambda command: login_policy.allows(command) and command not in suppressed_cmds
            and not blocks_command(command))
    # Rebind recorded skin activities and slot newly available activities by domain.
    from skin_draw_service import DRAW_STATE_COMMANDS
    if any(login_policy.allows(cmd) for cmd in DRAW_STATE_COMMANDS):
        skin_frames, skin_draw_profile = measure("装束抽取初始化", prepare_skin_draw_login,
                                                 db, uid, login_res_version)
        skin_frames = [row for row in skin_frames if login_policy.allows(row[1])]
    else:
        # Skip before pool initialization as well as before transmission.
        skin_frames, skin_draw_profile = [], False
    # 限期委培与联防协议状态由当前活动列表和存档生成。
    activity_state_commands = (64077, 64081, 64083, 76151)
    frames = [row for row in frames if row[1] not in activity_state_commands]
    # Some captures already contain 45001. One owner emits the live states after 45201.
    if (generator is not None and login_policy.allows(45201) and 45201 not in suppressed_cmds
            and not blocks_command(45201) and any(row[1] == 45201 for row in frames)):
        frames = [row for row in frames if row[1] not in BOSS_LOGIN_FOLLOWUPS]
    present_cmds = {row[1] for row in frames}
    if skin_frames:
        for cmd in (20007, 20009, 11001):
            if cmd not in present_cmds:
                place_login_snapshot(frames, cmd)
    frames = place_skin_draw_frames(frames, skin_frames, DRAW_STATE_COMMANDS)
    dynamic_profile = oath_rights_profile or skin_draw_profile
    if dynamic_profile and 32009 not in present_cmds:
        place_login_snapshot(frames, 32009)
    performance.phase("资源与装束")

    # Replace captured PVE snapshots as one coherent account-owned sequence.
    # Replay actions are request-only: 89113 would launch battle during login.
    from autochess_login import prepare_login_frames as prepare_autochess_login
    frames, _ = measure("自走棋初始化", prepare_autochess_login,
                        frames, db, uid, generator, login_policy, log)
    from rogueteam_login import prepare_login_frames as prepare_rogueteam_login
    frames, _ = measure("虚构推演初始化", prepare_rogueteam_login,
                        frames, db, uid, generator, login_policy)
    from polyhedron_login import build_activity_payload, prepare_login_frames as prepare_polyhedron_login
    special_now = int(time.time())
    frames = measure(
        "回归活动初始化", place_regression_frames, frames, db, uid, special_now,
        lambda cmd: login_policy.allows(cmd) and cmd not in suppressed_cmds and not blocks_command(cmd),
    )
    if generator is not None and 11015 not in suppressed_cmds:
        from generator import seven_day_sign_end_ts
        sign_end = seven_day_sign_end_ts(db, uid, int(login_ver_cfg["sign_activity_id"]), login_res_version)
        if sign_end is not None and sign_end <= special_now:
            frames = [row for row in frames if row[1] != 11015]
    frames, polyhedron_payloads = measure(
        "多维变量初始化", prepare_polyhedron_login, frames, db, uid, generator, login_policy,
        res_version=login_res_version, now_ts=special_now)

    from core_special_challenge import COMMANDS as special_modes, active_groups
    special_commands = frozenset(special_modes.values())
    special_rows = []
    if generator is not None:
        for group in active_groups(login_res_version, special_now):
            cmd = special_modes[group.mode]
            if login_policy.allows(cmd) and cmd not in suppressed_cmds:
                payload = performance.generate(generator, cmd, uid=uid, db=db,
                                               res_version=login_res_version, special_now=special_now)
                if not payload:
                    raise RuntimeError(f"特殊挑战状态 sc_{cmd} 生成失败")
                special_rows.append(LoginSnapshot.generated(cmd, payload))
    frames = replace_login_group(frames, special_commands, 89013, special_rows, after=11001)
    if generator is not None:
        frames = measure(
            "矩阵初始化", materialize_matrix_login, frames, db, uid, generator,
            lambda cmd: login_policy.allows(cmd) and cmd not in suppressed_cmds and not blocks_command(cmd),
            version=login_res_version, now_ts=special_now)
    performance.phase("玩法初始化")

    try:
        from codec import encode as _codec_encode
    except Exception:
        _codec_encode = None

    # sc_11001 已携带当前多维活动。稀疏模板缺少活动拓扑时，在玩法快照前补入。
    if (18001 in polyhedron_payloads and login_policy.allows(11003) and 11003 not in suppressed_cmds
            and not any(row[1] in (11001, 11003) for row in frames)):
        place_login_snapshot(frames, 11003, before=18001,
                             encoded=build_activity_payload(login_res_version, special_now))

    if login_policy.allows(73007) and 73007 not in suppressed_cmds:
        try:
            story_payload = measure("羁绊快照", build_trust_login_payload, db, uid, 73007, _codec_encode)
        except Exception as exc:
            frames = [row for row in frames if row[1] != 73007]
            log(f"[login] 羁绊领奖状态不可用，跳过 sc_73007: {exc}", "WARN")
        else:
            place_login_snapshot(frames, 73007, encoded=story_payload)

    for cmd in (73005, 73001):
        if not login_policy.allows(cmd) or cmd in suppressed_cmds:
            continue
        try:
            payload = measure("羁绊快照", build_trust_login_payload, db, uid, cmd, _codec_encode)
        except Exception as exc:
            frames = [row for row in frames if row[1] != cmd]
            log(f"[login] sc_{cmd} 当前好感状态不可用，跳过模板: {exc}", "WARN")
        else:
            place_login_snapshot(frames, cmd, before=73007 if cmd == 73005 else None, encoded=payload)

    from login_frame_settings import FRAME_NAMES, build_payloads
    settings_commands = (cmd for cmd in FRAME_NAMES
                         if cmd not in suppressed_cmds and login_policy.allows(cmd) and not blocks_command(cmd))
    present_settings = {row[1] for row in frames if row[1] in FRAME_NAMES}
    settings_payloads = measure("登录设置生成", build_payloads, db, settings_commands,
                                present=present_settings, uid=uid)
    for cmd, payload in settings_payloads.items():
        place_login_snapshot(frames, cmd, encoded=payload)
    if (generator is not None and login_policy.allows(85105) and 85105 not in suppressed_cmds
            and not blocks_command(85105)):
        place_summer_hint_snapshot(frames, db, uid, _codec_encode)

    from login_account_snapshots import ACCOUNT_COMMANDS, account_snapshot, stored_skuld_travel
    recorded_states = recorded_account_snapshots(frames, db, uid) if generator is not None else {}
    present = {row[1] for row in frames}
    for cmd in ACCOUNT_COMMANDS:
        if (generator is None or cmd in suppressed_cmds
                or not login_policy.allows(cmd) or blocks_command(cmd)):
            continue
        if cmd in present:
            body = account_snapshot(db, uid, cmd, recorded_states.get(cmd))
        elif cmd == 24019:
            body = stored_skuld_travel(db, uid)
            if body is None:
                continue
        else:
            continue
        payload = _codec_encode(f'sc_{cmd}', body)
        if not isinstance(payload, bytes):
            raise RuntimeError(f'sc_{cmd} 账号登录快照编码失败')
        place_login_snapshot(frames, cmd, before=25009 if cmd == 24019 else None, encoded=payload)
    performance.phase("设置与账号快照")

    from activity_login_metadata import COMMANDS as metadata_commands, snapshots as activity_metadata
    metadata_slots = {cmd: [] for cmd in metadata_commands}
    metadata = ()
    after_activity_directory = 0
    archive_state = None
    archive_delta_sent = False
    archive_delta_header = None
    recorded_unlocks = set()
    if generator is not None and not fresh_save:
        for row in frames:
            if row[1] == 24045:
                recorded_unlocks.update(recorded_archive_ids(row[5], row[3]))
                archive_delta_header = archive_delta_header or row[2]
        if recorded_unlocks and db.get_system_config(CAPTURE_STAGE_ARCHIVES_KEY):
            recorded_unlocks.clear()
    planned = []
    for row in chain(frames, (completion,)):
        _, cmd, header, blob, dynamic, payload_json = row
        if blocks_command(cmd):
            log(f'[offline] omit sc_{cmd}: multiplayer disabled','INFO')
            continue
        if not login_policy.allows(cmd):
            continue
        if cmd in suppressed_cmds:
            log(
                f"[login] version={login_res_version} 跳过不兼容推送 sc_{cmd} "
                "(THEME44_CORE_VERIFICATION_GUARD)",
                "INFO",
            )
            continue
        if generator is not None and cmd in metadata_slots:
            metadata_slots[cmd].append((len(planned), header))
            continue
        if cmd == 24045 and generator is not None:
            continue
        gen = row.encoded if isinstance(row, LoginSnapshot) else None
        if gen is None and cmd in EMPTY_INITIALIZER_FIELDS and empty_recorded_initializer(cmd, payload_json, blob):
            gen = b""
        if (gen is None and generator is not None
                and (fresh_save or dynamic or cmd in ALWAYS_GENERATED or (cmd == 32009 and dynamic_profile))):
            try:
                version_args = {"res_version": login_res_version}
                if cmd == 11001:
                    version_args["special_now"] = special_now
                if cmd in (28001, 35011, 67001, 75009):
                    version_args["now_ts"] = special_now
                if cmd == 24043:
                    from skuld_service import archive_login_state
                    if archive_state is None:
                        archive_state = archive_login_state(db, uid)
                    version_args["archive_state"] = archive_state
                if cmd == 20007 and prewarm is not None:
                    gen = measure("商店预热校验", prewarm.shop_payload, db, login_res_version)
                    if gen is not None:
                        log("[login] sc_20007 命中启动预热", "INFO")
                if cmd == 14009 and prewarmed_hero is not None:
                    gen = measure("角色预热校验", prewarmed_hero, db, uid)
                    if gen is not None:
                        log("[login] sc_14009 命中启动预热", "INFO")
                if gen is None:
                    gen = performance.generate(generator, cmd, uid=uid, db=db, **version_args)
            except Exception as e:
                log(f"[login] sc_{cmd} 业务动态生成异常: {e}", "WARN")
                if fresh_save or cmd in (23015, 12009, 13009, 14009, 46011, 47001, 47003, 24009, 24029, 24061, 30001, 11001, 18001, 20007, 20009, 52001, 52021, 53001, 19029, 34031, 34023, 34025, 34101, 68181, 12119, 89011, 68171, 24051, 24043, 85035, 49001, 49023, 51001, 83016, 83017, 83020, 83021, 83026, 79601, 28801, 28837, 86035) or (cmd == 32009 and dynamic_profile):
                    raise RuntimeError(f"sc_{cmd} 当前资产读取失败，拒绝回退旧录制资产") from e
        if cmd in (68181, 12119, 89011, 68171, 24051, 24043, 85035, 49001, 49023, 51001, 83016, 83017, 83020, 83021, 83026, 79601, 28801, 28837, 86035) and gen is None:
            raise RuntimeError(f'Ash account push {cmd} missing dynamic payload')
        if cmd in (47001, 47003) and gen is None:
            raise RuntimeError(f"sc_{cmd} 教学进度生成失败")
        if cmd == 15009 and gen is None:
            raise RuntimeError('sc_15009 当前货币状态生成失败')
        if (cmd in (23015, 12009, 12111, 14201, 21001, 32011, 40023, 55001, 85101, 86037, 88309, *DORM_LOGIN_SNAPSHOTS)
                and gen is None and generator is not None):
            raise RuntimeError(f"sc_{cmd} 当前账号状态生成失败")
        if cmd in (34031, 34023, 34025, 34101) and gen is None:
            raise RuntimeError(f'sc_{cmd} 权益状态生成失败，拒绝回退录制状态')
        if cmd in (24029, 24061) and gen is None:
            raise RuntimeError(f'sc_{cmd} 主线地图进度生成失败')
        if cmd == 24009 and gen is None:
            raise RuntimeError('sc_24009 主支线进度生成失败，拒绝回退旧录制进度')
        if cmd == 52001 and gen is None:
            raise RuntimeError('sc_52001 图鉴进度生成失败')
        if cmd == 52021 and gen is None:
            raise RuntimeError('sc_52021 过场图设置生成失败')
        if cmd == 53001 and gen is None:
            raise RuntimeError('sc_53001 成就状态恢复失败')
        if cmd == 30001 and gen is None:
            raise RuntimeError('sc_30001 邮件摘要生成失败')
        if cmd == 18001 and gen is None:
            raise RuntimeError('sc_18001 多维历程生成失败')
        if cmd == 19029 and gen is None:
            raise RuntimeError('sc_19029 本地角色聊天初始化失败，拒绝回退旧好友记录')
        if cmd == 32009 and dynamic_profile and gen is None:
            raise RuntimeError("sc_32009 装扮状态生成失败")
        if cmd == 63005 and gen is None and generator is not None:
            gen = performance.generate(generator, cmd, uid=uid, db=db, res_version=login_res_version)
            if not gen:
                raise RuntimeError("sc_63005 编队状态生成失败")
        if cmd in (11001, 20007, 20009) and gen is None:
            raise RuntimeError(f"sc_{cmd} 抽取活动/票券配置生成失败")

        if fresh_save and gen is None:
            import schema_default
            initial=schema_default.default_obj(f'sc_{cmd}')
            if not login_policy.allows_empty_default(cmd,initial):
                keys=','.join(login_policy.empty_omissions[cmd])
                log(f'[login-policy] omit sc_{cmd}: no state generator; {keys}=0','INFO')
                continue
            gen=schema_default.build(f'sc_{cmd}')
            if gen is None:
                raise RuntimeError(f'新档 sc_{cmd} 没有可用初始响应')
            log(f'[new-save] sc_{cmd} 使用字段完整的空初始响应','INFO')

        # 2. 非 dynamic 帧（或 generator 未实现该 cmd），走 payload_json 现场 Protobuf 编码
        if gen is None and payload_json and _codec_encode is not None:
            try:
                json_data = json.loads(payload_json) if isinstance(payload_json, str) else payload_json
                if isinstance(json_data, dict):
                    gen = _codec_encode(f"sc_{cmd}", json_data)
            except Exception as e:
                log(f"[login] sc_{cmd} JSON 动态编码异常，降级至 blob: {e}", "WARN")

        # 3. 动态组包与压缩适配
        if gen is not None:
            # 若业务生成器直接返回了 dict 数据对象，在此统一进行 Protobuf 序列化
            if isinstance(gen, dict) and _codec_encode is not None:
                try:
                    gen = _codec_encode(f"sc_{cmd}", gen)
                except Exception as e:
                    log(f"[login] sc_{cmd} 动态生成 dict 转 Protobuf 异常: {e}", "WARN")
                    gen = None

        if cmd == 19039 and (gen == b"" or gen is None and not maybe_inflate(blob)[0]):
            continue
        if isinstance(gen, (bytes, bytearray)):
            frame = measure("动态帧封包", pack_login_payload, cmd, gen, header)
            dyn_hit += 1
        else:
            if fresh_save:
                raise RuntimeError(f'新档 sc_{cmd} 禁止回退录制玩家数据')
            # 4. 终极兜底：使用原始 blob 组帧
            if len(header) > 2 and header[2] == 1:
                if blob and blob[:2] not in (b"\x78\x9c", b"\x78\x01", b"\x78\xda", b"\x78\x5e"):
                    blob = zlib.compress(blob)
            elif len(header) > 2 and header[2] == 0:
                if blob and blob[:2] in (b"\x78\x9c", b"\x78\x01", b"\x78\xda", b"\x78\x5e"):
                    try:
                        blob = zlib.decompress(blob)
                    except Exception:
                        pass
            frame = rebuild(header, blob)

        planned.append((cmd, frame))

        if cmd == 24043 and archive_state is not None and not archive_delta_sent:
            archive_delta_sent = True
            unlocked, unread = archive_state
            delta = unread | (recorded_unlocks - unlocked)
            if (delta and login_policy.allows(24045) and 24045 not in suppressed_cmds
                    and not blocks_command(24045)):
                payload = _codec_encode("sc_24045", {"plot_list": sorted(delta)})
                if not isinstance(payload, bytes) or not payload:
                    raise RuntimeError("sc_24045 未读档案生成失败")
                packet = (pack_login_payload(24045, payload, archive_delta_header)
                          if archive_delta_header else pack_down(24045, payload))
                planned.append((24045, packet))
                dyn_hit += 1

        if cmd == 11001 and gen:
            from codec import decode
            from cultivate_hero_service import login_frames as cultivate_login_frames
            from pt_scroll_service import login_frames as pt_scroll_login_frames
            activities = measure("活动目录解码", decode, gen, "sc_11001").get("activity_list", [])
            for command, prepare in ((64077, cultivate_login_frames), (76151, pt_scroll_login_frames)):
                if login_policy.allows(command) and command not in suppressed_cmds:
                    for packet in prepare(db, uid, activities, _codec_encode):
                        planned.append((packet.cmd, pack_down(packet.cmd, packet.payload)))
                        dyn_hit += 1
            after_activity_directory = len(planned)
            if generator is not None:
                metadata = measure("活动元数据生成", tuple, activity_metadata(
                    db, uid, activities, now_ts=special_now,
                    allowed=lambda command: login_policy.allows(command)
                    and command not in suppressed_cmds and not blocks_command(command),
                    recorded_monster=recorded_states.get(83401)))

        # 梦境再构联动补发 45001（普通首领列表）与 45101（进阶首领列表）
        if cmd == 45201 and generator is not None:
            for extra_cmd in BOSS_LOGIN_FOLLOWUPS:
                if not login_policy.allows(extra_cmd) or extra_cmd in suppressed_cmds:
                    continue
                try:
                    ext_gen = performance.generate(
                        generator, extra_cmd, uid=uid, db=db, res_version=login_res_version
                    )
                    if not ext_gen:
                        continue
                    ext_frame = pack_down(extra_cmd, ext_gen)
                except Exception as e:
                    log(f"[login] 联动下发 sc_{extra_cmd} 异常: {e}", "WARN")
                    continue
                planned.append((extra_cmd, ext_frame))
                dyn_hit += 1

    performance.phase("逐帧生成与封包")
    insert_activity_metadata(planned, metadata_slots, metadata, after_activity_directory, _codec_encode)
    planned = validate_regression_frames(planned, log)
    dyn_hit += len(metadata)
    if not planned or planned[-1][0] != 10201:
        raise RuntimeError("登录计划缺少末尾 sc_10201")
    result = LoginPlan(tuple(planned), dyn_hit, performance.commands)
    performance.phase("排序校验")
    return result


def send_login_flood(sock, db, uid, generator, frame_delay=0.0, log=None, *,
                     shuffle_frames=False, prewarm=None, handler_ctx=None,
                     received_ns=None, heartbeat_ns=None):
    """Build once, then emit the complete login plan and report write timing."""
    log = log or (lambda *a, **k: None)
    if handler_ctx is not None:
        handler_ctx.regression_activity_loaded = False
    performance = _LoginPerformance()
    started_ns = performance.started_ns
    try:
        plan = build_login_plan(db, uid, generator, log=log, prewarm=prewarm, performance=performance)
    except Exception:
        performance.report(log, uid, "组帧失败", time.perf_counter_ns(),
                           received_ns=received_ns, heartbeat_ns=heartbeat_ns)
        raise
    prepared_ns = time.perf_counter_ns()
    if not plan.frames:
        performance.report(log, uid, "缺少登录帧", prepared_ns,
                           received_ns=received_ns, heartbeat_ns=heartbeat_ns)
        return 0, 0

    frames = plan.frames
    if shuffle_frames:
        frames = list(frames)
        random.shuffle(frames)
        order = ",".join(str(cmd) for cmd, _ in frames)
        log(f"[login-shuffle] 乱序计划 {len(frames)} 帧，发送顺序 {order}", "INFO")

    sent = 0
    sent_bytes = 0
    status = "发送中断"
    first_frame_ns = login_marker_ns = last_frame_ns = None
    send_finished_ns = None

    def elapsed_ms(end_ns):
        return "-" if end_ns is None else f"{(end_ns - started_ns) / 1_000_000:.2f}"

    send_started_ns = time.perf_counter_ns()
    sock.settimeout(5)
    try:
        for cmd, frame in frames:
            if sent and frame_delay:
                time.sleep(frame_delay)
            sock.sendall(frame)
            last_frame_ns = time.perf_counter_ns()
            sent += 1
            sent_bytes += len(frame)
            if first_frame_ns is None:
                first_frame_ns = last_frame_ns
            if cmd == 10201:
                login_marker_ns = last_frame_ns

        send_finished_ns = last_frame_ns
        status = "完成"
        try:
            from ai_translator import AITranslator
            AITranslator.get_instance(db=db).trigger_login_greeting(uid, db=db)
        except Exception as exc:
            log(f"[login] AI 节日问候联动异常: {exc}", "WARN")
    except OSError as exc:
        send_finished_ns = time.perf_counter_ns()
        log(f"[login] 洪流中断: {exc} after {sent} frames", "WARN")
        raise
    finally:
        if send_finished_ns is None:
            send_finished_ns = time.perf_counter_ns()
        sock.settimeout(None)
        finished_ns = time.perf_counter_ns()
        task_calls, task_ns = plan.generation_timings[28001]
        draw_calls, draw_ns = plan.generation_timings[16015]
        log(
            f"[login] 登录耗时(ms): 准备={elapsed_ms(prepared_ns)} 首帧={elapsed_ms(first_frame_ns)} "
            f"10201={elapsed_ms(login_marker_ns)} 末帧={elapsed_ms(last_frame_ns)} 总计={elapsed_ms(finished_ns)} "
            f"28001生成={task_ns / 1_000_000:.2f}({task_calls}次) "
            f"16015生成={draw_ns / 1_000_000:.2f}({draw_calls}次)"
        )
        performance.report(log, uid, status, prepared_ns, received_ns=received_ns,
                           heartbeat_ns=heartbeat_ns, sent=sent, planned=len(frames),
                           sent_bytes=sent_bytes, send_ns=send_finished_ns - send_started_ns)
    log(f"[login] 登录洪流完成: {sent}/{len(frames)} 帧（动态 {plan.dynamic_count}）")
    if handler_ctx is not None:
        handler_ctx.regression_activity_loaded = any(cmd == 62011 for cmd, _ in frames)
    return sent, plan.dynamic_count


if __name__ == "__main__":
    _cur = os.path.dirname(os.path.abspath(__file__))
    if _cur not in sys.path:
        sys.path.insert(0, _cur)
    from account_db import get_db
    import generator
    db = get_db()
    frames = load_login_push(db)
    print(f"login_push: {len(frames)} 帧；generator动态帧:",
          sorted({c for _, c, _, _, d, _ in frames if d}))
    json_count = sum(1 for _, _, _, _, _, pj in frames if pj)
    print(f"payload_json 明文帧覆盖: {json_count}/{len(frames)}")
    ok = 0
    for _, c, _, _, d, pj in frames:
        if d:
            p = generator.gen_payload(c, uid=generator.DEFAULT_UID, db=db)
            ok += 1 if p else 0
    print(f"generator 动态生成 dry-run: {ok} 成功")
