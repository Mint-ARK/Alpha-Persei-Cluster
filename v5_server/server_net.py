# -*- coding: utf-8 -*-
"""
server_net.py — V5 网络层（唯一碰 socket 的模块）

职责（老大定稿：组件独立模块，单向依赖）：
- TCP 监听（gateway/game）、每连接一线程
- 收帧 → transport 切帧/解 zlib → CoreRequest → core.dispatch → 组帧回发
- idx/srv 由网络层分配（传输计数，CORE 不碰）
- 登录洪流：replay 模块激活时 cs_10200 走素材流

依赖：transport（帧层）+ core（CORE 分发）。被 main.py 装配。
"""
import os
import ipaddress
import json
import mimetypes
import socket
import socketserver
import sys
import time
import threading
import collections
import uuid

_CUR_DIR = os.path.dirname(os.path.abspath(__file__))
if _CUR_DIR not in sys.path:
    sys.path.insert(0, _CUR_DIR)

import core as core_mod        # noqa: E402  CoreRequest/Connection/Core
import generator as _gen       # noqa: E402
from transport import pack_down, unpack_up, FrameParser  # noqa: E402
import cdn_proxy               # noqa: E402  官方 CDN 穿透与动态抓包器
import gen_cert                # noqa: E402  局域网 IP 与证书工具
from logger import log as _logger_log

_HOST_IP = [gen_cert.get_default_lan_ip()]


def get_host_ip():
    """获取当前配置的宿主机局域网 IP。"""
    return _HOST_IP[0]


def set_host_ip(ip):
    """设置宿主机局域网 IP。"""
    if ip and ip != "0.0.0.0":
        _HOST_IP[0] = str(ip)


_LATEST_CLIENT_PLATFORM = ["pc"]
_LOOPBACK_PEERS = ('127.0.0.1', '::1')
_PC_INSTALL_URLS = {
    '307': 'https://packaging.ys4fun.com/packagepc/prod/307/AetherGazer_zh_cn_ali_prod_307_210_3_windows_limit_sdk_release_W12000000_5FF9A0158EA7C050D03D419F16DB8625.zip',
    '308': 'https://packaging.ys4fun.com/packagepc/prod/308/AetherGazer_zh_cn_ali_prod_308_301_6_windows_limit_sdk_release_W12000000_5A998C200FB8FBDB86E4D28EE49B942A.zip',
}


def get_latest_client_platform() -> str:
    """获取最近一次连接或识别到的游戏客户端平台（'pc' / 'ios' / 'android'）。"""
    return _LATEST_CLIENT_PLATFORM[0]


def record_client_platform(plat: str):
    """记录客户端平台类型。"""
    if plat in ("ios", "android", "pc"):
        _LATEST_CLIENT_PLATFORM[0] = plat


# 全量数据初始化/快照帧（通常仅在登录洪流或初次拉取时全量下发一次）：
# 运行时业务操作中若被二次推送，极易因空包清空客户端对应系统内存（如 17009 空包清空材料，14009 空包清空英雄），
# 或引发客户端大列表重排刷新卡顿。通用网络层检测到此类帧二次推送时显式报警，方便后续开发与智能体缉查定位。
FULL_SYNC_FRAMES = {
    17009,  # 材料全量 (InitMaterialList -> materialList_ = {})，原子替代帧: 17023
    17007,  # 过期材料全量 (InitExpiredMaterialList -> expiredMaterialList_ = {})
    13009,  # 刻印全量 (EquipInit -> 全量重排与刷新)，原子替代帧: 13019
    14001,  # 英雄初始数据
    14009,  # 英雄/碎片全量 (InitHero -> 清空重置全部英雄内存)，原子替代帧: 14007
    46001,  # 钥从全量 (InitServant -> 全量重建)，原子替代帧: 46011/46013
    50001,  # 刻印芯片全量
    23009,  # 玩家信息全量
}


# ---------------- 真实服务端网络吞吐计量器 (ServerTrafficTracker) ----------------

class ServerTrafficTracker:
    """服务端真实网络传输流量计量器（线程安全，支持 1Hz 瞬时吞吐率计算）。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._total_bytes = 0
        self._last_ts = time.time()
        self._last_total = 0
        self._current_kbps = 0.0

    def record_bytes(self, n):
        """记录传输的字节数（收/发均计入吞吐）。"""
        if n and n > 0:
            with self._lock:
                self._total_bytes += int(n)

    def get_throughput_kbps(self):
        """计算并获取当前瞬时网络吞吐（KB/s）。若无通信则返回 0.0。"""
        with self._lock:
            now = time.time()
            dt = now - self._last_ts
            if dt >= 0.5:
                delta_bytes = self._total_bytes - self._last_total
                kbps = (delta_bytes / 1024.0) / dt
                self._current_kbps = round(max(0.0, kbps), 1)
                self._last_ts = now
                self._last_total = self._total_bytes
            return self._current_kbps


traffic_tracker = ServerTrafficTracker()


def _resolve_static_web_file(static_web_dir, request_path):
    """Resolve a /web or /static_web asset without permitting path traversal."""
    if request_path.startswith("/web/"):
        relative = request_path[len("/web/"):]
    elif request_path.startswith("/static_web/"):
        relative = request_path[len("/static_web/"):]
    else:
        return None
    relative = relative.replace("\\", "/")
    root = os.path.realpath(static_web_dir)
    candidate = os.path.realpath(os.path.join(root, *relative.split("/")))
    try:
        if os.path.commonpath((root, candidate)) != root:
            return None
    except ValueError:
        return None

    if os.path.isfile(candidate):
        return candidate

    # 动态 WebP 透明回退与互转：若请求 .png / .jpg 文件但本地已瘦身为 .webp，透明返回 .webp
    lower_cand = candidate.lower()
    if lower_cand.endswith((".png", ".jpg", ".jpeg")):
        webp_candidate = os.path.splitext(candidate)[0] + ".webp"
        if os.path.isfile(webp_candidate):
            return webp_candidate
    elif lower_cand.endswith(".webp"):
        png_candidate = os.path.splitext(candidate)[0] + ".png"
        if os.path.isfile(png_candidate):
            return png_candidate
    return None


# ---------------- 在线游戏客户端 TCP 长连接管理 (Online Game Connections) ----------------

_online_conns_lock = threading.Lock()
_ai_sticker_delivery_lock = threading.Lock()
_online_game_conns = {}  # uid (int) -> set of conn

# A gateway socket only hands the client over to game TCP. Keep it until the
# matching game handshake succeeds, then close it so the native client can
# connect to another slot after logout. Key by a unique handoff token as well
# as peer/slot/UID; two saves may deliberately share the same legacy UID.
_gateway_handoffs_lock = threading.Lock()
_gateway_handoffs = {}


def _gateway_handoff_key(peer_ip, login_data):
    if not isinstance(login_data, dict):
        return None
    try:
        peer = ipaddress.ip_address(peer_ip)
        peer = str(getattr(peer, 'ipv4_mapped', None) or peer)
        slot = int(login_data.get('server_id', 0))
        uid = int(login_data.get('user_id', 0))
        token = str(login_data.get('gstoken') or '')
        if slot > 0 and uid > 0 and token:
            return peer, slot, uid, token
    except (ValueError, TypeError):
        pass
    return None


def _forget_gateway_handoff(gateway_socket):
    with _gateway_handoffs_lock:
        for key in [k for k, value in _gateway_handoffs.items() if value is gateway_socket]:
            _gateway_handoffs.pop(key)


def _register_gateway_handoff(gateway_socket, peer_ip, login_data):
    key = _gateway_handoff_key(peer_ip, login_data)
    if key is not None:
        with _gateway_handoffs_lock:
            for old_key in [k for k, value in _gateway_handoffs.items() if value is gateway_socket]:
                _gateway_handoffs.pop(old_key)
            _gateway_handoffs[key] = gateway_socket


def _complete_gateway_handoff(peer_ip, login_data):
    key = _gateway_handoff_key(peer_ip, login_data)
    with _gateway_handoffs_lock:
        gateway_socket = _gateway_handoffs.pop(key, None)
    if gateway_socket is None:
        return False
    try:
        # Wake the gateway thread's recv; TCPServer owns final socket closure.
        gateway_socket.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    return True


def register_game_conn(conn, uid):
    """注册在线游戏 TCP 长连接（支持 uid 动态更新与多连接共存）。"""
    if conn is None or not uid:
        return
    with _online_conns_lock:
        uid_int = int(uid)
        s = _online_game_conns.setdefault(uid_int, set())
        s.add(conn)


def unregister_game_conn(conn, uid=None):
    """注销在线游戏 TCP 长连接。"""
    if conn is None:
        return
    with _online_conns_lock:
        if uid:
            uid_int = int(uid)
            s = _online_game_conns.get(uid_int)
            if s:
                s.discard(conn)
                if not s:
                    _online_game_conns.pop(uid_int, None)
        else:
            to_remove = []
            for u, s in _online_game_conns.items():
                s.discard(conn)
                if not s:
                    to_remove.append(u)
            for u in to_remove:
                _online_game_conns.pop(u, None)


def get_online_uids(save_path=None):
    """获取当前在线 UID，可按已挂载存档路径过滤。"""
    expected = os.path.normcase(os.path.abspath(save_path)) if save_path else None
    with _online_conns_lock:
        if expected is None:
            return list(_online_game_conns)
        return [uid for uid, conns in _online_game_conns.items()
                if any((path := getattr(getattr(conn, 'db', None), 'path', None))
                       and os.path.normcase(os.path.abspath(path)) == expected for conn in conns)]


def run_while_save_offline(path, uid, action, *, busy_message='请先退出这个存档的游戏账号，再重置本期'):
    """Keep game registration and a selected save's offline mutation mutually exclusive."""
    expected = os.path.normcase(os.path.realpath(path))
    with _online_conns_lock:
        for owner, connections in _online_game_conns.items():
            for connection in connections:
                mounted = getattr(getattr(connection, 'db', None), 'path', None)
                if (mounted and os.path.normcase(os.path.realpath(mounted)) == expected
                        or not mounted and owner == uid):
                    raise ValueError(busy_message)
        return action()


def active_version_for_save(path):
    if not path:
        return None
    expected = os.path.normcase(os.path.abspath(path))
    with _online_conns_lock:
        values = {getattr(conn, 'resource_version', None)
                  for group in _online_game_conns.values() for conn in group
                  if getattr(getattr(conn, 'db', None), 'path', None)
                  and os.path.normcase(os.path.abspath(conn.db.path)) == expected
                  and getattr(conn, 'resource_version', None)}
    return next(iter(values)) if len(values) == 1 else None


def push_paid_entitlements(uid, expected_db):
    """Push only into the selected save, even when another save shares its UID."""
    import generator
    with _online_conns_lock:
        conns = [c for c in _online_game_conns.get(int(uid), [])
                 if getattr(c, 'db', None) is expected_db]
    pushed = 0
    for conn in conns:
        try:
            import res_version_manager as versions
            with versions.connection_version(getattr(conn, 'resource_version', None)):
                packets = [(cmd, generator.gen_payload(cmd, uid=int(uid), db=expected_db))
                           for cmd in (34031, 34023, 34101)]
                packets.append((17023, generator.gen_payload(17023, uid=int(uid), db=expected_db,
                                                           touched_items={14}, strict=True)))
            for cmd, payload in packets:
                if not payload:
                    raise ValueError(f'权益刷新sc_{cmd}为空')
                conn.send_push(cmd, payload)
            pushed += 1
        except Exception as exc:
            if hasattr(conn, 'log'):
                conn.log(f'[PUSH] 权益更新失败: {exc}', 'WARN')
    push_mail_notice(uid, expected_db=expected_db)
    return pushed


