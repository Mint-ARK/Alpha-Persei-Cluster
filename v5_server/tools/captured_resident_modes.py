"""Restore durable progress from the resident modes' login snapshots."""

from collections import Counter

import ash_service
import osiris_service
from activity_content_service import catalog as activity_catalog
from admin_cat_explore_service import EXPLORE_AREA_CFG, EXPLORE_LEVEL_CFG, EXPLORE_MEOW_CFG, EXPLORE_MEOW_SKILL_CFG
from admin_cat_log_service import visible_events
from autochess_progress import CFG as AUTOCHESS_CFG, MEDALS
from lazy_timer import get_weekly_mon_5am_ts
from minigame_point_service import rewards_for
from new_player_service import config as player_config
from polyhedron_flow import CONTRACT
from polyhedron_service import PolyhedronRunManager, get_poly_cfg
from weekly_challenge_service import get_polyhedron_activity


RESIDENT_MODE_SNAPSHOTS = {18001, 41001, 67001, 68171, 68181, 89201, 90051}
RESIDENT_POINT_ACTIVITIES = {osiris_service.ACTIVITY, ash_service.ACTIVITY}


def _unique(rows, field):
    counts = Counter(row[field] for row in rows)
    return [row for row in rows if counts[row[field]] == 1], sorted(i for i, n in counts.items() if n > 1)


def restore_admin_cat_explore(db, uid, packet, report, now_ts):
    gaps = report['unmapped']
    if packet.get('_errors'):
        gaps['admin_cat_explore'] = 'invalid_snapshot'
        return {}
    captured_at = report['capture_timestamp'] or 0
    valid_clock = 0 < captured_at <= now_ts
    observed_at = captured_at if valid_clock else now_ts
    week = get_weekly_mon_5am_ts(now_ts)
    same_week = valid_clock and get_weekly_mon_5am_ts(captured_at) == week
    daily_time = packet.get('daily_time', 0)
    state = dict(weekly_time=min(7, max(0, packet.get('weekly_time', 0))),
                 daily_time=daily_time if 0 < daily_time <= observed_at else 0,
                 weekly_reward_state=int(same_week and packet.get('weekly_reward_state') == 1),
                 weekly_scene_open=int(same_week and packet.get('weekly_scene_open') == 1),
                 total_explore_c=max(0, packet.get('total_explore_c', 0)), last_weekly_reset_ts=week)
    db.save_admin_cat_explore_data(uid, state)

    cats, skipped_cats = _unique(packet.get('mimir', []), 'mimir_id')
    restored = set()
    for row in cats:
        mid = row['mimir_id']
        skill_id = EXPLORE_MEOW_CFG.get(mid, {}).get('skill')
        skill = row.get('skill', [])
        if (skill_id not in EXPLORE_MEOW_SKILL_CFG or len(skill) != 1 or skill[0]['skill_id'] != skill_id
                or not 1 <= skill[0]['skill_level'] <= len(EXPLORE_MEOW_SKILL_CFG[skill_id]['skill_effect'])):
            skipped_cats.append(mid)
            continue
        db.unlock_admin_cat(uid, mid, skill_level=skill[0]['skill_level'])
        restored.add(mid)

    queues, skipped_areas = _unique(packet.get('explore_queue', []), 'area_id')
    assignments = Counter(row['mimir_id'] for row in queues)
    hour_limit = max(item['time'] for item in EXPLORE_LEVEL_CFG.values())
    imported_queues = event_count = 0
    for row in queues:
        area, cat = row['area_id'], row['mimir_id']
        start, stop, hours = row['start_time'], row['stop_time'], row['target_explore_hour']
        if (area not in EXPLORE_AREA_CFG or cat not in restored or assignments[cat] != 1
                or not 0 < start <= observed_at or not 0 < hours <= hour_limit or stop - start != hours * 3600):
            skipped_areas.append(area)
            continue
        # The server removes a queue when its reward is claimed. A captured
        # expired queue therefore remains available for manual settlement.
        events = visible_events(row.get('explore_event', []), stop - start)
        db.save_admin_cat_queue(uid, area, cat, start, stop, hours, events)
        imported_queues += 1
        event_count += len(events)
    if skipped_cats or skipped_areas:
        gaps['admin_cat_explore_rows'] = dict(cats=sorted(skipped_cats), areas=sorted(skipped_areas))
    return dict(admin_cat_skills=len(restored), admin_cat_queues=imported_queues, admin_cat_events=event_count)


