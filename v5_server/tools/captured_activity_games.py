"""Import native durable progress for Special Selection and resident minigames."""

from collections import Counter
import json
import math

from lazy_timer import get_daily_5am_ts
import pinball_service as pinball
import quanzhou_quest
import quanzhou_service as quanzhou
import resident_music_service as music
import sphero_battle_service as sphero_battle
import sphero_schedule_service as sphero_schedule
import summer_pub_service as summer_pub
import vehicle_ball_service as vehicle_ball
import warchess_service as warchess


ACTIVITY_GAME_SNAPSHOTS = {28801, 28837, 49001, 61047, 79601, 83016, 83017, 83020, 83124, 89011, 89401, 89701}
SPHERO_EARNED_HISTORY_IDS = {112061, 112062, 112063}


def _valid_states(rows, key, field, known, allowed):
    counts = Counter(row[key] for row in rows)
    return {row[key]: row[field] for row in rows
            if counts[row[key]] == 1 and row[key] in known and row[field] in allowed}


def restore_quanzhou(db, uid, snapshots, gaps, now_ts):
    counts = {}
    packet = snapshots.get(28801, {})
    if packet and not packet.get('_errors'):
        quests = packet.get('quest_list', [])
        known = _valid_states(quests, 'id', 'status', quanzhou_quest.MAINS, (0, 1, 2, 3, 9))
        mains, tasks = [], []
        for row in quests:
            mid = row['id']
            if mid not in known or row.get('expired_timestamp', 0):
                gaps.setdefault('quanzhou_quest_ids', []).append(mid)
                continue
            mains.append((uid, mid, known[mid], now_ts))
            children = row.get('task_list', [])
            statuses = _valid_states(children, 'id', 'status', quanzhou_quest.TASKS, (0, 1))
            for child in children:
                tid, progress = child['id'], child.get('progress', 0)
                cfg = quanzhou_quest.TASKS.get(tid)
                if tid not in statuses or cfg['main_task_id'] != mid or progress < 0:
                    gaps.setdefault('quanzhou_task_ids', []).append(tid)
                    continue
                tasks.append((uid, mid, tid, statuses[tid], min(progress, cfg['need']), now_ts))
        db.executemany('INSERT INTO qworld_quest(uid,main_quest_id,status,update_ts) VALUES(?,?,?,?)', mains)
        db.executemany('INSERT INTO qworld_quest_task(uid,main_quest_id,task_id,status,progress,update_ts) VALUES(?,?,?,?,?,?)', tasks)
        counts.update(quanzhou_quests=len(mains), quanzhou_quests_completed=sum(row[2] == 9 for row in mains),
                      quanzhou_quest_tasks=len(tasks))

    packet = snapshots.get(28837, {})
    if packet and not packet.get('_errors'):
        unlocked = sorted(set(packet.get('sys_id_list', [])) & quanzhou_quest.FUNCTIONS.keys())
        db.upsert('ops_common', uid, dict(kind=quanzhou_quest.KIND, item_id=str(quanzhou_quest.ACTIVITY),
                  value_json=json.dumps(unlocked)), keys=('uid', 'kind', 'item_id'))
        counts['quanzhou_functions'] = len(unlocked)

    packet = snapshots.get(79601, {})
    if packet.get('activity_id') == quanzhou.ACTIVITY and not packet.get('_errors'):
        maps = packet.get('stage_list', [])
        if len(maps) == 1:
            row = maps[0]
            if (row.get('stage_id') == quanzhou.MAP and row.get('map_status') == 0
                    and all(isinstance(value := row.get(key), (int, float)) and math.isfinite(value)
                            and abs(value) <= 10000000 for key in quanzhou.POSITION_FIELDS)):
                position = {key: row[key] for key in ('stage_id', 'map_status', *quanzhou.POSITION_FIELDS)}
                quanzhou.save(db, uid, dict(version=1, position=position, latest=None))
                counts['quanzhou_map_positions'] = 1
    return counts