def push_mail_notice(uid, expected_db=None):
    """主动向指定 UID 的在线长连接下发 sc_30001（未读红点摘要通知帧）。
    返回成功下发通知的客户端连接数。
    """
    try:
        uid_int = int(uid)
    except (TypeError, ValueError):
        return 0

    with _online_conns_lock:
        conns = list(_online_game_conns.get(uid_int, []))
    if expected_db is not None:
        conns = [conn for conn in conns if getattr(conn, 'db', None) is expected_db]
    if not conns:
        return 0

    conn0 = conns[0]
    db = getattr(conn0, "db", None)
    codec_encode = getattr(conn0, "codec_encode", None)
    if not db or not codec_encode:
        try:
            from account_db import get_db
            db = db or get_db()
        except Exception:
            pass

    if not db or not codec_encode:
        return 0

    try:
        from mail_service import MailService
        summary = MailService.get_instance(db).get_login_summary(uid_int)
        payload = codec_encode("sc_30001", summary)
        if not payload:
            return 0
    except Exception as _e:
        if hasattr(conn0, "log"):
            conn0.log(f"[PUSH] 构建 sc_30001 异常: {_e}", "WARN")
        return 0

    pushed_count = 0
    for c in conns:
        try:
            if hasattr(c, "send_push"):
                c.send_push(30001, payload)
                pushed_count += 1
        except Exception as _pe:
            if hasattr(c, "log"):
                c.log(f"[PUSH] push_mail_notice 异常: {_pe}", "WARN")

    return pushed_count


def push_ai_proactive_message(uid, char_id, message_id, message, expected_db):
    """Push a persisted greeting only to initialized connections of its owning save."""
    with _online_conns_lock:
        conns = [conn for conn in _online_game_conns.get(int(uid), ())
                 if getattr(conn, 'db', None) is expected_db
                 and getattr(conn, 'login_ready', False)]
    character = expected_db.get_ai_character(char_id)
    if not character:
        return False
    delivered = False
    for conn in conns:
        try:
            payload = conn.codec_encode('sc_19039', {'friend_msg_list': [{
                'chat_base_info': {
                    'id': int(char_id), 'user_profile_base': {
                        'nick': str(character['char_name']),
                        'icon': int(character.get('avatar_icon') or 1084),
                        'icon_frame': int(character.get('icon_frame') or 2001)},
                    'type': 1, 'content': message['content'],
                    'timestamp': int(message['timestamp']), 'msg_id': int(message_id),
                    'ip_location': str(character.get('ip_location') or '未知'), 'jump_link': ''},
                'receive_uid': int(uid)}]})
            if payload and conn.send_push(19039, payload) is True:
                delivered = True
        except Exception:
            _logger_log('[AIHello] 私聊推送失败，保留原消息等待重登补送', 'WARN')
    return delivered


def push_pending_ai_stickers(uid, expected_db):
    """Deliver persisted Web stickers to ready game connections on the same save."""
    uid = int(uid)
    with _ai_sticker_delivery_lock:
        with _online_conns_lock:
            conns = [conn for conn in _online_game_conns.get(uid, ())
                     if getattr(conn, "db", None) is expected_db and getattr(conn, "login_ready", False)]
        if not conns:
            return
        try:
            users = expected_db.query("SELECT nick,portrait,icon_frame FROM users WHERE uid=?", (uid,))
            if not users:
                return
            user = users[0]
            pending = expected_db.query(
                "SELECT m.item_id, f.msg_id, f.peer_uid, f.content, f.timestamp "
                "FROM ops_common m JOIN friend_chat f ON f.uid=m.uid "
                "AND f.msg_id=json_extract(m.value_json,'$.msg_id') "
                "WHERE m.uid=? AND m.kind='ai_chat_sticker' AND f.sender_uid=? "
                "AND json_extract(m.value_json,'$.pending')=1 ORDER BY f.msg_id",
                (uid, uid),
            )
            for row in pending:
                message = {
                    "chat_base_info": {
                        "id": uid,
                        "user_profile_base": {
                            "nick": user["nick"] or f"管理员{uid}",
                            "icon": int(user["portrait"] or 1084),
                            "icon_frame": int(user["icon_frame"] or 2001),
                        },
                        "type": 2,
                        "content": row["content"],
                        "timestamp": row["timestamp"],
                        "msg_id": row["msg_id"],
                        "ip_location": "同服",
                        "jump_link": "",
                    },
                    "receive_uid": row["peer_uid"],
                }
                delivered = False
                for conn in conns:
                    try:
                        payload = conn.codec_encode("sc_19039", {"friend_msg_list": [message]})
                        if payload and conn.send_push(19039, payload) is True:
                            delivered = True
                    except Exception:
                        _logger_log("[AIChat] 原生表情推送失败，等待重新投递", "WARN")
                if delivered:
                    expected_db.execute(
                        "UPDATE ops_common SET value_json=json_set(value_json,'$.pending',0) "
                        "WHERE uid=? AND kind='ai_chat_sticker' AND item_id=?",
                        (uid, row["item_id"]),
                    )
        except Exception:
            _logger_log("[AIChat] 读取或更新待投递表情失败", "WARN")


class GameHandler(socketserver.StreamRequestHandler):
    """game TCP 连接处理：收帧 → CORE 分发 → 组帧回发。
    server 属性由 ThreadedServer 装配注入（core/db/generator/codec/replay/material/frame_delay）。"""

    def handle(self):
        peer = f"{self.client_address[0]}:{self.client_address[1]}"
        self.server.core.log(f"[TCP:{self.server.game_port}] [{peer}] 连接建立", "INFO")
        uid = _gen.DEFAULT_UID  # 雏形：登录后 uid 绑定（后续接登录链）
        conn = core_mod.Connection(uid=uid, db=self.server.db,
                                   generator=self.server.generator,
                                   codec_encode=self.server.codec_encode,
                                   codec_decode=self.server.codec_decode,
                                   log=self.server.core.log)

        sent_sc_counts = collections.defaultdict(int)
        self.sent_sc_counts = sent_sc_counts

        def _check_secondary_full_frame(sc_cmd, trigger_source):
            sent_sc_counts[sc_cmd] += 1
            if sc_cmd in FULL_SYNC_FRAMES and sent_sc_counts[sc_cmd] > 1:
                self.server.core.log(
                    f"[server_net][WARN] SC_{sc_cmd} 检测到二次推送，出现问题时需要缉查是否要替换为原子帧 ({trigger_source})",
                    "WARN"
                )

        _send_lock = threading.Lock()

        def _send_push(sc_cmd, payload, flag=0):
            try:
                _check_secondary_full_frame(sc_cmd, "push")
                with _send_lock:
                    srv = (conn.seq[0] if hasattr(conn, "seq") and conn.seq else 0) + 1
                    if hasattr(conn, "seq") and conn.seq:
                        conn.seq[0] = srv
                    raw = pack_down(sc_cmd, payload, 0, srv, flag=flag, compress=None)
                    traffic_tracker.record_bytes(len(raw))
                    self.request.sendall(raw)
                self.server.core.log(f"[PUSH #{srv}] -> SC_{sc_cmd} | Size: {len(payload)}B | flag={flag}", "INFO")
                return True
            except Exception as _e:
                self.server.core.log(f"[PUSH] SC_{sc_cmd} 推送异常: {_e}", "WARN")
                return False

        conn.send_push = _send_push
        register_game_conn(conn, conn.uid)
        fp = FrameParser("up")
        self.request.settimeout(1.0)
        import res_version_manager as _versions
        version_scope = _versions.enter_connection_version()
        try:
            while True:
                try:
                    data = self.request.recv(65536)
                    received_ns = time.perf_counter_ns()
                    if data:
                        traffic_tracker.record_bytes(len(data))
                except socket.timeout:
                    # 挂机/空闲滴答：检查在线体力是否未满且到达 360 秒，若满足主动推送 sc_15009
                    if conn.uid:
                        try:
                            import fatigue_service as _fs
                            _fs.check_and_push_fatigue(conn, conn.uid, self.server.db, self.server.codec_encode)
                        except Exception:
                            pass
                    continue
                if not data:
                    break
                # 调试期诊断：每次 recv 的原始数据（前 60B hex）+ 切帧结果
                self.server.core.log(
                    f"[TCP:{self.server.game_port}] recv {len(data)}B buf前={len(fp.buf)}B "
                    f"hex={data[:60].hex(' ')}", "DEBUG")
                frames_in = []
                for frame in fp.feed(data):
                    try:
                        up = unpack_up(frame)
                    except Exception as e:
                        # 调试期记录吞帧（防静默丢请求导致客户端卡）
                        self.server.core.log(
                            f"[TCP:{self.server.game_port}] 吞帧 {len(frame)}B 异常: {e} "
                            f"hex={frame[:10].hex(' ') if len(frame) > 4 else frame.hex(' ')}", "WARN")
                        continue
                    frames_in.append(up)
                heartbeat_ns = None
                if frames_in:
                    commands = [up["cmd"] for up in frames_in]
                    self.server.core.log(
                        f"[TCP:{self.server.game_port}] 本次切帧 {len(frames_in)} 个 buf剩={len(fp.buf)}B "
                        f"cmds={commands}", "DEBUG")
                    # 注入客户端活跃心跳脉冲（滑动时间窗口记录在线时长）
                    if conn.uid and conn.resource_version:
                        heartbeat_started_ns = time.perf_counter_ns() if 10200 in commands else None
                        try:
                            from lazy_timer import lazy_timer
                            lazy_timer.pulse_heartbeat(conn.to_handler_ctx(), conn.uid)
                        except Exception:
                            pass
                        finally:
                            if heartbeat_started_ns is not None:
                                heartbeat_ns = time.perf_counter_ns() - heartbeat_started_ns
                for up in frames_in:
                    cmd = up["cmd"]
                    # 登录洪流（10200 触发）——DB 驱动（login_push 表 + generator 动态帧）
                    # 2026-08-16 阶段2：重放系统从功能链路退役，洪流不再读素材文件
                    if cmd == 10200:
                        conn.login_ready = False
                        import login as _login
                        sent, _ = _login.send_login_flood(
                            self.request, self.server.db, conn.uid,
                            self.server.generator, frame_delay=self.server.frame_delay,
                            log=self.server.core.log,
                            shuffle_frames=getattr(self.server, 'shuffle_login_frames', False),
                            prewarm=getattr(self.server, 'login_prewarm', None),
                            handler_ctx=conn.to_handler_ctx(), received_ns=received_ns,
                            heartbeat_ns=heartbeat_ns)
                        if sent == 0:
                            return
                        # 登录洪流完成：标记全量初始化帧已下发首次初态基准
                        for _init_sc in FULL_SYNC_FRAMES:
                            sent_sc_counts[_init_sc] = max(1, sent_sc_counts[_init_sc])
                        # [Boss Directive] 登录洪流下发完毕，广播/注册激活在线体力主动定时器与长连接连接池
                        register_game_conn(conn, conn.uid)
                        conn.login_ready = True
                        push_pending_ai_stickers(conn.uid, conn.db)
                        try:
                            import ai_proactive_service  # registers GAME_LOGIN_READY subscriber
                            from event_bus import Events, bus
                            bus.emit(Events.GAME_LOGIN_READY, conn, conn.uid)
                        except Exception as _aie:
                            self.server.core.log(f"[AIHello] 登录主动问候入口异常: {_aie}", "WARN")
                        try:
                            import fatigue_service as _fs
                            _fs.register_active_conn(conn)
                        except Exception as _fse:
                            self.server.core.log(f"[Fatigue] 注册主动定时器异常: {_fse}", "WARN")
                        continue
                    # 登录验证帧（10042→10043）——原生动态生成
                    if cmd == 10042:
                        dec_up = None
                        try:
                            dec_up = self.server.codec_decode(up["payload"], "cs_10042")
                            if isinstance(dec_up, dict) and dec_up.get("user_id"):
                                old_uid = conn.uid
                                new_uid = int(dec_up["user_id"])
                                if new_uid != old_uid:
                                    unregister_game_conn(conn, old_uid)
                                    conn.uid = new_uid
                                    register_game_conn(conn, conn.uid)
                        except Exception:
                            pass
                        try:
                            from client_version import resolve
                            binding = resolve(dec_up, local_pc=self.client_address[0] in _LOOPBACK_PEERS)
                            conn.client_platform = binding['platform']
                            conn.resource_version = binding['version']
                            _versions.enter_connection_version(conn.resource_version)
                            self.server.core.log(
                                f"[CLIENT-VERSION] uid={conn.uid} platform={conn.client_platform or 'legacy'} "
                                f"reported={binding['reported'] or '-'} advertised={binding['advertised'] or '-'} "
                                f"native={conn.resource_version} reason={binding['reason']}", 'INFO')
                        except (ValueError, OSError) as error:
                            self.server.core.log(f'[CLIENT-VERSION] 无法绑定登录资源版本: {error}', 'ERROR')
                            failure = pack_down(10043, self.server.codec_encode('sc_10043', {'result': 2}),
                                                up['index'], up['server_idx'] + 1)
                            self.request.sendall(failure)
                            return
                        d_10043 = {
                            "result": 0,
                            "register_timestamp": 1690000000,
                            "timestamp": int(time.time()),
                            "verify_timestamp": 316800,
                            "uid_sign": "mock_uid_sign"
                        }
                        payload = self.server.codec_encode("sc_10043", d_10043) or b"\x08\x00\x10\x80\xb5\xed\xa5\x06\x18\x96\x96\xc5\xd4\x06\x20\x80\xab\x13\x2a\x09\x6d\x6f\x63\x6b\x5f\x73\x69\x67\x6e"
                        out = pack_down(10043, payload, up["index"], up["server_idx"] + 1)
                        traffic_tracker.record_bytes(len(out))
                        self.request.sendall(out)
                        if _complete_gateway_handoff(self.client_address[0], dec_up):
                            self.server.core.log("[GAME] 登录交接完成，回收对应网关连接", "INFO")
                        self.server.core.log(f"[GAME] cs_10042 → sc_10043（原生动态生成，uid={conn.uid}）", "INFO")
                        continue
                    # CORE 分发
                    req = core_mod.CoreRequest(cmd, up["payload"], uid=conn.uid,
                                               index=up["index"], server_idx=up["server_idx"])
                    try:
                        resp = self.server.core.dispatch(req, conn)
                    except Exception as _de:
                        self.server.core.log(f"[GAME] 处理 CS_{cmd} 内部异常已隔离: {_de}", "ERROR")
                        continue
                    src_tag = str(getattr(resp, "src", "dynamic") or "dynamic").upper()
                    if not resp.reply:
                        self.server.core.log(f"CS_{cmd} -> (No Reply) | Source: [{src_tag}]", "DEBUG", module="NET", to_console=False)
                        continue
                    # 组帧回发（idx 回显请求，srv 递增；91xxx 用连接级）
                    out = b""
                    next_srv = up["server_idx"] + 1
                    for f in resp.frames:
                        srv = f["srv"] if f["srv"] is not None else next_srv
                        _check_secondary_full_frame(f["sc"], f"cmd=CS_{cmd}")
                        # compress=None = 自动：payload>10KB 就 deflate（与真实服务器一致）。
                        try:
                            out += pack_down(f["sc"], f["payload"], up["index"], srv,
                                             flag=f["flag"], compress=None)
                        except Exception as _pe:
                            # 单帧组装失败只丢这一帧并留日志，不连坐整条连接
                            self.server.core.log(
                                f"CS_{cmd} -> SC_{f['sc']} 组帧失败已丢弃: {_pe}", "ERROR", module="NET")
                            continue
                        # 底层逐帧写入底账文件，控制台由 LOGISTICS 物流日志高亮呈现
                        self.server.core.log(
                            f"[FRAME #{srv}] CS_{cmd} -> SC_{f['sc']} | Source: [{src_tag}] | Size: {len(f['payload'])}B | flag={f.get('flag', 0)}",
                            "DEBUG", module="NET", to_console=False
                        )
                        next_srv = srv + 1
                    if out:
                        traffic_tracker.record_bytes(len(out))
                        with _send_lock:
                            self.request.sendall(out)
        except (ConnectionResetError, BrokenPipeError, OSError):
            pass
        finally:
            conn.login_ready = False
            try:
                unregister_game_conn(conn, conn.uid)
            except Exception:
                pass
            try:
                import fatigue_service as _fs
                _fs.unregister_active_conn(conn)
            except Exception:
                pass
            if conn.uid:
                try:
                    from lazy_timer import lazy_timer
                    lazy_timer.on_disconnect(conn.to_handler_ctx(), conn.uid)
                except Exception:
                    pass
            try:
                self.server.core.log(f"[TCP:{self.server.game_port}] [{peer}] 连接关闭", "INFO")
            finally:
                _versions.leave_connection_version(version_scope)


