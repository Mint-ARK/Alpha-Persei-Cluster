"""Resolve pilot login frames from account services and version configuration."""

from codec import decode, encode
import autochess_login
import generator
import login_frame_settings
from login_planner import PILOT_SLOTS, FrameKey, LoginContext, PlannedFrame, assemble_login_plan
from multiplayer_policy import blocks_command
from new_player_login_policy import LoginPolicy
from res_version_manager import enter_connection_version, get_version_config, leave_connection_version
from skin_draw_service import DRAW_STATE_COMMANDS


def frame_from_data(cmd, data, source, *, instance=None):
    return PlannedFrame(FrameKey(cmd, instance), encode(f"sc_{cmd}", data), source)


def build_generated_frames(context, sources, **state):
    for cmd, source in sources:
        if context.allows(cmd):
            payload = generator.gen_payload(cmd, db=context.db, uid=context.uid,
                                            res_version=context.res_version, now_ts=context.now_ts,
                                            allow_recorded_fallback=False, **state)
            if payload is not None:
                yield PlannedFrame(FrameKey(cmd), payload, source)


def build_config_frames(context):
    commands = (cmd for cmd in login_frame_settings.FRAME_NAMES if context.allows(cmd))
    for cmd, payload in login_frame_settings.build_payloads(context.db, commands, uid=context.uid).items():
        yield PlannedFrame(FrameKey(cmd), payload, "login_settings")


def build_account_frames(context):
    from stage_service import StageService

    db, uid = context.db, context.uid
    yield from build_generated_frames(context, ((23015, "users"), (10503, "clock"), (23009, "users"), (10600, "system"),
                                                (12009, "users"), (15009, "currency"), (14009, "hero")))

    if context.allows(24009):
        plot = StageService.get_instance().get_plot_downframe_list(uid, db=db)
        yield frame_from_data(24009, {"user_chapter_list": plot}, "chapter")
    if context.allows(28001):
        # The legacy task snapshot performs task reconciliation before encoding.
        payload = generator.gen_payload(28001, db=db, uid=uid, res_version=context.res_version,
                                        now_ts=context.now_ts)
        if payload is not None:
            yield PlannedFrame(FrameKey(28001), payload, "task")


def build_backhome_frames(context):
    from backhome_service import BackHomeService

    db, uid = context.db, context.uid
    if context.allows(58001):
        payload = BackHomeService.get_instance().get_login_concise_payload(uid, db, now_ts=context.now_ts)
        yield PlannedFrame(FrameKey(58001), payload, "backhome")
    yield from build_generated_frames(context, (
        (58063, "dorm_information"), (58173, "idol_trainee"), (58169, "idol_trainee"),
        (58191, "idol_trainee"), (58189, "idol_trainee"),
        (58195, "dance_diy"), (58203, "dance_collection"),
    ))


def build_inventory_frames(context):
    yield from build_generated_frames(context, ((17009, "material"), (13009, "equip"), (13057, "equip"),
                                                (46011, "servant"), (50001, "chip")))


def build_lobby_frames(context):
    from regression_service import snapshots

    yield from build_generated_frames(context, ((30001, "mail"), (30017, "letter"),
                                                (16015, "draw"), (52001, "illustrated"),
                                                (91001, "momotalk"), (40023, "reservation")))
    for cmd, data in snapshots(context.db, context.uid, context.now_ts).items():
        if context.allows(cmd):
            yield frame_from_data(cmd, data, "regression")


def build_profile_frames(context):
    yield from build_generated_frames(context, (
        (12001, "story_unlock"), (12119, "completed_guides"),
        (12011, "guide"), (12111, "weak_guide"), (56001, "red_points"),
        (12029, "bgm"), (12033, "birthday"), (12039, "chat_sticker"), (12045, "daily_fatigue"),
        (32009, "profile"), (14201, "admin_skin"),
        (32011, "scene_view"), (21001, "reminders"), (19029, "friends"),
    ))


def build_empty_initializers(context):
    from login import EMPTY_INITIALIZER_FIELDS

    for cmd, field in EMPTY_INITIALIZER_FIELDS.items():
        if context.allows(cmd):
            yield frame_from_data(cmd, {field: []}, "initial_state")


