"""Prepare durable Rogue snapshots at the formation's login slot."""
from types import SimpleNamespace

from codec import encode
from login_frame_order import LoginSnapshot, insert_login_rows, replace_login_group
from rogueteam_battle import required_frame


OWNED_COMMANDS = frozenset((88001, 88013, 88019, 88015, 88023, 88027, 88211, 88217, 88221, 88315))


def prepare_payloads(db, uid, generator, policy, *, outside_data=None):
    from rogueteam_service import RogueTeamService

    skip_tutorial = (db.get_system_config('save.rogueteam_tutorial') == 'skip'
                     and db.get_system_config('save.owner_uid') == str(uid))
    payloads = {}
    played = not skip_tutorial and policy.allows(88029) and db.query(
        'SELECT 1 FROM rogueteam_session WHERE uid=? AND template_id=100001 '
        'AND (in_game=1 OR run_start_ts>0)', (uid,))
    if skip_tutorial or played:
        # This only sets UpdateGuideState's boolean; it grants no access,
        # stages, clear history, assets or other feature/tutorial completion.
        payloads[88029] = required_frame(SimpleNamespace(codec_encode=encode), 88029,
                                        dict(template_id=100001, finish_guide=1)).payload
    if policy.allows(88315):
        raw = generator.gen_payload(88315, uid=uid, db=db, rogue_outside_data=outside_data)
        if not isinstance(raw, bytes) or not raw:
            raise ValueError('推演羁绊登录状态缺失')
        payloads[88315] = raw
    if policy.allows(88001):
        svc = RogueTeamService.get(db=db)
        with db.transaction():
            data = svc.get_session_data(uid)
            from rogueteam_flow import row
            from rogueteam_tactics import state_packet
            tactics = state_packet(row(svc, uid))
            if policy.allows(88211):
                payloads[88211] = required_frame(SimpleNamespace(codec_encode=encode), 88211,
                                               tactics).payload
            elif tactics['id']:
                raise ValueError('推演登录策略缺少必要战术状态')
            if data and data.get('in_game'):
                pending = svc.pending_frames(uid)
                # 88221 only sets the flag. PathInitData in 88001 chooses the map
                # using that flag, so cold recovery must deliver the flag first.
                packets = [*(item for item in pending if item[0] == 88221),
                           (88001, data), (88013, dict(attr_list=data.get('attr_list', []))),
                           (88019, dict(hero_list=data.get('hero_list', []))),
                           *(item for item in pending if item[0] != 88221)]
                for cmd, obj in packets:
                    # One active-run snapshot must not omit its necessary tail.
                    if not policy.allows(cmd):
                        raise ValueError('推演登录策略缺少必要状态: ' + str(cmd))
                    payloads[cmd] = required_frame(SimpleNamespace(codec_encode=encode), cmd, obj).payload
    return payloads


def prepare_login_frames(frames, db, uid, generator, policy):
    payloads = prepare_payloads(db, uid, generator, policy)
    rows = [LoginSnapshot.generated(cmd, raw) for cmd, raw in payloads.items() if cmd != 88029]
    result = replace_login_group(frames, OWNED_COMMANDS, 88315, rows, template_commands=(88315, 88001, 88211))
    if 88029 in payloads:
        guide = LoginSnapshot.generated(88029, payloads[88029])
        index = next((i for i, row in enumerate(result) if row[1] == 88029), None)
        if index is None:
            insert_login_rows(result, 88029, [guide])
        else:
            result[index] = LoginSnapshot(result[index][0], 88029, result[index][2] or guide.header, guide.encoded)
            result[index + 1:] = [row for row in result[index + 1:] if row[1] != 88029]
    return result, payloads