def restore_music_games(db, uid, snapshots, gaps, now_ts):
    counts = {}
    packet = snapshots.get(61047, {})
    if packet and not packet.get('_errors'):
        tracks = packet.get('challenge_info', [])
        repeats = Counter(row['id'] for row in tracks)
        rows = []
        for row in tracks:
            mid, score, state = row['id'], row.get('score', 0), row.get('sign', 0)
            cfg = music.CATALOG.get(str(mid))
            if repeats[mid] != 1 or not cfg or not 0 <= score <= 0xffffffff or state not in (1, 2, 3):
                continue
            if cfg['rewards']:
                # This packet's sign is completion state. It carries no direct reward receipt.
                gaps.setdefault('unverified_music_reward_ids', []).append(mid)
                continue
            rows.append((uid, mid, score, state, now_ts))
        db.executemany('INSERT INTO resident_music_record(uid,music_id,score,sign,update_ts) VALUES(?,?,?,?,?)', rows)
        counts['resident_music_scores'] = len(rows)

    packet = snapshots.get(83124, {})
    if packet and not packet.get('_errors'):
        stages = packet.get('rhythm_stage_list', [])
        repeats = Counter(row['id'] for row in stages)
        rows = []
        for row in stages:
            sid, seconds = row['id'], row.get('use_seconds', 0)
            stars = sorted(set(row.get('star_id_list', [])))
            if (repeats[sid] == 1 and 5190300 <= sid <= 5190317 and 0 <= seconds <= 0xffffffff
                    and set(stars) <= {101, 102, 103}):
                rows.append((uid, sid, json.dumps(stars), seconds, now_ts))
        db.executemany('INSERT INTO rhythm_game_progress(uid,stage_id,star_id_list,use_seconds,update_ts) VALUES(?,?,?,?,?)', rows)
        story = {i for i in packet.get('story_id_list', []) if i == 911001011}
        db.executemany('INSERT OR IGNORE INTO rhythm_story_record(uid,story_id,update_ts) VALUES(?,?,?)',
                       [(uid, i, now_ts) for i in sorted(story)])
        counts['rhythm_game_stages'] = len(rows)
    return counts


def restore_warchess(db, uid, packet, gaps):
    if packet.get('_errors'):
        return {}
    groups = packet.get('chess_map_list', [])
    repeats = Counter(group['activity_id'] for group in groups)
    totals, selections = [], []
    for group in groups:
        aid, selected = group['activity_id'], group.get('chapter', 0)
        if repeats[aid] != 1:
            continue
        if selected in warchess.LEVELS and int(warchess.LEVELS[selected]['type']) == aid:
            selections.append((uid, aid, selected))
        chapters = group.get('chapter_info', [])
        chapter_counts = Counter(chapter['chapter_id'] for chapter in chapters)
        for chapter in chapters:
            cid = chapter['chapter_id']
            cfg = warchess.LEVELS.get(cid)
            if not cfg or int(cfg['type']) != aid or chapter_counts[cid] != 1:
                continue
            caps = {10203: cfg['sbox_num'], 10204: cfg['lbox_num']}
            seen = Counter(box['id'] for box in chapter.get('box', []))
            for box in chapter.get('box', []):
                bid, num = box['id'], box['num']
                if seen[bid] == 1 and 0 < num == caps.get(bid):
                    totals.append((uid, cid, bid, num))
                elif num:
                    gaps.setdefault('ambiguous_warchess_boxes', []).append(dict(chapter=cid, box_id=bid, count=num))
    db.executemany('INSERT INTO warchess_map(uid,activity_id,current_chapter) VALUES(?,?,?)', selections)
    db.executemany('INSERT INTO warchess_box(uid,chapter_id,box_id,num) VALUES(?,?,?,?)', totals)
    db.executemany('INSERT INTO ops_common(uid,kind,item_id,value_json) VALUES(?,?,?,?)',
                   [(owner, warchess.CAPTURED_BOX_RECEIPTS, f'{cid}:{bid}', str(num)) for owner, cid, bid, num in totals])
    return dict(warchess_box_groups=len(totals), warchess_boxes=sum(row[3] for row in totals),
                warchess_box_maps=len({cid for _, cid, _, _ in totals}))