def restore_osiris_study(db, uid, packet, gaps, now_ts):
    stages, skipped = _unique(packet.get('pass_stages', []), 'stage_id')
    rows = []
    for row in stages:
        sid = row['stage_id']
        duration, score = row.get('pass_time', 0), row.get('point', 0)
        if sid in osiris_service.STAGES and 0 <= duration <= 0xffffffff and 0 <= score <= 0xffffffff:
            rows.append((uid, sid, duration, score, now_ts))
        else:
            skipped.append(sid)
    db.executemany('''INSERT INTO osiris_stage_progress(uid,stage_id,score,settle,update_ts)
        VALUES(?,?,?,?,?)''', rows)
    restored_chapters = set(osiris_service.chapters({row[1] for row in rows}))
    db.executemany('''INSERT INTO osiris_chapter_progress(uid,chapter_no,value,update_ts)
        VALUES(?,?,?,?)''', [(uid, cid, cid, now_ts) for cid in sorted(restored_chapters)])
    if skipped:
        gaps['osiris_stage_ids'] = sorted(skipped)
    if unmatched := sorted(restored_chapters.symmetric_difference(packet.get('pass_chapters', []))):
        gaps['osiris_chapter_ids'] = unmatched
    return dict(osiris_stages=len(rows), osiris_chapters=len(restored_chapters))


def restore_ash_stages(db, uid, packet, gaps, now_ts):
    stages, skipped = _unique(packet.get('pass_stages', []), 'stage_id')
    rows = []
    for row in stages:
        sid, point = row['stage_id'], row.get('point', 0)
        if sid in ash_service.STAGES and 0 <= point <= 0xffffffff:
            rows.append((uid, sid, point, now_ts))
        else:
            skipped.append(sid)
    db.executemany('INSERT INTO ash_shoot_stage(uid,stage_id,point,update_ts) VALUES(?,?,?,?)', rows)
    if skipped:
        gaps['ash_stage_ids'] = sorted(skipped)
    return dict(ash_stages=len(rows))


def restore_resident_point_receipts(db, uid, packets, gaps, now_ts):
    receipts = {}
    conflicting = set()
    unsupported = set()
    for packet in packets:
        aid = packet.get('activity_id')
        if packet.get('_errors'):
            continue
        if aid not in RESIDENT_POINT_ACTIVITIES:
            if aid:
                unsupported.add(aid)
            continue
        snapshot = (packet.get('point', 0), frozenset(packet.get('reward_list', [])))
        if aid in receipts and receipts[aid] != snapshot:
            conflicting.add(aid)
        receipts[aid] = snapshot
    if conflicting:
        gaps['conflicting_resident_point_activities'] = sorted(conflicting)
    if unsupported:
        gaps['unmapped_resident_point_activities'] = sorted(unsupported)
    counts = {}
    for aid in receipts.keys() - conflicting:
        captured_point, claimed = receipts[aid]
        accepted = claimed & rewards_for(aid).keys()
        db.executemany('''INSERT OR IGNORE INTO activity_point_reward(uid,activity_id,reward_id,update_ts)
            VALUES(?,?,?,?)''', [(uid, aid, rid, now_ts) for rid in sorted(accepted)])
        counts['osiris_rewards_claimed' if aid == osiris_service.ACTIVITY else 'ash_rewards_claimed'] = len(accepted)
        if unknown := sorted(claimed - accepted):
            gaps.setdefault('resident_point_reward_ids', {})[aid] = unknown
        points = osiris_service.sync(db, uid) if aid == osiris_service.ACTIVITY else ash_service.film(db, uid)
        if captured_point != points:
            gaps.setdefault('resident_point_totals', {})[aid] = dict(captured=captured_point, restored=points)
    return counts