def build_account_snapshots(context):
    from login_account_snapshots import ACCOUNT_COMMANDS, account_snapshot

    for cmd in ACCOUNT_COMMANDS:
        if context.allows(cmd):
            yield frame_from_data(cmd, account_snapshot(context.db, context.uid, cmd), "account")


def build_progression_frames(context):
    from minigame_point_service import resident_login_snapshots

    yield from build_generated_frames(context, (
        (24029, "chapter19"), (24017, "chapter_rewards"),
        (24061, "chapter_v2"), (47001, "teaching"), (47003, "teaching"),
        (28019, "activity_points"), (41001, "tower"), (48001, "matrix"), (48003, "matrix"),
        (49023, "warchess"),
        (49001, "warchess"), (53001, "achievement"), (55001, "abyss"),
        (28801, "quanzhou"), (28837, "quanzhou"), (79601, "quanzhou"), (86035, "quanzhou"), (86037, "quanzhou"),
        (52021, "loading_display"), (52025, "hero_race"), (24051, "skuld"),
        (89011, "core_verification"), (12023, "level_rewards"), (63005, "formation"),
        (68171, "osiris"), (68181, "ash"), (60105, "resident_points"), (60107, "resident_points"),
        (85101, "activity_point_reward"), (67001, "admin_cat_explore"), (59011, "newbie_activity"),
    ))
    if context.allows(60201):
        for _, body in resident_login_snapshots(context.db, context.uid, context.allows):
            yield frame_from_data(60201, body, "resident_points", instance=body["activity_id"])


def build_archive_frames(context):
    from skuld_service import archive_login_state

    if context.allows(24043):
        unlocked, unread = archive_login_state(context.db, context.uid)
        yield frame_from_data(24043, {"plot_list": sorted(unlocked)}, "stage_archive")
        if unread and context.allows(24045):
            yield frame_from_data(24045, {"plot_list": sorted(unread)}, "stage_archive")


def build_history_frames(context):
    from summer_board_service import hint_payload, read

    if context.allows(51001) or context.allows(85035):
        _, state = read(context.db, context.uid)
        yield from build_generated_frames(context, ((51001, "history"), (85035, "summer_board")),
                                          summer_board_state=state)
    if context.allows(85105):
        yield frame_from_data(85105, hint_payload(context.db, context.uid), "summer_board")


def build_sphero_frames(context):
    from sphero_schedule_service import read, schedule_payload, snapshot

    yield from build_generated_frames(context, (
        (83021, "sphero_puzzle"), (83020, "sphero_battle"), (83026, "sphero_barbecue"),
    ))
    db, uid, now = context.db, context.uid, context.now_ts
    if context.allows(83016):
        state = read(db, uid, now_ts=now)
        yield frame_from_data(83016, snapshot(db, uid, state=state, now_ts=now), "sphero_schedule")
        if context.allows(83017):
            yield frame_from_data(83017, schedule_payload(db, uid, state=state), "sphero_schedule")


def build_rogue_frames(context):
    from rogueteam_login import prepare_payloads
    from rogueteam_service import RogueTeamService

    db, uid = context.db, context.uid
    outside = None
    if context.allows(88305) or context.allows(88315):
        outside = RogueTeamService.get(db=db).get_outside_data(uid, now_ts=context.now_ts)
    yield from build_generated_frames(context, ((88305, "rogueteam"), (88309, "rogue_point_rewards")),
                                      rogue_outside_data=outside)
    for cmd, payload in prepare_payloads(db, uid, generator, context, outside_data=outside).items():
        if context.allows(cmd):
            yield PlannedFrame(FrameKey(cmd), payload, "rogueteam")


def build_minigame_frames(context):
    yield from build_generated_frames(context, (
        (89421, "hodur"), (83124, "rhythm_game"), (89701, "vehicle_ball"),
        (89401, "pinball"), (89601, "rogue_card"), (84331, "kadas_race"), (61047, "resident_music"),
    ))


def build_economy_frames(context):
    yield from build_generated_frames(context, (
        (20007, "shop"), (20009, "shop"), (34007, "recharge"), (34021, "recharge"),
        (34023, "monthly_card"), (34101, "paid_entitlement"), (34031, "battlepass"),
        (11015, "sign_in"), (11013, "sign_in"), (17027, "sign_in"), (17033, "sign_in"),
    ))