class ThreadedServer(socketserver.ThreadingTCPServer):
    """每连接一线程 TCP 服务器。main 装配后注入依赖。"""
    allow_reuse_address = True
    daemon_threads = True


class GatewayHandler(socketserver.StreamRequestHandler):
    """gateway TCP 连接（8102）：登录握手 + 心跳。

    10038 → 原生 SC_10039（下发目标 game TCP 端口 + 动态时间戳）
    10042 → 原生 SC_10043（登录验证）
    10050 → 原生 SC_10051（心跳）
    """

    def handle(self):
        peer = f"{self.client_address[0]}:{self.client_address[1]}"
        self.server.core.log(f"[GW:{self.server.gw_port}] [{peer}] 连接建立", "INFO")
        gw_resp_map = self.server.material.get("gw_resp_map") or {} if self.server.material else {}
        fp = FrameParser("up")
        gateway_login_ok = False
        try:
            while True:
                data = self.request.recv(65536)
                if not data:
                    break
                traffic_tracker.record_bytes(len(data))
                for frame in fp.feed(data):
                    try:
                        up = unpack_up(frame)
                    except Exception as e:
                        # 调试期记录吞帧
                        self.server.core.log(
                            f"[GW:{self.server.gw_port}] 吞帧 {len(frame)}B 异常: {e} "
                            f"hex={frame[:10].hex(' ') if len(frame) > 4 else frame.hex(' ')}", "WARN")
                        continue
                    cmd = up["cmd"]
                    out = b""
                    close_after_reply = False
                    if cmd == 10038:
                        # Control slots and delete-mode selections only use
                        # the gateway. They must never continue to game login.
                        gateway_login_ok = False
                        close_after_reply = True
                        # 动态判断客户端来源（本机 127.0.0.1 或 局域网 IP）
                        sock_ip = self.request.getsockname()[0] if hasattr(self.request, "getsockname") else "127.0.0.1"
                        peer_ip = self.client_address[0] if hasattr(self, "client_address") else "127.0.0.1"
                        lan_ip = getattr(self.server, "host_ip", None) or _HOST_IP[0] or get_host_ip()
                        game_ip = "127.0.0.1" if peer_ip in ("127.0.0.1", "::1") else lan_ip

                        from save_slot_manager import (
                            get_slot_manager, port_to_slot_id, switch_active_database,
                            STATE_NORMAL, STATE_DELETE_MODE, STATE_CREATE_MODE, STATE_TIMEOUT_SECONDS,
                            SLOT_INDEX_NEW, SLOT_INDEX_DELETE_TOGGLE
                        )
                        base_gw = getattr(self.server, "base_gw_port", 8102)
                        game_p = self.server.game_port or 8105
                        slot_id = port_to_slot_id(self.server.gw_port, base_port=base_gw, game_port=game_p)
                        slot_mgr = get_slot_manager()
                        slot_mgr.configure_host(lan_ip)
                        with slot_mgr.gateway_action(peer_ip):
                            sess_state = slot_mgr.get_session_state(peer_ip)

                            if sess_state == STATE_CREATE_MODE:
                                if slot_id == SLOT_INDEX_NEW:
                                    _, msg = slot_mgr.toggle_create_mode(peer_ip)
                                else:
                                    _, msg = slot_mgr.create_preset_save(slot_id, peer_ip)
                                payload = self.server.codec_encode('sc_10039', {
                                    'result': 1005, 'ban_reason': msg,
                                    'unblocking_time': int(time.time()) + int(STATE_TIMEOUT_SECONDS),
                                    'user_id': _gen.DEFAULT_UID, 'timestamp': int(time.time()),
                                })
                                out = pack_down(10039, payload, up['index'], up['server_idx'] + 1)
                                self.server.core.log(f'[GW] 新建菜单 slot={slot_id}: {msg}', 'INFO')

                            elif slot_id == SLOT_INDEX_NEW:
                                _, msg = slot_mgr.toggle_create_mode(peer_ip)
                                d = {
                                    "result": 1005,  # ACCOUNT_BAN 原生弹窗
                                    "ban_reason": msg,
                                    "unblocking_time": int(time.time()) + int(STATE_TIMEOUT_SECONDS),
                                    "user_id": _gen.DEFAULT_UID,
                                    "timestamp": int(time.time()),
                                }
                                payload = self.server.codec_encode("sc_10039", d)
                                out = pack_down(10039, payload, up["index"], up["server_idx"] + 1)
                                self.server.core.log(f"[GW] Slot {slot_id} [新建存档菜单] -> 客户端 {peer_ip}", "INFO")

                            elif slot_id == SLOT_INDEX_DELETE_TOGGLE:
                                # Slot 2: 删除模式切换跳板
                                new_state, msg = slot_mgr.toggle_delete_mode(peer_ip)
                                d = {
                                    "result": 1005,  # ACCOUNT_BAN 原生弹窗提示
                                    "ban_reason": msg,
                                    "unblocking_time": int(time.time()) + int(STATE_TIMEOUT_SECONDS),
                                    "user_id": _gen.DEFAULT_UID,
                                    "timestamp": int(time.time()),
                                }
                                payload = self.server.codec_encode("sc_10039", d)
                                out = pack_down(10039, payload, up["index"], up["server_idx"] + 1)
                                self.server.core.log(f"[GW] Slot {slot_id} [状态机切换 -> {new_state}] -> 客户端 {peer_ip}", "INFO")

                            else:
                                # Slot 3..32: 真实存档业务槽
                                if sess_state == STATE_DELETE_MODE:
                                    # 删除模式下点击存档：执行安全软删除
                                    success, msg = slot_mgr.delete_slot_save(slot_id, peer_ip)
                                    d = {
                                        "result": 1005,
                                        "ban_reason": msg,
                                        "unblocking_time": int(time.time()) + int(STATE_TIMEOUT_SECONDS),
                                        "user_id": _gen.DEFAULT_UID,
                                        "timestamp": int(time.time()),
                                    }
                                    payload = self.server.codec_encode("sc_10039", d)
                                    out = pack_down(10039, payload, up["index"], up["server_idx"] + 1)
                                    self.server.core.log(f"[GW] Slot {slot_id} [执行删除] -> {msg} 客户端 {peer_ip}", "INFO")
                                else:
                                    # 正常游玩模式：检查并挂载存档进服
                                    mapping = slot_mgr.get_slot_mapping()
                                    slot_info = mapping.get(slot_id)
                                    if not slot_info or not slot_info.db_path or not os.path.isfile(slot_info.db_path):
                                        d = {
                                            "result": 1005,
                                            "ban_reason": "❌ 所选存档不存在或已被移除！请重新打开列表。",
                                            "unblocking_time": int(time.time()) + int(STATE_TIMEOUT_SECONDS),
                                            "user_id": _gen.DEFAULT_UID,
                                            "timestamp": int(time.time()),
                                        }
                                        payload = self.server.codec_encode("sc_10039", d)
                                        out = pack_down(10039, payload, up["index"], up["server_idx"] + 1)
                                        self.server.core.log(f"[GW] Slot {slot_id} [存档不存在] 客户端 {peer_ip}", "WARN")
                                    else:
                                        # 动态热切换数据库
                                        active_db = slot_mgr.get_active_db()
                                        if not (active_db and os.path.exists(active_db) and os.path.samefile(slot_info.db_path, active_db)):
                                            game_srv = getattr(self.server, "game_server", None)
                                            ok, switch_msg = switch_active_database(slot_info.db_path, core=self.server.core, game_server=game_srv)
                                            if ok:
                                                # 同步更新 gateway pool 各实例的 db 属性
                                                pool = getattr(self.server, "pool", None)
                                                if pool:
                                                    pool.db = self.server.core.db
                                                self.server.db = self.server.core.db
                                                self.server.core.log(f"[GW] 热切换数据库成功: {slot_info.save_name} ({slot_info.db_path})", "INFO")
                                            else:
                                                self.server.core.log(f"[GW] 热切换数据库失败: {switch_msg}", "ERROR")
                                                notice = self.server.codec_encode('sc_10039', {
                                                    'result': 1005,
                                                    'ban_reason': '存档加载失败，请重新选择。\n' + switch_msg,
                                                    'unblocking_time': int(time.time()) + int(STATE_TIMEOUT_SECONDS),
                                                    'timestamp': int(time.time()),
                                                })
                                                failure = pack_down(10039, notice, up['index'], up['server_idx'] + 1)
                                                traffic_tracker.record_bytes(len(failure))
                                                self.request.sendall(failure)
                                                return

                                        target_uid = slot_info.uid or _gen.DEFAULT_UID
                                        d = {
                                            "result": 0,
                                            "server_id": slot_id,
                                            "ip": game_ip,
                                            "port": self.server.game_port or 8105,
                                            "user_id": target_uid,
                                            "gstoken": uuid.uuid4().hex,
                                            "timestamp": int(time.time()),
                                        }
                                        from new_player_service import gateway_new_player
                                        d['is_new_player'] = 1 if gateway_new_player(self.server.db, target_uid) else 0
                                        payload = self.server.codec_encode("sc_10039", d)
                                        out = pack_down(10039, payload, up["index"], up["server_idx"] + 1)
                                        _register_gateway_handoff(self.request, peer_ip, d)
                                        gateway_login_ok = True
                                        close_after_reply = False
                                        self.server.core.log(
                                            f"[GW] 选服登录: Slot {slot_id} ({slot_info.save_name}) -> 下发 {game_ip}:{self.server.game_port or 8105}，UID: {target_uid}",
                                            "INFO"
                                        )
                    elif cmd == 10042:
                        if not gateway_login_ok:
                            out = pack_down(10043, self.server.codec_encode("sc_10043", {"result": 2}),
                                            up["index"], up["server_idx"] + 1)
                            traffic_tracker.record_bytes(len(out))
                            self.request.sendall(out)
                            return
                        # 原生下发 SC_10043（登录验证）
                        d = {
                            "result": 0,
                            "register_timestamp": 1690000000,
                            "timestamp": int(time.time()),
                            "verify_timestamp": 316800,
                            "uid_sign": "mock_uid_sign"
                        }
                        payload = self.server.codec_encode("sc_10043", d)
                        out = pack_down(10043, payload, up["index"], up["server_idx"] + 1)
                        self.server.core.log(f"[GW] cs_10042 → sc_10043（原生登录验证）", "INFO")
                    elif cmd == 10050:
                        # 心跳动态生成（verify_timestamp=316800 常量）
                        p = self.server.codec_encode(
                            "sc_10051",
                            {"state": 0, "timestamp": int(time.time()), "verify_timestamp": 316800}
                        ) or b"\x08\x00"
                        out = pack_down(10051, p, up["index"], up["server_idx"] + 1)
                    elif gw_resp_map and cmd in gw_resp_map:
                        # 其余心跳查表回放
                        raw = bytes.fromhex(gw_resp_map[cmd])
                        out = pack_down(cmd + 1, raw[11:], up["index"], up["server_idx"] + 1)
                    else:
                        self.server.core.log(f"[GW] 未知 cmd={cmd} 不回包", "WARN")
                    if out:
                        traffic_tracker.record_bytes(len(out))
                        self.request.sendall(out)
                        if close_after_reply:
                            # Returning hands the socket back to TCPServer,
                            # which finishes this request and closes it.
                            return
        except (ConnectionResetError, BrokenPipeError):
            pass
        except Exception:
            import traceback
            self.server.core.log(
                f"[GW:{self.server.gw_port}] [{peer}] 处理失败:\n{traceback.format_exc()}", "ERROR")
            # 编码资源损坏时仍给出可识别的非零 result，不再次调用故障编码器。
            if locals().get("cmd") in (10038, 10042):
                try:
                    self.request.sendall(pack_down(cmd + 1, b"\x08\x01",
                                                  up["index"], up["server_idx"] + 1))
                except OSError:
                    pass
        finally:
            _forget_gateway_handoff(self.request)
            self.server.core.log(f"[GW:{self.server.gw_port}] [{peer}] 连接关闭", "INFO")