def restore_sphero(db, uid, snapshots, histories, report, now_ts):
    gaps = report['unmapped']
    schedule = snapshots.get(83016, {})
    daily = snapshots.get(83017, {})
    boss = snapshots.get(83020, {})
    has_schedule = schedule.get('activity_id') == sphero_schedule.ACTIVITY and not schedule.get('_errors')
    has_daily = daily.get('activity_id') == sphero_schedule.ACTIVITY and not daily.get('_errors')
    has_boss = boss.get('activity_id') == 242851 and not boss.get('_errors')
    captured_at = report['capture_timestamp'] or 0
    valid_clock = 0 < captured_at <= now_ts
    same_day = valid_clock and get_daily_5am_ts(captured_at) == get_daily_5am_ts(now_ts)
    counts = {}

    if has_schedule or (has_daily and same_day):
        state = sphero_schedule.read(db, uid, now_ts=now_ts)
        history = {key: set() for key in SPHERO_EARNED_HISTORY_IDS}
        for packet in histories:
            if packet.get('_errors'):
                continue
            for row in packet.get('data_list', []):
                key, value = row.get('id'), row.get('data')
                if key in history and sphero_schedule.uint(value):
                    history[key].add(value)
        state['earned'] = max([state['earned']] + [next(iter(values)) for values in history.values() if len(values) == 1])

        entrusts = schedule.get('begin_entrust_list', []) if has_schedule else []
        indices = Counter(row['index'] for row in entrusts)
        for row in entrusts:
            index, job, start = row['index'], row['entrust_id'], row.get('start_time', 0)
            if (indices[index] != 1 or not 1 <= index <= 6 or job not in sphero_schedule.ENTRUSTS
                    or not 0 <= start <= (captured_at if valid_clock else now_ts) or (not start and index <= 3)):
                gaps.setdefault('sphero_entrust_slots', []).append(index)
                continue
            state['entrusts'].append(dict(index=index, entrust_id=job, start_time=start,
                                         accepted_at=start or (captured_at if valid_clock else now_ts)))
        if same_day and has_schedule:
            candidates = schedule.get('entrust_id_list', [])
            if (len(candidates) <= sphero_schedule.SET['activity_hero_challenge_task_choose_num'][0]
                    and all(i in sphero_schedule.ENTRUSTS for i in candidates)):
                state['pool'] = candidates
            refresh = schedule.get('entrust_refresh_times', 0)
            if 0 <= refresh <= sphero_schedule.SET['activity_hero_challenge_task_refresh_num'][0]:
                state['refresh'] = refresh
            state['claimed'] = bool(schedule.get('is_got_schedule_reward', False))
        if same_day and has_daily:
            entries = daily.get('schedule_list', [])
            slots = Counter(row['index'] for row in entries)
            state['schedules'] = [dict(index=row['index'], schedule_id=row['schedule_id'],
                                       is_finish=bool(row.get('is_finish', False))) for row in entries
                                  if 1 <= row['index'] <= 4 and slots[row['index']] == 1
                                  and row['schedule_id'] in sphero_schedule.SCHEDULES]
        sphero_schedule.save(db, uid, state)
        counts.update(sphero_entrusts=len(state['entrusts']), sphero_schedule_entries=len(state['schedules']))

    if has_schedule:
        story = set(schedule.get('passed_chapter_level_list', [])) & sphero_battle.STORY.keys()
        groups = schedule.get('train_list', [])
        group_count = Counter(row['type'] for row in groups)
        training = {}
        for row in groups:
            group, value = row['type'], row.get('value', 0)
            if group not in (2, 3, 4) or group_count[group] != 1 or not 0 <= value <= 3000:
                gaps.setdefault('sphero_train_groups', []).append(group)
                continue
            for sid in set(row.get('passed_level', [])):
                if sphero_battle.TRAIN.get(sid, {}).get('sub_type') == group:
                    training[sid] = (group, value)
        rows = [(uid, sphero_schedule.ACTIVITY, sid, 'unlock', 0, 0, now_ts) for sid in sorted(story)]
        rows.extend((uid, sphero_schedule.ACTIVITY, sid, 'progress', group, value, now_ts)
                    for sid, (group, value) in sorted(training.items()))
        db.executemany('''INSERT INTO sp_hero_challenge_stage(uid,activity_id,stage_id,stage_kind,group_type,value,update_ts)
            VALUES(?,?,?,?,?,?,?)''', rows)
        counts.update(sphero_story_stages=len(story), sphero_training_stages=len(training))

    if has_schedule or has_boss:
        state = sphero_battle.read(db, uid)
        if has_schedule and same_day:
            rewarded = schedule.get('challenge_times', 0)
            if 0 <= rewarded <= sphero_battle.CFG['settings']['activity_hero_challenge_max_num'][0]:
                state['rewarded'] = rewarded
        if has_boss:
            for row in boss.get('score_info_list', []):
                sid, score = row['stage_id'], row['score']
                if sid in sphero_battle.BOSSES and sphero_schedule.uint(score):
                    key = str(sid)
                    state['best'][key] = max(state['best'].get(key, 0), score)
            drawn = Counter()
            for reward in boss.get('got_award_cfg_list', []):
                if reward in sphero_battle.POOL and drawn[reward] < sphero_battle.POOL[reward]['total']:
                    state['pool_draws'].append(reward)
                    drawn[reward] += 1
                else:
                    gaps.setdefault('sphero_boss_rewards', []).append(reward)
            if same_day:
                fights = boss.get('fight_cnt', 0)
                if sphero_schedule.uint(fights):
                    state['boss_fights'] = fights
                state['boss_today'] = sorted(set(boss.get('stage_id_list', [])) & sphero_battle.BOSSES.keys())
        sphero_battle.save(db, uid, state)
        counts.update(sphero_boss_scores=len(state['best']), sphero_boss_rewards_claimed=len(state['pool_draws']))
    return counts