def restore_tower(db, uid, packet, stage_catalog, gaps):
    areas = {int(cid): chapter['stages'] for cid, chapter in player_config()['chapters'].items()
             if chapter['type'] == 7}
    rows, skipped = _unique(packet.get('info_list', []), 'area')
    frontiers, cleared = [], []
    for row in rows:
        area, stage = row['area'], row['stage']
        sections = areas.get(area, [])
        if stage not in sections:
            skipped.append(area)
            continue
        stages = sections[:sections.index(stage) + 1]
        if any(stage_catalog.get(str(sid), {}).get('chapter_id') != area for sid in stages):
            skipped.append(area)
            continue
        frontiers.append((uid, area, stage))
        for sid in stages:
            meta = stage_catalog[str(sid)]
            cleared.append((uid, sid, area, meta['name'], meta['category'], meta['max_star'], meta['stamina_need']))
    db.executemany('INSERT INTO tower(uid,area,stage) VALUES(?,?,?)', frontiers)
    # The frontier proves that preceding stages were cleared at least once.
    # StageService reads chapter for first-clear checks. There are no captured star counts.
    db.executemany('''INSERT INTO chapter(uid,id,chapter_id,name,category,max_star,stamina_need,clear_times,star_list)
        VALUES(?,?,?,?,?,?,?,1,'[0,0,0]') ON CONFLICT(uid,id) DO UPDATE
        SET clear_times=MAX(1, COALESCE(chapter.clear_times,0))''', cleared)
    if skipped:
        gaps['tower_areas'] = sorted(skipped)
    return dict(tower_areas=len(frontiers), tower_cleared_stages=len(cleared))


def restore_autochess(db, uid, packet, gaps, captured_at):
    stages, unknown_stages = _unique(packet.get('stage_list', []), 'id')
    medals, unknown_medals = _unique(packet.get('medal', []), 'id')
    stages_to_write, medals_to_write = [], []
    # The second-season tutorial 401 has a durable completion flag in the
    # same packet. Keeping it does not enable its multiplayer battle path.
    max_time = captured_at or 0xffffffff
    for row in stages:
        if str(row['id']) in AUTOCHESS_CFG['stages'] and 0 < row['time'] <= max_time:
            stages_to_write.append((uid, row['id'], row['time']))
        else:
            unknown_stages.append(row['id'])
    for row in medals:
        unlocked = row.get('unlock_time', 0)
        upgraded = row.get('upgrade_time', 0)
        if (row['id'] in MEDALS and row['level'] in (1, 2) and 0 < unlocked <= max_time
                and (not upgraded or unlocked <= upgraded <= max_time)):
            medals_to_write.append((uid, row['id'], row['level'], unlocked, upgraded))
        else:
            unknown_medals.append(row['id'])
    db.executemany('INSERT INTO autochess_stage(uid,stage_id,clear_time) VALUES(?,?,?)', stages_to_write)
    db.executemany('INSERT INTO autochess_medal(uid,medal_id,level,unlock_time,upgrade_time) VALUES(?,?,?,?,?)',
                   medals_to_write)
    if unknown_stages or unknown_medals:
        gaps['autochess_progress'] = dict(stages=sorted(unknown_stages), medals=sorted(unknown_medals))
    return dict(autochess_stages=len(stages_to_write), autochess_medals=len(medals_to_write))


def restore_autochess_collection(db, uid, packet, gaps, now_ts):
    cards, skipped = _unique(packet.get('card_list', []), 'id')
    rows = []
    for seq, row in enumerate(cards):
        if row['id'] > 0 and row['num'] > 0:
            rows.append((uid, row['id'], row['num'], now_ts, seq))
        else:
            skipped.append(row['id'])
    db.executemany('INSERT INTO autochess_card(uid,card_id,num,update_ts,seq) VALUES(?,?,?,?,?)', rows)
    meta = {field: packet[field] for field in ('rank_score', 'energy', 'sunglasses')
            if field in packet and packet[field] >= 0}
    if meta:
        db.upsert('autochess_meta', uid, dict(**meta, update_ts=now_ts))
    if skipped:
        gaps['autochess_card_ids'] = sorted(skipped)
    return dict(autochess_cards=len(rows))


