"""Restore the Polyhedron snapshot and any receipt together at its login slot."""
from types import SimpleNamespace
from codec import encode
from login_frame_order import LoginSnapshot, replace_login_group
from polyhedron_flow import frame, cold_settlement
from weekly_challenge_service import get_polyhedron_activity, get_polyhedron_data

OWNED_COMMANDS = frozenset((18001, 18003, 18005))


def prepare_payloads(db, uid, policy, *, res_version=None, now_ts=None):
    payloads = {}
    if policy.allows(18001):
        ctx = SimpleNamespace(db=db,codec_encode=encode)
        with db.transaction():
            state = get_polyhedron_data(uid, db, res_version=res_version, now_ts=now_ts)
            packets = [frame(ctx, 18001, state)]
            packets += cold_settlement(ctx,uid)
            for packet in packets:
                if not policy.allows(packet.cmd):
                    raise ValueError('多维登录策略缺少必要状态: '+str(packet.cmd))
                payloads[packet.cmd] = packet.payload
    return payloads


def build_activity_payload(res_version, now_ts):
    activity = get_polyhedron_activity(res_version, now_ts=now_ts)
    payload = encode('sc_11003', {'activity': activity})
    if not payload:
        raise RuntimeError('sc_11003 多维活动初始化编码失败')
    return payload


def prepare_login_frames(frames, db, uid, generator, policy, res_version=None, *, now_ts=None):
    payloads = prepare_payloads(db, uid, policy, res_version=res_version, now_ts=now_ts)
    rows = [LoginSnapshot.generated(cmd, raw) for cmd, raw in payloads.items()]
    result = replace_login_group(frames, OWNED_COMMANDS, 18001, rows, template_commands=(18001,), after=11001)
    return result,payloads