class GatewayPool:
    """Gateway 端口池：监听 8102..8134 (跳过 8105)，映射 32 个区服槽位"""

    def __init__(self, servers, core=None, game_port=8105, game_server=None):
        self.servers = servers
        self.core = core
        self._game_port = game_port
        self.game_server = game_server
        self._threads = []

    @property
    def game_port(self):
        return self._game_port

    @game_port.setter
    def game_port(self, val):
        self._game_port = val
        for s in self.servers:
            s.game_port = val

    @property
    def db(self):
        return self.servers[0].db if self.servers else None

    @db.setter
    def db(self, val):
        for s in self.servers:
            s.db = val

    @property
    def gw_port(self):
        return self.servers[0].gw_port if self.servers else 8102

    def serve_forever(self):
        for s in self.servers[1:]:
            t = threading.Thread(target=s.serve_forever, daemon=True)
            t.start()
            self._threads.append(t)
        if self.servers:
            self.servers[0].serve_forever()

    def shutdown(self):
        # 并发向全部 32 个槽位发送停止请求，打破逐个串行等待轮询超时的卡顿
        for s in self.servers:
            try:
                s._BaseServer__shutdown_request = True
            except Exception:
                pass
        for s in self.servers:
            try:
                s.server_close()
            except Exception:
                pass

    def server_close(self):
        for s in self.servers:
            try:
                s.server_close()
            except Exception:
                pass


def start_gateway_server(port, core, db, generator, codec_encode, codec_decode,
                         material=None, host_ip=None, game_port=8105, game_server=None):
    """启动 gateway TCP 服务器池（支持 32 个区服槽位对应端口）。"""
    from save_slot_manager import TOTAL_SLOTS, slot_id_to_port
    servers = []
    for slot_id in range(1, TOTAL_SLOTS + 1):
        p = slot_id_to_port(slot_id, base_port=port, game_port=game_port)
        try:
            srv = ThreadedServer(("0.0.0.0", p), GatewayHandler)
            srv.core = core
            srv.db = db
            srv.generator = generator
            srv.codec_encode = codec_encode
            srv.codec_decode = codec_decode
            srv.material = material
            srv.gw_port = p
            srv.base_gw_port = port
            srv.host_ip = host_ip or _HOST_IP[0]
            srv.game_port = game_port
            srv.game_server = game_server
            servers.append(srv)
        except Exception as e:
            if core:
                core.log(f"[GW_POOL] 槽位 {slot_id} 绑定端口 {p} 异常: {e}", "WARN")

    pool = GatewayPool(servers, core=core, game_port=game_port, game_server=game_server)
    for s in servers:
        s.pool = pool
    return pool


# ---------------- HTTPS 层（Flask：原生 SDK 服务 + 直通登录 + 区服列表） ----------------