def restore_polyhedron(db, uid, packet, report, now_ts, res_version):
    gaps = report['unmapped']
    source_id = packet.get('activity_id')
    target_id = get_polyhedron_activity(res_version, now_ts)['activity_id']
    source = activity_catalog(res_version)['activities'].get(str(source_id), {})
    if source_id != target_id and source.get('activity_template') != 73:
        gaps['polyhedron_activity_id'] = source_id
        return {}

    cfg = get_poly_cfg()
    counts = {}
    for field, table, column, ids, known in (
        ('beacons', 'polyhedron_beacon', 'beacon_id', packet.get('beacon_id_list', []), CONTRACT['beacons']),
        ('difficulties', 'polyhedron_difficulty', 'difficulty_id', packet.get('clear_difficulty_list', []), CONTRACT['difficulties']),
        ('terminals', 'polyhedron_terminal', 'terminal_id', packet.get('terminal', {}).get('upgrade_id_list', []), CONTRACT['terminals']),
    ):
        accepted = {i for i in ids if str(i) in known}
        db.executemany(f'INSERT INTO {table}(uid,{column},update_ts) VALUES(?,?,?)',
                       [(uid, i, now_ts) for i in sorted(accepted)])
        counts[f'polyhedron_{field}'] = len(accepted)
        if unknown := sorted(set(ids) - accepted):
            gaps[f'polyhedron_{field}'] = unknown

    heroes, skipped_heroes = _unique(packet.get('unlocked_hero_list', []), 'hero_id')
    restored_heroes = []
    for row in heroes:
        hero = row['hero_id']
        if str(hero) not in cfg['poly_heroes']:
            skipped_heroes.append(hero)
            continue
        astrolabes = row.get('astrolabe_id_list', [])
        if len(astrolabes) > 3 or len(set(astrolabes)) != len(astrolabes) or any(
                CONTRACT['astrolabes'].get(str(i), {}).get('hero_astrolabe_suit_id', 0) // 1000 != hero
                for i in astrolabes):
            gaps.setdefault('polyhedron_astrolabe_heroes', []).append(hero)
            astrolabes = []
        slots = (astrolabes + [0, 0, 0])[:3]
        restored_heroes.append((uid, hero, *slots, now_ts))
    db.executemany('''INSERT INTO polyhedron_hero(uid,hero_id,astrolabe_1,astrolabe_2,astrolabe_3,update_ts)
        VALUES(?,?,?,?,?,?)''', restored_heroes)
    if skipped_heroes:
        gaps['polyhedron_hero_ids'] = sorted(skipped_heroes)
    counts['polyhedron_heroes'] = len(restored_heroes)

    samples, skipped_samples = _unique(packet.get('manual', {}).get('sample_list', []), 'id')
    restored_samples = []
    for row in samples:
        if str(row['id']) in cfg['artifacts'] and row['state'] in (1, 2):
            restored_samples.append((uid, row['id'], row['state'], now_ts))
        else:
            skipped_samples.append(row['id'])
    db.executemany('INSERT INTO polyhedron_artifact(uid,artifact_id,state,update_ts) VALUES(?,?,?,?)', restored_samples)
    if skipped_samples:
        gaps['polyhedron_artifact_ids'] = sorted(skipped_samples)
    counts['polyhedron_artifacts'] = len(restored_samples)

    captured_at = report['capture_timestamp'] or 0
    cycle = PolyhedronRunManager.get_policy_cycle_id(now_ts)
    same_cycle = (source_id == target_id and 0 < captured_at <= now_ts
                  and PolyhedronRunManager.get_policy_cycle_id(captured_at) == cycle)
    levels = set(packet.get('decision', {}).get('apply_id_list', []))
    if same_cycle:
        accepted_levels = {i for i in levels if 1 <= i <= 20}
        db.executemany('INSERT INTO polyhedron_policy_claimed(uid,activity_id,level,update_ts) VALUES(?,?,?,?)',
                       [(uid, target_id, i, now_ts) for i in sorted(accepted_levels)])
        counts['polyhedron_policy_rewards_claimed'] = len(accepted_levels)
        if levels - accepted_levels:
            gaps['polyhedron_policy_reward_ids'] = sorted(levels - accepted_levels)
    else:
        db.execute('UPDATE currency SET num=0 WHERE uid=? AND id=45', (uid,))
        gaps['polyhedron_policy_window'] = dict(source_activity_id=source_id, local_activity_id=target_id)
    game = packet.get('game', {})
    if game.get('state', 1) != 1 or game.get('start_info') or game.get('progress'):
        gaps['polyhedron_active_run'] = True
    db.upsert('polyhedron_meta', uid, dict(activity_id=target_id, game_state=1, policy_cycle_start=cycle,
              reset_times=int(bool(packet.get('terminal', {}).get('reset_times', 1))) if same_cycle else 1,
              is_new=int(bool(packet.get('is_new'))) if same_cycle else 0,
              already_challenge_times=max(0, packet.get('already_challenge_times', 0)) if same_cycle else 0,
              update_ts=now_ts), keys=('uid', 'activity_id'))
    return counts