def build_trust_frames(context):
    from login import build_trust_login_payload

    for cmd in (73005, 73007, 73001):
        if context.allows(cmd):
            payload = build_trust_login_payload(context.db, context.uid, cmd, encode)
            yield PlannedFrame(FrameKey(cmd), payload, "trust")
    yield from build_generated_frames(context, ((14501, "oath"), (14503, "oath")))


def build_resource_frames(context):
    from enchantment_challenge import snapshot
    from stage_service import StageService

    db, uid = context.db, context.uid
    if context.allows(25009):
        batches = {201: [], 203: [], 202: []}
        for row in StageService.get_instance().get_resource_downframe_list(uid, db=db):
            batches[row["id"] // 10000].append(row)
        for family, rows in batches.items():
            yield frame_from_data(25009, {"daily_battle_list": rows}, "chapter", instance=family)

    if context.allows(42001):
        state = snapshot(db, uid, now_ts=context.now_ts)
        yield frame_from_data(42001, state, "enchantment_challenge")
    if context.allows(43001):
        payload = generator.gen_payload(43001, db=db, uid=uid, res_version=context.res_version,
                                        now_ts=context.now_ts)
        if payload is not None:
            yield PlannedFrame(FrameKey(43001), payload, "battle_equip")


def build_activity_frames(context):
    from activity_login_metadata import snapshots
    from cultivate_hero_service import login_frames as cultivate_frames
    from pt_scroll_service import login_frames as pt_scroll_frames

    if not context.allows(11001):
        return
    db, uid, now = context.db, context.uid, context.now_ts
    activities = generator.get_activity_list(db, uid, context.res_version, now_ts=now)
    yield frame_from_data(11001, {"activity_list": activities}, "activity")
    for cmd, build in ((64077, cultivate_frames), (76151, pt_scroll_frames)):
        if context.allows(cmd):
            for packet in build(db, uid, activities, encode, now_ts=now):
                identity = decode(packet.payload, f"sc_{cmd}")["activity_id"]
                yield PlannedFrame(FrameKey(cmd, identity), packet.payload, "activity")
    for cmd, identity, body in snapshots(db, uid, activities, now_ts=now, allowed=context.allows):
        yield frame_from_data(cmd, body, "activity", instance=identity)


def build_skin_draw_frames(context):
    from skin_draw_service import login_packets

    if not any(context.allows(cmd) for cmd in DRAW_STATE_COMMANDS):
        return
    for cmd, body in login_packets(context.db, context.uid, context.res_version, allowed=context.allows):
        frame = frame_from_data(cmd, body, "skin_draw", instance=body.get("activity_id"))
        if not frame.payload:
            raise RuntimeError(f"sc_{cmd} 抽取活动进度编码为空")
        yield frame


def build_dream_frames(context):
    from weekly_challenge_service import get_boss_challenge_data

    if not context.allows(45201):
        return
    db, uid, now = context.db, context.uid, context.now_ts
    db.check_and_lazy_refresh_boss_challenge(uid, now)
    selection = db.get_boss_challenge_progress(uid) or {}
    payloads = get_boss_challenge_data(uid, db, strict=True, now_ts=now, selection=selection)
    for cmd, body in zip((45201, 45001, 45101), payloads, strict=True):
        if context.allows(cmd):
            yield frame_from_data(cmd, body, "boss_challenge")


def build_weekly_frames(context):
    from core_special_challenge import COMMANDS, active_groups
    from weekly_challenge_service import get_mythic_data

    db, uid = context.db, context.uid
    mythic_commands = (44007, 44009, 44019, 44021, 44023)
    if any(context.allows(cmd) for cmd in mythic_commands):
        for cmd, body in zip(mythic_commands, get_mythic_data(uid, db), strict=True):
            if context.allows(cmd):
                yield frame_from_data(cmd, body, "mythic")
    yield from build_generated_frames(context, (
        (35011, "equip_seizure"), (75009, "core_verification"),
        (75017, "heart_demon"), (89021, "core_verification"),
    ))
    if context.allows(11001):
        for group in active_groups(context.res_version, context.now_ts):
            cmd = COMMANDS[group.mode]
            if context.allows(cmd):
                payload = generator.gen_payload(cmd, uid=uid, db=db, res_version=context.res_version,
                                                special_now=context.now_ts, allow_recorded_fallback=False)
                if not payload:
                    raise RuntimeError(f"特殊挑战状态 sc_{cmd} 生成失败")
                yield PlannedFrame(FrameKey(cmd), payload, "core_verification")


def build_autochess_frames(context, *, log=None):
    for cmd, payload in autochess_login.prepare_payloads(context.db, context.uid, context, log).items():
        yield PlannedFrame(FrameKey(cmd), payload, "autochess")
    yield from build_generated_frames(context, ((89207, "autochess"), (90051, "autochess_cards")))


def build_polyhedron_frames(context):
    from polyhedron_login import build_activity_payload, prepare_payloads

    payloads = prepare_payloads(context.db, context.uid, context, res_version=context.res_version,
                                now_ts=context.now_ts)
    if payloads and not context.allows(11001) and context.allows(11003):
        activity = build_activity_payload(context.res_version, context.now_ts)
        yield PlannedFrame(FrameKey(11003), activity, "polyhedron")
    for cmd, payload in payloads.items():
        yield PlannedFrame(FrameKey(cmd), payload, "polyhedron")


def prepare_login_pilot(db, uid, *, res_version, now_ts, policy=None, log=None):
    """Materialize the pilot sources, including existing account settlement."""
    from login import settle_login_state

    if not db.get("users", uid):
        raise ValueError(f"登录存档缺少 UID {uid} 的用户记录")
    version = str(res_version)
    if policy is None:
        policy = LoginPolicy(db, uid)
    version_cfg = get_version_config(version)
    suppressed = set(version_cfg.get("suppressed_cmds", ()))
    # The old path produces dream children only when the parent can be sent.
    suppressed.update(key.cmd for key in PILOT_SLOTS
                      if not policy.allows(key.cmd) or blocks_command(key.cmd))
    if 45201 in suppressed:
        suppressed.update((45001, 45101))
    if 11001 in suppressed:
        suppressed.add(11015)
    if 11015 not in suppressed:
        sign_end = generator.seven_day_sign_end_ts(db, uid, int(version_cfg["sign_activity_id"]), version)
        if sign_end is not None and sign_end <= now_ts:
            suppressed.add(11015)
    if suppressed.intersection((20007, 20009, 11001)):
        suppressed.update(DRAW_STATE_COMMANDS)
    if 48001 in suppressed:
        suppressed.add(48003)
    if 83016 in suppressed:
        suppressed.add(83017)
    if autochess_login.SNAPSHOT_COMMANDS & suppressed:
        suppressed.update(autochess_login.SNAPSHOT_COMMANDS | {89109})
    if getattr(policy, 'mode', None) == 'unlocked':
        suppressed.add(83401)
    context = LoginContext(db, uid, version, int(now_ts), frozenset(suppressed))
    version_token = enter_connection_version(version)
    try:
        settle_login_state(db, uid, policy, log or (lambda *a, **kw: None), now_ts=context.now_ts)
        autochess_frames = tuple(build_autochess_frames(context, log=log))
        polyhedron_frames = tuple(build_polyhedron_frames(context))
        # The backhome and illustrated generators also reconcile account state.
        # Read achievements and story unlocks after that work. Wire order is separate.
        frames = tuple(frame for build in (build_account_frames, build_backhome_frames, build_config_frames,
                                          build_empty_initializers, build_account_snapshots, build_resource_frames,
                                          build_inventory_frames, build_lobby_frames,
                                          build_profile_frames, build_progression_frames,
                                          build_archive_frames,
                                          build_history_frames, build_sphero_frames, build_rogue_frames, build_minigame_frames,
                                          build_economy_frames, build_trust_frames,
                                          build_activity_frames, build_skin_draw_frames, build_dream_frames,
                                          build_weekly_frames)
                       for frame in build(context))
    finally:
        leave_connection_version(version_token)
    return context, autochess_frames + polyhedron_frames + frames


def build_login_pilot(db, uid, *, res_version, now_ts, policy=None, log=None):
    """Inspect the pilot slice. Preparation can settle state in the supplied test DB."""
    context, frames = prepare_login_pilot(db, uid, res_version=res_version,
                                         now_ts=now_ts, policy=policy, log=log)
    return assemble_login_plan(context, frames, preview=True)