def build_https_app(core, material=None, game_port=8105, gw_port=8102, host_ip=None, *,
                    https_port=None, battle_port=None, start_time=None):
    """构建 Flask HTTPS 应用（原生 SDK 服务 + 直通鉴权 + 区服列表 + 官方 CDN 动态抓包代理）。

    1. 支持 Token 快速登录（秒进游戏，杜绝超时与降级验证码）
    2. 支持任意账密免验直通登录（留空方法口子，随时可做入库或校验扩展）
    3. 支持原生 SDK 配置、版本检查、公告、防沉迷与 OSS 直传
    4. 支持 cdn_proxy 官方 CDN 穿透抓包与自动持久化落盘
    5. 完全脱离外部素材依赖，零参数一键启动
    """
    import uuid
    from flask import Flask, request, jsonify, Response, send_file, redirect

    app = Flask("v5_https")
    from admin_access import install_admin_guard
    install_admin_guard(app)
    idx = material.get("http_index") or {} if (material and isinstance(material, dict)) else {}
    lan_ip = host_ip or _HOST_IP[0] or get_host_ip()
    startup_app_versions = collections.OrderedDict()
    startup_app_lock = threading.Lock()

    def startup_peer():
        peer = request.remote_addr or ''
        local = peer in _LOOPBACK_PEERS
        if local:
            forwarded = request.headers.get('X-Real-IP')
            if forwarded or request.headers.get('X-Forwarded-For'):
                # Without the proxy's client address, don't share the local hint's cache key.
                return forwarded or '', False
        return peer, local

    def remember_startup_app(platform, peer, version):
        key = (platform, peer)
        with startup_app_lock:
            now = time.monotonic()
            conflict_until = 0
            previous = startup_app_versions.get(key)
            if previous:
                last_version, last_expiry, conflict_until = previous
                if last_version != version:
                    # Two devices can share one address. Keep the hint ambiguous while both reports are fresh.
                    conflict_until = max(conflict_until, last_expiry)
            startup_app_versions[key] = (version, now + 120, conflict_until)
            startup_app_versions.move_to_end(key)
            if len(startup_app_versions) > 1024:
                startup_app_versions.popitem(last=False)

    def startup_app_hint(platform, peer):
        with startup_app_lock:
            hint = startup_app_versions.get((platform, peer))
            now = time.monotonic()
            if hint and hint[1] > now:
                return (None, 'ambiguous') if hint[2] > now else (hint[0], 'gateway')
        return None, 'unavailable'

    # 注册 GM 控制台统一 API 蓝图
    try:
        from gm_api import gm_bp, init_gm_api
        init_gm_api(core=core, game_port=game_port, gw_port=gw_port, host_ip=lan_ip,
                    https_port=https_port, battle_port=battle_port, start_time=start_time)
        app.register_blueprint(gm_bp, url_prefix="/api/gm")
        # Existing launcher versions poll this legacy URL every 1.5 seconds.
        # Reuse the read-only GM endpoint instead of the noisy SDK catch-all.
        app.add_url_rule("/api/system/res_version", endpoint="shell_res_version",
                         view_func=app.view_functions["gm_api.get_res_version"], methods=["GET"])
        print("[V5] GM API 统一蓝图已成功挂载到 /api/gm", flush=True)
    except Exception as _e:
        print(f"[V5] 挂载 GM API 蓝图异常: {_e}", flush=True)

    # 注册真实 HTTP 流量统计中间件（智能排除面板高频只读监控轮询 /api/gm/overview/*）
    @app.before_request
    def _track_request_traffic():
        if not request.path.startswith("/api/gm/overview/"):
            try:
                cl = request.content_length
                if cl and cl > 0:
                    traffic_tracker.record_bytes(cl)
                elif request.data:
                    traffic_tracker.record_bytes(len(request.data))
            except Exception:
                pass

    @app.after_request
    def _track_response_traffic(response):
        if not request.path.startswith("/api/gm/overview/"):
            try:
                cl = response.content_length
                if cl and cl > 0:
                    traffic_tracker.record_bytes(cl)
                elif hasattr(response, "data") and response.data:
                    traffic_tracker.record_bytes(len(response.data))
            except Exception:
                pass
        return response

    # SDK 账户与 Token 处理钩子（留空方法口子，方便未来对接真实注册/入库）
    def _verify_and_create_user(username, password=None):
        """账密校验与用户 Token 生成口子。当前不做校验，始终返回有效用户与 Token。"""
        uid = _gen.DEFAULT_UID
        token = f"{uuid.uuid4().hex[:32]}.{uid}"
        return {
            "uid": uid,
            "username": username or "Admin",
            "token": token
        }

    def _verify_token(token_str):
        """Token 消费与校验口子。当前不做校验，始终返回有效用户与 Token。"""
        uid = _gen.DEFAULT_UID
        token = token_str or f"{uuid.uuid4().hex[:32]}.{uid}"
        return {
            "uid": uid,
            "username": "Admin",
            "token": token
        }

    # 加载公告与适龄提示独立配置文件
    def _load_notice_cfg():
        cfg_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "notice_cfg.json")
        if os.path.isfile(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {
            "age_tip": "【深空之眼 · 隐科组特别提示】\n1. 本节点为管理员专享高维模拟世界，已解除体力限制与算力封锁。\n2. 适度抽卡益脑，沉迷游戏伤身；请管理员合理安排战斗时间，与修正者们携手守护盖亚世界！",
            "login_notice": {
                "title": "隐科组最高指令：V5 自主节点已全面激活",
                "content": "亲爱的管理员，欢迎连接深空之眼本地自主节点！\n\n- 原生协议链路已全面自包含，零外部素材依赖；\n- 隐科组 GM 运维控制台已上线（点击右上角反馈即可随时呼出）；\n- 适龄提示与公告系统已由本地核心接管；\n- 祝您在盖亚世界的战斗与探索一切顺利！",
                "enable": True
            }
        }

    @app.route("/", defaults={"path": ""}, methods=["GET", "POST", "PUT", "DELETE", "HEAD", "OPTIONS"])
    @app.route("/<path:path>", methods=["GET", "POST", "PUT", "DELETE", "HEAD", "OPTIONS"])
    def _route(path):
        host = (request.headers.get("Host") or "").lower()
        qs = request.query_string.decode("utf-8", errors="replace")

        # 兼容处理 path
        if not path.startswith("/"):
            path = "/" + path

        raw_body = request.get_data()
        b_preview = raw_body[:300]
        b_str = f" body={b_preview.decode('utf-8', errors='ignore')}" if b_preview else ""
        client_ip = request.headers.get("X-Forwarded-For") or request.remote_addr or ""
        ua = request.headers.get("User-Agent", "")
        print(f"[HTTPS] [{request.method}] from={client_ip} host={host} path={path} qs={qs}{b_str}", flush=True)

        # 详细抓取客户端日志上报（崩溃、初始化异常、埋点）
        if "log" in path or "report" in path or "client" in path or "ta.ys4fun" in host:
            try:
                body_decoded = raw_body.decode("utf-8", errors="ignore")
                print(f"[CLIENT REPORT] path={path} host={host} UA={ua}\n  BODY={body_decoded}", flush=True)
            except Exception:
                pass

        # 1. 处理 OPTIONS 预检请求
        if request.method == "OPTIONS":
            resp = Response("", status=200)
            resp.headers["Access-Control-Allow-Origin"] = "*"
            resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS, HEAD"
            resp.headers["Access-Control-Allow-Headers"] = "*"
            return resp

        static_web_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static_web")

        # 2. 静态 Web 页面服务（/web/* 与 /static_web/*）
        if path in ("/", "/web", "/web/"):
            return redirect("/web/gm_console.html", code=302)
        if path in ("/gm_console.html", "/control-panel.html"):
            return redirect("/web/gm_console.html", code=302)
        if path == "/agreement.html":
            return redirect("/web/agreement.html", code=302)

        if path.startswith("/web/") or path.startswith("/static_web/"):
            w_file = _resolve_static_web_file(static_web_dir, path)
            if w_file:
                mime_type = mimetypes.guess_type(w_file)[0] or "application/octet-stream"
                resp = send_file(w_file, mimetype=mime_type, conditional=True, max_age=0)
                resp.headers["Access-Control-Allow-Origin"] = "*"
                return resp
            return Response(status=404)

        # 3. 官方客服/反馈/工单外部链接拦截（soboten.com / ticketclient / feedback） -> 导向一体化随身安全与客服中枢
        if "ticketclient" in path or "soboten" in host or "feedback" in path:
            target_host = host if (host and not host.startswith("127.") and not host.startswith("localhost")) else f"{lan_ip}"
            if "getVisitorAndHelpConfig" in path:
                return jsonify({
                    "code": "1000",
                    "data": {
                        "companyName": "隐科组总务部",
                        "robotName": "弥特尔",
                        "msg": "欢迎使用深空之眼随身安全与客服中枢",
                        "url": f"https://{target_host}/web/agreement.html?tab=support"
                    }
                })
            if ".action" in path:
                return jsonify({
                    "retCode": "000000",
                    "retMsg": "操作成功",
                    "items": [],
                    "data": {
                        "status": "1",
                        "appId": "c27c76bb5b6d4e2a8660b17e2d6cffa0",
                        "helpUrl": f"https://{target_host}/web/agreement.html?tab=support"
                    }
                })
            # 浏览器或客户端 Webview 直接访问，302 跳转到标准客服地址
            if request.method == "GET" and not path.endswith((".js", ".css", ".png", ".jpg", ".svg", ".json")):
                return redirect("/web/agreement.html?tab=support", code=302)
            w_file = os.path.join(static_web_dir, "agreement.html")
            if os.path.isfile(w_file):
                with open(w_file, "r", encoding="utf-8") as f:
                    resp = Response(f.read(), status=200, mimetype="text/html; charset=utf-8")
                    resp.headers["Access-Control-Allow-Origin"] = "*"
                    return resp

        # 4. 官方协议/隐私政策/条款拦截（ys4fun-prod-pub.ys4fun.com / terms / privacy） -> 导向管理员特权协议
        if "privacy" in path or "terms" in path or "agreement" in path:
            if not path.endswith("agreementupdate/getLatest"):
                sub_tab = "terms" if "terms" in path else ("privacy" if "privacy" in path else "permission")
                if request.method == "GET" and not path.endswith((".js", ".css", ".png", ".jpg", ".svg", ".json")):
                    return redirect(f"/web/agreement.html?tab={sub_tab}", code=302)
                w_file = os.path.join(static_web_dir, "agreement.html")
                if os.path.isfile(w_file):
                    with open(w_file, "r", encoding="utf-8") as f:
                        resp = Response(f.read(), status=200, mimetype="text/html; charset=utf-8")
                        resp.headers["Access-Control-Allow-Origin"] = "*"
                        return resp

        # Both aliases must use the GM blueprint's save binding and write backup.
        if path in ("/api/gm/mail/send", "/api/gm/send_mail"):
            return jsonify({"code": 1, "msg": "当前存档的邮件接口未就绪"}), 503

        # 6. GM 控制台后端 API：获取状态 (/api/gm/status) 与 切换抓包器 (/api/gm/toggle_capture)
        if path == "/api/gm/toggle_capture":
            data = request.get_json(silent=True) or {}
            if not isinstance(data, dict):
                return jsonify({"code": 1, "msg": "请求内容必须为对象"}), 400
            selected = request.args.get("mode")
            if selected is None:
                selected = data.get("mode")
            if selected is not None:
                try:
                    cdn_proxy.set_capture_mode(selected)
                except ValueError as error:
                    return jsonify({"code": 1, "msg": str(error)}), 400
            else:
                enabled = request.args.get("enabled")
                if enabled is None:
                    enabled = data.get("enabled")
                cdn_proxy.set_capture_enabled(str(enabled).lower() in ("1", "true", "yes", "on")
                                             if enabled is not None else not cdn_proxy.is_capture_enabled())
            return jsonify({"code": 0, "msg": "success", "capture_enabled": cdn_proxy.is_capture_enabled(),
                            "cdn_mode": cdn_proxy.get_capture_mode()})

        if path == "/api/gm/status":
            import res_version_manager
            return jsonify({
                "code": 0,
                "data": {
                    "game_port": game_port,
                    "gw_port": gw_port,
                    "host_ip": lan_ip,
                    "capture_enabled": cdn_proxy.is_capture_enabled(),
                    "cdn_mode": cdn_proxy.get_capture_mode(),
                    "default_uid": _gen.DEFAULT_UID,
                    "server_time": int(time.time()),
                    "res_version": res_version_manager.get_current_version(),
                    "client_detection": res_version_manager.get_detected_client_info(),
                    "res_version_config": res_version_manager.get_version_config()
                }
            })

        # 6.01 GM 控制台后端 API：开放 PAY 开关管理 (/api/gm/system/pay_switch 与 /api/gm/pay_switch)
        if path in ("/api/gm/system/pay_switch", "/api/gm/pay_switch"):
            import resource_distribution
            curr_ver = resource_distribution.get_platform_config('ios')['version']
            db = getattr(core, "db", None)
            if db is None:
                try:
                    from account_db import get_db
                    db = get_db()
                except Exception:
                    pass
            plat = 'ios'
            is_eligible = (curr_ver == "229" and plat == "ios")
            if request.method == "POST":
                data = request.get_json(silent=True) or {}
                enabled = bool(data.get("enabled", False))
                if db:
                    db.set_system_config("ios_pay_enabled", "1" if enabled else "0")
                is_enabled = enabled
                msg = f"已{'开启' if enabled else '关闭'} iOS 229 PAY 功能"
                return jsonify({
                    "code": 0,
                    "msg": msg,
                    "data": {
                        "ios_pay_enabled": is_enabled,
                        "res_version": curr_ver,
                        "client_platform": plat,
                        "is_eligible": is_eligible
                    }
                }), 200
            else:
                is_enabled = (db.get_system_config("ios_pay_enabled", "0") == "1") if db else False
                return jsonify({
                    "code": 0,
                    "msg": "success",
                    "data": {
                        "ios_pay_enabled": is_enabled,
                        "res_version": curr_ver,
                        "client_platform": plat,
                        "is_eligible": is_eligible
                    }
                }), 200

        # 6.0 GM 控制台后端 API：客户端资源版本管理与热切换 (/api/gm/system/res_version 与 /api/gm/res_version)
        if path in ("/api/gm/system/res_version", "/api/gm/res_version"):
            import res_version_manager
            if request.method == "POST":
                data = request.get_json(silent=True) or {}
                ver = data.get("version") or request.args.get("version")
                if not ver:
                    return jsonify({"code": 10001, "msg": "缺少 version 参数"}), 200
                ok, msg = res_version_manager.set_current_version(ver)
                if not ok:
                    return jsonify({"code": 10001, "msg": msg}), 200
                curr = res_version_manager.get_current_version()
                cfg = res_version_manager.get_version_config(curr)
                print(f"[GM] 动态切换客户端资源版本 -> {curr} ({cfg['display_name']})", flush=True)
                return jsonify({
                    "code": 0,
                    "msg": msg,
                    "data": {
                        "current_version": curr,
                        "version_name": cfg.get("version_name", ""),
                        "display_name": cfg.get("display_name", ""),
                        "asset_hash": cfg.get("assethash", {}).get("pc", ""),
                        "voice_list_file": cfg.get("voice_package_list", ""),
                        "client_detection": res_version_manager.get_detected_client_info(),
                        "version_config": cfg
                    }
                }), 200
            else:
                curr = res_version_manager.get_current_version()
                configs = res_version_manager.get_all_version_configs()
                curr_cfg = res_version_manager.get_version_config(curr)
                return jsonify({
                    "code": 0,
                    "msg": "success",
                    "data": {
                        "current_version": curr,
                        "version_name": curr_cfg.get("version_name", ""),
                        "display_name": curr_cfg.get("display_name", ""),
                        "asset_hash": curr_cfg.get("assethash", {}).get("pc", ""),
                        "voice_list_file": curr_cfg.get("voice_package_list", ""),
                        "supported_versions": list(res_version_manager.SUPPORTED_VERSIONS),
                        "client_detection": res_version_manager.get_detected_client_info(),
                        "version_details": configs
                    }
                }), 200

        # 6.1 GM 控制台后端 API：切换关卡进度预设 (/api/gm/stage_preset)
        if path == "/api/gm/stage_preset":
            from stage_service import StageService
            from account_db import get_db
            db = get_db()
            mode = request.args.get("mode")
            if not mode:
                data = request.get_json(silent=True) or {}
                mode = data.get("mode") or "all_clear"
            target_uid = request.args.get("uid") or _gen.DEFAULT_UID
            svc = StageService.get_instance(db=db)
            ok, msg = svc.apply_stage_preset(int(target_uid), mode=mode)
            print(f"[GM] 切换关卡进度预设 UID={target_uid} mode={mode} 结果={ok} ({msg})", flush=True)
            return jsonify({"code": 0 if ok else 1, "msg": msg, "mode": mode, "uid": target_uid})

        # 6.2 GM 控制台后端 API：卡池管理与预设切换 (/api/gm/draw/*)
        if path.startswith("/api/gm/draw/"):
            from draw_service import DrawService, POOL_PRESETS
            from account_db import get_db
            db = get_db()
            svc = DrawService.get_instance(db=db)
            sub = path[len("/api/gm/draw/"):]

            if sub == "pools":
                # 获取全量/在架卡池列表与安全评级
                data = svc.list_all_pools()
                return jsonify({"code": 0, "msg": "success", "total": len(data), "data": data})

            if sub == "catalog":
                # 获取全量扩充/自选/限定卡池目录元数据
                cat_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "expansion_pools_catalog.json")
                active_set = set(svc.get_active_pools())
                catalog = []
                if os.path.isfile(cat_path):
                    with open(cat_path, "r", encoding="utf-8") as f:
                        raw_cat = json.load(f)
                        for item in raw_cat:
                            d = dict(item)
                            d["is_active"] = item["pool_id"] in active_set
                            d["is_selectable"] = svc.is_selectable_pool(item["pool_id"])
                            catalog.append(d)
                return jsonify({"code": 0, "msg": "success", "total": len(catalog), "data": catalog})

            if sub == "active":
                # 获取当前活跃在架卡池及其详情
                active_ids = svc.get_active_pools()
                cat_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "expansion_pools_catalog.json")
                catalog_map = {}
                if os.path.isfile(cat_path):
                    try:
                        with open(cat_path, "r", encoding="utf-8") as f:
                            for it in json.load(f):
                                catalog_map[it["pool_id"]] = it
                    except Exception:
                        pass
                active_details = []
                for pid in active_ids:
                    if pid in catalog_map:
                        it = dict(catalog_map[pid])
                        it["is_active"] = True
                        active_details.append(it)
                    else:
                        active_details.append({"pool_id": pid, "is_active": True, "pool_name": f"卡池 {pid}"})
                return jsonify({
                    "code": 0,
                    "msg": "success",
                    "total": len(active_ids),
                    "active_pools": active_ids,
                    "pools": active_details
                })

            if sub == "presets":
                # 获取可用卡池预设
                return jsonify({"code": 0, "msg": "success", "data": POOL_PRESETS})

            if sub == "set_active":
                # 动态设置当前在架卡池列表: POST/GET json or param
                body = request.get_json(silent=True) or {}
                pool_ids = body.get("pool_ids") or request.args.get("pool_ids")
                if isinstance(pool_ids, str):
                    pool_ids = [int(x.strip()) for x in pool_ids.split(",") if x.strip().isdigit()]
                if not pool_ids:
                    return jsonify({"code": 1, "msg": "pool_ids 不能为空"})
                ok, msg = svc.set_active_pools(pool_ids)
                print(f"[GM] 设置在架卡池 pool_ids={pool_ids} 结果={ok} ({msg})", flush=True)
                return jsonify({"code": 0 if ok else 1, "msg": msg, "active_pools": svc.get_active_pools()})

            if sub in ("switch_preset", "apply_preset"):
                # 一键切换预设模板: POST/GET preset=xxx
                body = request.get_json(silent=True) or {}
                preset_key = body.get("preset_key") or body.get("preset") or request.args.get("preset") or "classic_safe"
                ok, msg = svc.apply_preset(preset_key)
                print(f"[GM] 切换卡池预设 preset={preset_key} 结果={ok} ({msg})", flush=True)
                return jsonify({"code": 0 if ok else 1, "msg": msg, "preset": preset_key, "active_pools": svc.get_active_pools()})

            if sub == "set_pity":
                # 设置玩家抽卡保底: uid, pool_group, since_ssr, is_up_guaranteed
                body = request.get_json(silent=True) or {}
                target_uid = int(body.get("uid") or request.args.get("uid") or _gen.DEFAULT_UID)
                pool_group = body.get("pool_group") or request.args.get("pool_group") or "hero_precision_70"
                since_ssr = int(body.get("since_ssr") or request.args.get("since_ssr") or 0)
                is_up_guaranteed = body.get("is_up_guaranteed")
                if is_up_guaranteed is not None:
                    is_up_guaranteed = int(is_up_guaranteed)
                ok, msg = svc.set_pity(target_uid, pool_group, since_ssr, is_up_guaranteed)
                print(f"[GM] 调控保底 UID={target_uid} 系列={pool_group} since={since_ssr} 必UP={is_up_guaranteed} 结果={ok}", flush=True)
                return jsonify({"code": 0 if ok else 1, "msg": msg, "uid": target_uid, "state": svc.get_draw_state(target_uid, pool_group)})

            return jsonify({"code": 1, "msg": f"未知的抽卡 GM 接口: {path}"})

        # 6.3 GM 控制台后端 API：誓约系统管理与调试 (/api/gm/oath/*)
        if path.startswith("/api/gm/oath/"):
            from oath_service import OathService
            from account_db import get_db
            db = get_db()
            svc = OathService.get_instance()
            sub = path[len("/api/gm/oath/"):]
            body = request.get_json(silent=True) or {}
            target_uid = int(body.get("uid") or request.args.get("uid") or _gen.DEFAULT_UID)

            if sub == "status":
                data = svc.gm_get_status(db, target_uid)
                return jsonify({"code": 0, "msg": "success", "uid": target_uid, "data": data})

            if sub == "ready":
                hid = int(body.get("hero_id") or request.args.get("hero_id") or 0)
                ok, msg = svc.gm_ready_oath(db, target_uid, hid)
                print(f"[GM] 誓约就绪 UID={target_uid} hero={hid} 结果={ok} ({msg})", flush=True)
                return jsonify({"code": 0 if ok else 1, "msg": msg, "uid": target_uid, "hero_id": hid})

            if sub == "unlock":
                hid = int(body.get("hero_id") or request.args.get("hero_id") or 0)
                ok, msg = svc.gm_unlock_oath(db, target_uid, hid)
                print(f"[GM] 誓约解锁 UID={target_uid} hero={hid} 结果={ok} ({msg})", flush=True)
                return jsonify({"code": 0 if ok else 1, "msg": msg, "uid": target_uid, "hero_id": hid})

            if sub == "set_level":
                hid = int(body.get("hero_id") or request.args.get("hero_id") or 0)
                level = int(body.get("level") or request.args.get("level") or 1)
                ok, msg = svc.gm_set_oath_level(db, target_uid, hid, level)
                print(f"[GM] 誓约调级 UID={target_uid} hero={hid} level={level} 结果={ok} ({msg})", flush=True)
                return jsonify({"code": 0 if ok else 1, "msg": msg, "uid": target_uid, "hero_id": hid, "level": level})

            if sub == "reset":
                hid = int(body.get("hero_id") or request.args.get("hero_id") or 0)
                ok, msg = svc.gm_reset_oath(db, target_uid, hid)
                print(f"[GM] 誓约重置 UID={target_uid} hero={hid} 结果={ok} ({msg})", flush=True)
                return jsonify({"code": 0 if ok else 1, "msg": msg, "uid": target_uid, "hero_id": hid})

            if sub == "reset_tasks":
                hid = int(body.get("hero_id") or request.args.get("hero_id") or 0)
                ok, msg = svc.gm_reset_tasks(db, target_uid, hid)
                print(f"[GM] 誓约任务重置 UID={target_uid} hero={hid} 结果={ok} ({msg})", flush=True)
                return jsonify({"code": 0 if ok else 1, "msg": msg, "uid": target_uid, "hero_id": hid})

            if sub == "give_rings":
                cnt = int(body.get("count") or request.args.get("count") or 10)
                ok, msg = svc.gm_give_rings(db, target_uid, count=cnt)
                print(f"[GM] 补发戒指 UID={target_uid} count={cnt} 结果={ok} ({msg})", flush=True)
                return jsonify({"code": 0 if ok else 1, "msg": msg, "uid": target_uid, "count": cnt})

            return jsonify({"code": 1, "msg": f"未知的誓约 GM 接口: {path}"})

        # 6.4 其余未被蓝图或历史逻辑捕获的 /api/gm/* 统一返回规范 JSON 404
        if path.startswith("/api/gm/"):
            return jsonify({"code": 404, "msg": f"未知的 GM 接口: {path}"}), 404

        # 7. 静态资源与语音包（高性能流式双向转发 + D:\iOS_DATA 落盘存储）
        static_res_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static_resources")
        is_cdn_res = ("resources/" in path or "download" in host
                      or path.endswith((".bytes", ".ab", ".bundle", ".ys", ".patch"))
                      or (path.endswith(".json") and ("resources" in path or "hash" in path or "manifest" in path)))
        if is_cdn_res:
            fn = os.path.basename(path.split("?")[0])
            if fn and fn not in ("geetest.html", "notice_cfg.json", "sdk_config.json", "sdk_agreement.json"):
                upstream_host = host if ("download" in host) else "download-eo.ys4fun.com"
                return cdn_proxy.handle_resource_request(
                    path=path, host=upstream_host, query=qs, headers=dict(request.headers),
                    local_pc=startup_peer()[1],
                )

        # 8. Geetest HTML 页面 (webstatic.ys4fun.com)
        if "geetest.html" in path:
            gt_file = os.path.join(static_res_dir, "geetest.html")
            if os.path.isfile(gt_file):
                with open(gt_file, "rb") as f:
                    data = f.read()
                resp = Response(data, status=200, mimetype="text/html; charset=utf-8")
                resp.headers["Access-Control-Allow-Origin"] = "*"
                return resp

        # 9. ThinkingAnalytics 埋点拦截 (ta.ys4fun.com)
        if "ta.ys4fun" in host or "sync_json" in path or "sync_data" in path:
            return jsonify({"code": 0, "msg": "success"})

        # 10. Packaging 安装包拦截 (packaging.ys4fun.com)
        if "packaging" in host:
            return jsonify({"errorCode": "0", "data": {}})

        # 11. OSS 上传拦截（PUT / dorm_cover / mock_oss / skzy-dorm）
        if request.method == "PUT" or "dorm_cover" in path or "mock_oss" in path or "skzy-dorm" in path:
            target_host = host if host else f"{lan_ip}:443"
            resp = Response(f'{{"code":1,"uploadUrl":"https://{target_host}/dorm_cover/snap.png","url":"https://{target_host}/dorm_cover/snap.png"}}', status=200, mimetype="application/json")
            resp.headers["ETag"] = '"d41d8cd98f00b204e9800998ecf8427e"'
            resp.headers["x-oss-request-id"] = "60B9E2B20000000000000001"
            resp.headers["Access-Control-Allow-Origin"] = "*"
            return resp

        # 12. OSS STS Token & AppUploadCfg（宿舍拍照/生成封面/分享图片上传）
        if "getAppUploadCfg" in path:
            return jsonify({
                "errorCode": "0",
                "data": {
                    "bucket": "skzy", "bucketName": "skzy",
                    "endpoint": "ys4fun.com", "domain": "https://skzy.ys4fun.com",
                    "path": "dorm_cover/", "prefix": "dorm_cover/",
                    "isCname": False, "cname": False
                }
            })

        if "getStsUploadToken" in path:
            return jsonify({
                "errorCode": "0",
                "data": {
                    "accessKeyId": "STS.mock_key_id", "accessKeySecret": "mock_secret",
                    "securityToken": "mock_token", "expiration": "2036-01-01T00:00:00Z",
                    "bucket": "skzy", "bucketName": "skzy",
                    "endpoint": "ys4fun.com", "domain": "https://skzy.ys4fun.com",
                    "path": "dorm_cover/", "prefix": "dorm_cover/",
                    "isCname": False, "cname": False
                }
            })

        # 13. 区服与客户端基础配置接口：gateway/get (action=base 或 action=server)
        if "gateway/get" in path or path.endswith("/gateway/get") or path.endswith("/gateway/get/"):
            action = request.args.get("action", "")
            if action == "base" or "action=base" in qs:
                from client_version import http_platform, parse_app_version
                version = parse_app_version(request.args.get('version'))
                peer, direct_local = startup_peer()
                default_platform = 'pc' if direct_local and not request.args.get('platformType') else None
                platform = http_platform(request, default=default_platform)
                if peer and platform and version:
                    remember_startup_app(platform, peer, version)
                return jsonify({
                    "errorCode": "0",
                    "data": {
                        "env": "prod",
                        "config": [
                            {"key": "FORUM_URL_HOME", "value": "https://m.bbs.ys4fun.com/"},
                            {"key": "USE_SDK_HOT_FIX", "value": "true"},
                            {"key": "PC_FEEDBACK", "value": "https://open.ys4fun.com/web/agreement.html?tab=support"},
                            {"key": "PC_SHOP", "value": "https://skzy.ys4fun.com/main/ipay/?uidByGame=%s_%s&gameAppId=%s&gameToken=%s"},
                            {"key": "FORUM_URL", "value": "https://m.bbs.ys4fun.com/gameLogin/?uidByGame=%s_%s&gameAppId=%s&gameToken=%s"},
                            {"key": "OFFICIAL_URL", "value": "https://skzy.ys4fun.com/m/"},
                            {"key": "REST_URL", "value": "https://prod-api-activity.ys4fun.com/skzy-activity"}
                        ]
                    }
                })

            # 默认返回区服列表 (action=server)
            mix_id = request.args.get("mixId", str(_gen.DEFAULT_UID))
            client_ip = (request.headers.get("X-Real-IP") or
                         request.headers.get("X-Forwarded-For", "").split(",")[0].strip() or
                         request.remote_addr or "")
            if lan_ip and lan_ip not in ("127.0.0.1", "::1", "localhost"):
                gw_ip = lan_ip
            else:
                gw_ip = "127.0.0.1" if client_ip in ("127.0.0.1", "::1") else lan_ip

            # 动态生成多存档自适应区服列表 (Slot 1..32)
            from save_slot_manager import get_slot_manager
            slot_mgr = get_slot_manager()
            slot_mgr.base_port = gw_port
            slot_mgr.game_port = game_port
            slot_mgr.configure_host(gw_ip)
            refresh_started = time.monotonic()
            refresh_result = slot_mgr.wait_for_gateway_refresh(client_ip)
            core.log(f"[SDK] 区服刷新 {refresh_result}, "
                     f"等待 {(time.monotonic() - refresh_started) * 1000:.1f}ms", "INFO")
            if refresh_result == 'timeout':
                # Do not return a stale successful list for a stuck action.
                # Do not take the registry lock again after this deadline.
                return Response("Save operation in progress; retry later", status=503,
                                mimetype="text/plain", headers={"Retry-After": "1"})

            server_data = slot_mgr.build_zones_response(
                client_ip=client_ip, host_ip=gw_ip, game_port=game_port
            )
            core.log(f"[SDK] 区服列表 client={client_ip} "
                     f"state={slot_mgr.get_session_state(client_ip)} "
                     f"slots={[row['serverId'] for row in server_data]}", "INFO")
            response = jsonify({
                "errorCode": "0",
                "data": server_data
            })
            response.headers['Cache-Control'] = 'no-store'
            return response


        # 4.1 证书一键下载（供 iOS / Android 设备 Safari 访问 http://<HOST_IP>/cert 一键安装根证书）
        if path in ("/cert", "/ca.crt", "/sdk_ca.crt", "/sdk_cert.pem", "/cert.crt"):
            ca_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdk_ca.crt")
            if not os.path.isfile(ca_p):
                ca_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdk_cert.pem")
            if os.path.isfile(ca_p):
                with open(ca_p, "rb") as f:
                    cdata = f.read()
                resp = Response(cdata, status=200, mimetype="application/x-x509-ca-cert")
                resp.headers["Content-Disposition"] = "attachment; filename=AetherGazer_CA.crt"
                resp.headers["Access-Control-Allow-Origin"] = "*"
                return resp

        # 4.2 iPhone 描述文件一键下载（供 iOS 设备 Safari 访问 http://<HOST_IP>/mobileconfig 直接安装配置描述文件）
        if path in ("/mobileconfig", "/cert/mobileconfig", "/ca.mobileconfig", "/AetherGazer.mobileconfig", "/sdk_ca.mobileconfig"):
            mc_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "AetherGazer.mobileconfig")
            if not os.path.isfile(mc_p):
                mc_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdk_ca.mobileconfig")
            if os.path.isfile(mc_p):
                with open(mc_p, "rb") as f:
                    mdata = f.read()
                resp = Response(mdata, status=200, mimetype="application/x-apple-aspen-config")
                resp.headers["Content-Disposition"] = "attachment; filename=AetherGazer.mobileconfig"
                resp.headers["Access-Control-Allow-Origin"] = "*"
                return resp

        # 5. Token 快速登录（客户端携带本地缓存 Token，秒进游戏无等待）
        if path.endswith("/pass/user/loginByToken"):
            req_token = request.form.get("token") or request.args.get("token") or ""
            uinfo = _verify_token(req_token)
            return jsonify({
                "errorCode": "0",
                "data": {
                    "userId": 1012030496969579190,
                    "regionNo": "1",
                    "phone": "13800000000",
                    "nickName": uinfo["username"],
                    "birth": -225014400000,
                    "gender": "male",
                    "token": uinfo["token"],
                    "valid": False,
                    "locked": False,
                    "newMsgCount": 0,
                    "totalRecharge": 0,
                    "totalRechargeDis": "0.00",
                    "realNameValid": True,
                    "realNameValidResult": "succ",
                    "adult": True,
                    "realNameUpdateLimit": 0,
                    "guest": False,
                    "privList": [],
                    "privPermList": [],
                    "inviteLimit": False,
                    "age": 25,
                    "registerFlag": False,
                    "birthday": "19990101",
                    "securityValid": False,
                    "loginType": "token"
                }
            })

        # 6. 账密登录（/sdk-api/pass/user/login 接受任意账密直接通过）
        if path.endswith("/sdk-api/pass/user/login") or (path.endswith("/pass/user/login") and "mix-sdk-api" not in path):
            username = request.form.get("username") or request.args.get("username") or "Admin"
            password = request.form.get("password") or request.args.get("password") or ""
            uinfo = _verify_and_create_user(username, password)
            return jsonify({
                "errorCode": "0",
                "data": {
                    "userId": 1012030496969579190,
                    "regionNo": "1",
                    "phone": str(username),
                    "nickName": str(username),
                    "birth": -225014400000,
                    "gender": "male",
                    "token": uinfo["token"],
                    "valid": False,
                    "locked": False,
                    "newMsgCount": 0,
                    "totalRecharge": 0,
                    "totalRechargeDis": "0.00",
                    "realNameValid": True,
                    "realNameValidResult": "succ",
                    "adult": True,
                    "realNameUpdateLimit": 0,
                    "guest": False,
                    "privList": [],
                    "privPermList": [],
                    "inviteLimit": False,
                    "age": 25,
                    "registerFlag": False,
                    "birthday": "19990101",
                    "securityValid": False,
                    "loginType": "username"
                }
            })

        # 7. 发送短信验证码（/sdk-api/pass/sms/send 直接返回成功放行倒计时）
        if path.endswith("/pass/sms/send"):
            phone = request.form.get("phone") or request.args.get("phone") or ""
            print(f"[SMS] 发送验证码到手机: {phone} (免验放行)", flush=True)
            return jsonify({"errorCode": "0", "data": {}})

        # 8. 短信验证码登录（/sdk-api/pass/user/loginBySms 接受任意手机号与验证码直接通过）
        if path.endswith("/pass/user/loginBySms") or path.endswith("/pass/user/registerBySms"):
            phone = request.form.get("phone") or request.args.get("phone") or "13800000000"
            auth_code = request.form.get("authCode") or request.args.get("authCode") or ""
            nick = phone
            if len(phone) >= 7:
                nick = phone[:3] + "****" + phone[-4:]
            uinfo = _verify_and_create_user(nick)
            print(f"[SMS] 手机短信登录: phone={phone}, code={auth_code} -> 登录成功", flush=True)
            return jsonify({
                "errorCode": "0",
                "data": {
                    "userId": 1012030496969579190,
                    "regionNo": "86",
                    "phone": str(phone),
                    "nickName": nick,
                    "birth": -225014400000,
                    "gender": "male",
                    "token": uinfo["token"],
                    "valid": False,
                    "locked": False,
                    "newMsgCount": 0,
                    "totalRecharge": 0,
                    "totalRechargeDis": "0.00",
                    "realNameValid": True,
                    "realNameValidResult": "succ",
                    "adult": True,
                    "realNameUpdateLimit": 0,
                    "guest": False,
                    "privList": [],
                    "privPermList": [],
                    "inviteLimit": False,
                    "age": 25,
                    "registerFlag": False,
                    "birthday": "19990101",
                    "securityValid": False,
                    "loginType": "phone"
                }
            })

        # 9. 手机号存在性检查与密码重置
        if path.endswith("/pass/user/isPhoneExist"):
            return jsonify({"errorCode": "0", "data": {"exist": True}})

        if path.endswith("/pass/user/resetPassword"):
            return jsonify({"errorCode": "0", "data": {}})

        def _check_is_pay_allowed():
            from client_version import http_platform
            import resource_distribution
            plat = http_platform(request)
            record_client_platform(plat)
            curr_ver = resource_distribution.get_platform_config(plat)['version']
            db = getattr(core, "db", None)
            if db is None:
                try:
                    from account_db import get_db
                    db = get_db()
                except Exception:
                    pass
            pay_on = (db.get_system_config("ios_pay_enabled", "0") == "1") if db else False
            return bool(curr_ver == "229" and plat == "ios" and pay_on)

        # 7. Mix SDK 登录（/mix-sdk-api/pass/user/login）
        if "mix-sdk-api" in path and path.endswith("/pass/user/login"):
            from client_version import http_platform
            platform = http_platform(request)
            record_client_platform(platform)
            from res_version_manager import PLATFORM_CHANNEL_IDS
            channel_id = int(PLATFORM_CHANNEL_IDS[platform])
            channel_user_id = "1012030496969579190"
            # The PC SDK expects a long JSON id. Keep the SDK account stable
            # across save switches, including saves with small role UIDs.
            mix_uid = _gen.LEGACY_UID
            token = f"{uuid.uuid4().hex[:32]}.{mix_uid}"
            is_pay_allowed = _check_is_pay_allowed()
            return jsonify({
                "errorCode": "0",
                "data": {
                    "id": mix_uid,
                    "createDate": 1760276673000,
                    "modifyDate": int(time.time() * 1000),
                    "gameId": 3,
                    "channelId": channel_id,
                    "channelUserId": channel_user_id,
                    "token": token,
                    "expireDate": int((time.time() + 86400 * 365) * 1000),
                    "enableLogin": True,
                    "enablePay": is_pay_allowed,
                    "enableNewRole": False,
                    "totalRecharge": 0,
                    "registerFlag": False,
                    "inviteLimit": False,
                    "targetChannelId": 7
                }
            })

        # 8. captcha 极验离线降级
        if path.endswith("/pass/captcha/init"):
            return jsonify({
                "errorCode": "0",
                "data": {
                    "providerType": "geetest_v3", "success": True,
                    "clientInitParam": {
                        "success": False, "captchaId": "e2ad319e27f7359a23322515c536e643",
                        "challenge": "", "newFailback": True,
                        "geetestUserId": "6b262a7fbdbee8b3134a1355d52c864e", "offline": True
                    }
                }
            })

        # 9. SDK 配置（客户端初始化必需）
        if path == "/config" or path.startswith("/config?"):
            from client_version import http_platform
            from res_version_manager import PLATFORM_CHANNEL_IDS
            plat_type = http_platform(request)
            record_client_platform(plat_type)
            channel_id = int(PLATFORM_CHANNEL_IDS[plat_type])
            return jsonify({
                "errorCode": "0",
                "data": {
                    "platformType": plat_type, "gameId": 3, "channelId": channel_id,
                    "appId": "bd2fc85f8ecd35fd13deec46560bb36a",
                    "appSecret": "6b262a7fbdbee8b3134a1355d52c864e",
                    "env": "prod", "logLevel": 3, "debug": False
                }
            })

        # 10. SDK 游戏协议与隐私链接（导向一体化随身安全与客服中枢）
        if path.endswith("/pass/gamecfg/getInfo"):
            target_host = host if (host and not host.startswith("127.") and not host.startswith("localhost")) else f"{lan_ip}"
            return jsonify({
                "errorCode": "0",
                "data": {
                    "privacyUrl": f"https://{target_host}/web/agreement.html?tab=privacy",
                    "infoCollectionListUrl": f"https://{target_host}/web/agreement.html?tab=permission",
                    "thirdSdkPrivacyUrl": f"https://{target_host}/web/agreement.html?tab=permission",
                    "userAgreementUrl": f"https://{target_host}/web/agreement.html?tab=terms",
                    "childrenPrivacyUrl": f"https://{target_host}/web/agreement.html?tab=privacy",
                    "helpUrl": f"https://{target_host}/web/agreement.html?tab=support",
                    "regist": {"pc": False}
                }
            })

        # 11. 协议更新与公告（优先读取官方完整结构，杜绝字段不匹配）
        if path.endswith("/pass/game/agreementupdate/getLatest"):
            agr_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdk_agreement.json")
            if os.path.isfile(agr_p):
                try:
                    with open(agr_p, "r", encoding="utf-8") as f:
                        return Response(f.read(), status=200, mimetype="application/json")
                except Exception:
                    pass
            return jsonify({
                "errorCode": "0",
                "data": {
                    "id": 3, "createDate": 1712783341000, "modifyDate": int(time.time() * 1000),
                    "gameId": 3, "title": "更新公告",
                    "content": "欢迎来到深空之眼自主节点！",
                    "startDate": 1712786400000, "status": "on", "sortWeight": 0
                }
            })

        # 12. 年龄提示（动态读取 notice_cfg.json）
        if path.endswith("/pass/game/channelext/getAgeTip"):
            ncfg = _load_notice_cfg()
            tip_text = ncfg.get("age_tip", "【深空之眼 · 隐科组特别提示】\n1. 本节点为管理员专享高维模拟世界，已解除体力限制与算力封锁。\n2. 适度抽卡益脑，沉迷游戏伤身；请管理员合理安排战斗时间，与修正者们携手守护盖亚世界！\n3. 祝管理员在此次同调观测中取得辉煌战果！")
            _logger_log("资产 [notice_cfg.json] 传递完毕 (200 OK)", "INFO", module="CDN")
            return jsonify({"errorCode": "0", "data": tip_text})

        # 12.1 登录公告（保持官方静默，杜绝 iOS 原生 WKWebView 空指针崩溃）
        if path.endswith("/pass/game/notice/getCurrent"):
            return jsonify({"errorCode": "0"})

        # 12.0 SDK 机型与上报配置（必须返回完整的 iOS 机型映射字典和布尔值，杜绝 Objective-C 解析崩溃）
        if path.endswith("/pass/game/sdkConfig"):
            cfg_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdk_config.json")
            if os.path.isfile(cfg_p):
                try:
                    with open(cfg_p, "r", encoding="utf-8") as f:
                        data_content = f.read()
                        _logger_log(f"资产 [sdk_config.json] 传递完毕 (200 OK, {len(data_content)}B)", "INFO", module="CDN")
                        return Response(data_content, status=200, mimetype="application/json")
                except Exception:
                    pass
            _logger_log("资产 [sdk_config.json] 动态配置传递完毕 (200 OK)", "INFO", module="CDN")
            return jsonify({
                "errorCode": "0",
                "data": {
                    "adCodeReportEnable": False,
                    "iosModelMap": {}
                }
            })

        # 12.1 移动端区号与地区列表
        if path.endswith("/pass/region/list"):
            return jsonify({
                "errorCode": "0",
                "data": [
                    {"id": 1, "regionNo": "86", "nameZhCn": "中国大陆", "sortWeight": 100},
                    {"id": 2, "regionNo": "852", "nameZhCn": "中国香港", "sortWeight": 90},
                    {"id": 3, "regionNo": "853", "nameZhCn": "中国澳门", "sortWeight": 80},
                    {"id": 4, "regionNo": "886", "nameZhCn": "中国台湾", "sortWeight": 70}
                ]
            })

        # 12.2 移动端全局系统配置
        if path.endswith("/pass/syscfg/getGlobalCfgInfo"):
            is_pay_allowed = _check_is_pay_allowed()
            return jsonify({
                "errorCode": "0",
                "data": {
                    "openRegister": True,
                    "openLogin": True,
                    "openPay": is_pay_allowed,
                    "guestLogin": False,
                    "phoneLogin": True,
                    "quickLogin": True
                }
            })

        # 13. 防沉迷配置（成年人无限制）
        if path.endswith("/pass/syscfg/getIndulgeLimitCfgInfo"):
            return jsonify({
                "errorCode": "0",
                "data": {
                    "realNameStatus": "on", "realNameDefResult": "succ",
                    "realNameTip": "已完成实名认证",
                    "indulgeTimeStatus": "off", "indulgeRechargeStatus": "off",
                    "enableGameEvent": True
                }
            })

        # 14. 资源版本更新检查（根据客户端平台定向分发：PC / iOS / Android）
        if path.endswith("/pass/game/updateversion/getLatest"):
            req_json = request.get_json(silent=True) or {}
            req_json = req_json if isinstance(req_json, dict) else {}
            plat = str(
                request.args.get("platformType")
                or request.form.get("platformType")
                or req_json.get("platformType")
                or ""
            ).lower()
            chid = str(request.args.get("channelId") or request.form.get("channelId") or req_json.get("channelId") or "")
            # Official Mix SDK request channels, distinct from Manifest plugin IDs.
            # Android official and iOS both use 7; PC official uses 9.
            known_channels = {'9': ('pc',), '7': ('ios', 'android')}
            if plat in ('pc', 'android', 'ios') and chid in known_channels and plat not in known_channels[chid]:
                return jsonify({'errorCode': '1', 'errorMsg': '平台与渠道不匹配', 'data': []})
            from client_version import http_platform, parse_app_version
            cur_plat = http_platform(request)
            is_ios, is_android = cur_plat == 'ios', cur_plat == 'android'

            record_client_platform(cur_plat)

            import resource_distribution
            explicit_app = (parse_app_version(request.args.get('appVersion'))
                            or parse_app_version(request.form.get('appVersion'))
                            or parse_app_version(req_json.get('appVersion')))
            peer, direct_local = startup_peer()
            app_hint_source = 'sdk'
            if explicit_app is None:
                explicit_app, app_hint_source = startup_app_hint(cur_plat, peer)
            try:
                manifests = resource_distribution.distribution_entries(cur_plat, explicit_app,
                                                                       local_pc=cur_plat == 'pc' and direct_local)
                target_install_version = (manifests[0]['install_version'] if manifests else
                                          resource_distribution.get_effective_app_version(cur_plat, explicit_app))
            except (ValueError, OSError) as error:
                return jsonify({'errorCode': '1', 'errorMsg': str(error), 'data': []})
            now_ms = int(time.time() * 1000)
            entries = []
            for manifest in manifests:
                prefix = manifest['download_path']
                entries.append(dict(createDate=now_ms, modifyDate=now_ms, sortWeight=0,
                    type='noInstall', version=manifest['resource_version'], versionName=manifest['version_name'],
                    matchedAppVersion=manifest['app_version'], forceUpdate=False, fileSize=0,
                    disDate=now_ms, downloadUrl=f'https://download-eo.ys4fun.com{prefix};https://download.ys4fun.com{prefix}',
                    extraData=json.dumps({'assethash': manifest['assethash']}), platformType=cur_plat,
                    enableWhiteList=False, enableFullPub=True, enableGrayPub=True,
                    assethash=manifest['assethash'], batchId=0))
            print(f'[SDK] {cur_plat} 渠道{chid or resource_distribution.CHANNELS[cur_plat]} '
                  f'资源方案: {[m["profile_id"] for m in manifests]} '
                  f'选择来源: {[m["selection_source"] for m in manifests]} '
                  f'匹配底包: {[m["app_version"] for m in manifests]} 安装包: {target_install_version or "无"} '
                  f'底包提示来源: {app_hint_source}', flush=True)
            # An auto request without an installed build cannot be offered an update.
            if target_install_version is None:
                return jsonify({'errorCode': '0', 'data': entries})
            if is_ios:
                install_url = 'https://apps.apple.com/cn/app/id1507863649'
            elif is_android:
                install_url = 'https://download-eo.ys4fun.com/android/resources/'
            else:
                install_url = _PC_INSTALL_URLS.get(target_install_version)
                if not install_url:
                    return jsonify({'errorCode': '0', 'data': entries})
            entries.append(dict(createDate=now_ms, modifyDate=now_ms, sortWeight=0, type='install',
                version=target_install_version, versionName=target_install_version, forceUpdate=False, fileSize=0,
                disDate=now_ms, downloadUrl=install_url, platformType=cur_plat,
                enableWhiteList=False, enableFullPub=True, enableGrayPub=False, batchId=0))
            return jsonify({'errorCode': '0', 'data': entries})

        # 15. SDK 服务器时间
        if path.endswith("/pass/sys/time"):
            return jsonify({"errorCode": "0", "data": int(time.time() * 1000)})

        # 16. 可选素材回放匹配（若传入 material 且有命中，保留作为备用）
        if idx:
            cands = idx.get((host, path)) or idx.get(("*", path)) or []
            if cands:
                ent = None
                for e in cands:
                    if e.get("query") == qs:
                        ent = e
                        break
                if ent is None:
                    for e in cands:
                        if e.get("query", "").split("&")[0] == qs.split("&")[0]:
                            ent = e
                            break
                if ent is None:
                    ent = cands[0]
                resp = ent.get("response") or ""
                ctype = ent.get("ctype") or "application/json"
                return Response(resp, status=ent.get("status", 200), mimetype=ctype)

        # 17. 其余未匹配（上报/日志/埋点等）→ 统一返回成功
        return jsonify({"errorCode": "0", "data": {}})

    @app.errorhandler(Exception)
    def _handle_exception(e):
        import traceback
        tb = traceback.format_exc()
        print(f"[HTTPS EXCEPTION] path={request.path} host={request.host} err={e}\n{tb}", flush=True)
        if request.path.startswith("/api/gm/"):
            return jsonify({"code": 50000, "msg": f"服务器内部异常: {e}", "data": None}), 200
        return jsonify({"errorCode": "0", "data": {}, "errorMsg": str(e)}), 200

    return app