def restore_summer_pub(db, uid, packet):
    stages = sorted(set(packet.get('stage_list', [])) & summer_pub.BALLS.keys())
    battles = sorted(set(packet.get('battle_stage_list', [])) & summer_pub.COMBAT.keys())
    cooking = _valid_states(packet.get('cook_stage_list', []), 'stage_id', 'state', summer_pub.COOKS, (1, 2))
    illustrations = _valid_states(packet.get('illustrated', []), 'illustrated_id', 'view_state',
                                  summer_pub.CFG['illustrations'], (1, 2))
    time_state = packet.get('time_state', 1)
    summer_pub.save(db, uid, dict(stage_list=stages, battle_stages=battles, cook_stages=cooking,
                    illustrated=illustrations, time_state=time_state if time_state in (1, 2) else 1))
    return dict(summer_pub_stages=len(stages), summer_pub_battles=len(battles), summer_pub_cooking=len(cooking),
                summer_pub_illustrations=len(illustrations))


def restore_pinball(db, uid, packet):
    stages = sorted(set(packet.get('stage_list', [])) & pinball.NORMAL)
    skills = {sid for sid in packet.get('skills', []) if sid in pinball.SKILLS
              and pinball.SKILLS[sid]['skill_type'] in (1, 2)}
    skills.update(pinball.STAGES[sid]['skill_unlock'] for sid in stages if pinball.STAGES[sid]['skill_unlock'])
    equipped = list(dict.fromkeys(sid for sid in packet.get('select_active_skills', [])
                                  if sid in skills and pinball.SKILLS[sid]['skill_type'] == 1))
    level_limit = max(row['lv_up'] for row in pinball.STAGES.values())
    level = min(level_limit, max([1, packet.get('hai_la_level', 1)] + [pinball.STAGES[sid]['lv_up'] for sid in stages]))
    score = min(0xffffffff, max(0, packet.get('challenge_score', 0)))
    pinball.save(db, dict(uid=uid, stage_count=level, cleared_stage_list=stages, unlock_skill_list=sorted(skills),
                         equip_skill_list=equipped[:pinball.CFG['active_slots']], score=score))
    return dict(pinball_stages=len(stages), pinball_skills=len(skills), pinball_best_score=score)


def restore_vehicle_ball(db, uid, packet, now_ts):
    stages = sorted(set(packet.get('stages', [])) & vehicle_ball.STAGES.keys())
    buffs = _valid_states(packet.get('unlock_buffs', []), 'key', 'value', vehicle_ball.BUFFS, (0, 1))
    selected = packet.get('using_vehicle')
    if vehicle_ball.VEHICLES.get(selected, {}).get('unlock_stage') not in (0, *stages):
        selected = 50111
    vehicle_ball.save(db, uid, dict(stages=stages, using_vehicle=selected,
                      unlock_buffs=[dict(key=key, value=value) for key, value in sorted(buffs.items())]))
    receipts = [(uid, key, now_ts) for key, state in buffs.items() if state == 1 and len(vehicle_ball.BUFFS[key]['reward']) == 2]
    db.executemany('''INSERT OR IGNORE INTO claim_ledger(uid,kind,key_id,claim_ts)
        VALUES(?,'vehicle_ball_buff',?,?)''', receipts)
    return dict(vehicle_ball_stages=len(stages), vehicle_ball_buffs=len(buffs), vehicle_ball_rewards_claimed=len(receipts))