HTTPS_STATE_KEY = 'V5_HTTPS_STATE'


def start_https(app, port, cert_file=None, key_file=None, *, http_port=80, bind_ip="0.0.0.0"):
    """启动 Flask HTTPS（SDK 层）。端口 443 需管理员。
    证书：默认用 v5 目录的 sdk_cert.pem/sdk_key.pem（客户端需信任该证书）。"""
    status = getattr(app, 'config', {})
    status[HTTPS_STATE_KEY] = 'unknown'
    cert_file = cert_file or os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdk_cert.pem")
    key_file = key_file or os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdk_key.pem")
    if not (os.path.exists(cert_file) and os.path.exists(key_file)):
        status[HTTPS_STATE_KEY] = 'error'
        raise FileNotFoundError(f"证书缺失: {cert_file} / {key_file}")
    ssl_ctx = (cert_file, key_file)

    from werkzeug.serving import make_server, WSGIRequestHandler
    from http_streaming import DisconnectAwareHandlerMixin, ensure_response_closed
    import threading

    app = ensure_response_closed(app)

    class _FilteredWSGIRequestHandler(DisconnectAwareHandlerMixin, WSGIRequestHandler):
        def setup(self):
            super().setup()
            try:
                # 开启 TCP_NODELAY，禁用 Nagle 算法，消除对 iOS 客户端 40ms 延迟确认死锁
                self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                # 扩充发送缓冲区至 2MB，满足局域网 Wi-Fi 下的高带宽时延积 (BDP)
                self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 2 * 1024 * 1024)
            except Exception:
                pass

        def log_request(self, code='-', size='-'):
            # 屏蔽 GM 控制面板内部轮询与静态静态资源请求，避免高频日志污染监控流
            if hasattr(self, 'path') and self.path and (
                self.path.startswith("/api/")
                or self.path.startswith("/favicon.ico")
                or self.path.startswith("/web/")
            ):
                return
            super().log_request(code, size)

    # 同时在后台启动 HTTP:80 监听，专供 C# OSS SDK 免证书免 DNS 极速直传
    def _start_http():
        try:
            srv_http = make_server(bind_ip, http_port, app, request_handler=_FilteredWSGIRequestHandler, threaded=True)
            try:
                srv_http.socket.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 2 * 1024 * 1024)
            except Exception:
                pass
            srv_http.serve_forever()
        except Exception as e:
            print(f"[V5] HTTP:{http_port} 监听跳过: {e}")

    if http_port:
        threading.Thread(target=_start_http, daemon=True).start()

    try:
        srv_https = make_server(bind_ip, port, app, request_handler=_FilteredWSGIRequestHandler, ssl_context=ssl_ctx, threaded=True)
        status[HTTPS_STATE_KEY] = 'ready'
        try:
            srv_https.socket.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 2 * 1024 * 1024)
        except Exception:
            pass
        srv_https.serve_forever()
    except (Exception, SystemExit) as e:
        status[HTTPS_STATE_KEY] = 'error'
        print(f"[V5] HTTPS:{port} 异常: {e}")
    finally:
        if status[HTTPS_STATE_KEY] == 'ready':
            status[HTTPS_STATE_KEY] = 'unknown'


def start_game_server(port, core, db, generator, codec_encode, codec_decode,
                      replay=None, material=None, frame_delay=0.0, *, shuffle_login_frames=False):
    """启动 game TCP 服务器（main 装配用）。返回 server 对象（serve_forever 前）。"""
    srv = ThreadedServer(("0.0.0.0", port), GameHandler)
    srv.core = core
    srv.db = db
    srv.generator = generator
    srv.codec_encode = codec_encode
    srv.codec_decode = codec_decode
    srv.replay = replay
    srv.material = material
    srv.frame_delay = frame_delay
    srv.shuffle_login_frames = shuffle_login_frames
    srv.game_port = port

    # 启动体力高精度主动定时器后台守护线程
    try:
        import fatigue_service as _fs
        _fs.start_fatigue_ticker()
    except Exception as _e:
        print(f"[V5] 体力主动定时器启动异常: {_e}")

    return srv


if __name__ == "__main__":
    # 自检：模块加载 + 依赖存在
    print("server_net 模块加载 OK")
    print("  transport:", pack_down, unpack_up, FrameParser)
    print("  core:", core_mod.CoreRequest, core_mod.Connection)
    print("  generator:", _gen.DEFAULT_UID)
