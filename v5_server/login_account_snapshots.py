"""Account and activity snapshots used by both login planners."""

import json


ACCOUNT_COMMANDS = (12089, 12123, 15007, 24019, 17021)
RECORDED_COMMANDS = frozenset((12123, 24019, 83401, 17021))
MONSTER_ACTIVITY = 282991
MONSTER_CHAPTERS = frozenset((6108, 6109))
TRIAL_HEROES = {377: 1166, 378: 1095, 379: 1085}
DRAW_STATS = ('is_first_draw', 'is_first_draw_limited', 'is_first_draw_lucky', 'total_buy_fatigue_times')
TRAVEL_STATS = ('memory', 'favorite', 'trust', 'mood', 'travel_state', 'plot_id')
TRAVEL_LISTS = ('plot_list', 'complete_ending', 'complete_task')
SKULD_TRAVEL_KEY = ('skuld_travel', 'state')


def _uint(value):
    return type(value) is int and 0 <= value <= 0xffffffff


def _ids(values):
    return list(dict.fromkeys(value for value in values if _uint(value) and value)) if isinstance(values, list) else []


def _records(values):
    return [entry for entry in values if isinstance(entry, dict)] if isinstance(values, list) else []


def _item(row):
    if not isinstance(row, dict):
        return None
    item_id, count, expiry = (row.get(key, 0) for key in ('id', 'num', 'time_valid'))
    if not all(_uint(value) for value in (item_id, count, expiry)) or not item_id or not count:
        return None
    return {'id': item_id, 'num': count, 'time_valid': expiry}


def _bag_instances(recorded):
    result = {}
    for row in _records(recorded.get('instance_list')):
        instance_id, item, choices = row.get('instance_id'), _item(row.get('item')), row.get('select_list', [])
        if not _uint(instance_id) or not instance_id or not item or not isinstance(choices, list):
            continue
        selected = [_item(choice) for choice in choices]
        if selected and all(selected):
            result[instance_id] = {'instance_id': instance_id, 'item': item, 'select_list': selected}
    return list(result.values())


def normalize_skuld_travel(recorded):
    body = {key: recorded[key] if _uint(recorded.get(key)) else 0 for key in TRAVEL_STATS}
    body.update({key: _ids(recorded.get(key)) for key in TRAVEL_LISTS})
    return body


def stored_skuld_travel(db, uid):
    row = db.get('ops_common', uid, 'AND kind=? AND item_id=?', SKULD_TRAVEL_KEY)
    try:
        value = json.loads(row.get('value_json')) if row else None
    except (ValueError, TypeError):
        return None
    return normalize_skuld_travel(value) if isinstance(value, dict) else None


def account_snapshot(db, uid, cmd, recorded=None):
    recorded = recorded or {}
    if cmd == 12089:
        row = db.get('game_user', uid) or {}
        return {key: row[key] if _uint(row.get(key)) else 0 for key in DRAW_STATS}
    if cmd == 12123:
        heroes = _ids(recorded.get('hero_id_list'))
        row = db.get('hero_trial', uid, 'AND activity_id=?', (4310701,)) or {}
        try:
            trials = json.loads(row.get('activity_info_json') or '[]')
        except (ValueError, TypeError):
            trials = []
        for entry in _records(trials):
            if not _uint(entry.get('id')):
                continue
            hero_id = TRIAL_HEROES.get(entry['id'])
            state = entry.get('challenge_state')
            if hero_id and type(state) is int and state in (1, 2) and hero_id not in heroes:
                heroes.append(hero_id)
        return {'hero_id_list': heroes}
    if cmd == 15007:
        return {'left_time_coin': 0, 'left_time_fatigue': 0}
    if cmd == 24019:
        return stored_skuld_travel(db, uid) or normalize_skuld_travel(recorded)
    if cmd == 17021:
        return {'instance_list': _bag_instances(recorded)}
    raise ValueError(f'未知的账号登录快照 {cmd}')


def monster_cosplay_snapshot(db, recorded=None):
    recorded = recorded or {}
    legacy_rows = recorded.get('monster_list') if recorded.get('activity_id') == MONSTER_ACTIVITY else None
    legacy = {row['id']: row for row in _records(legacy_rows) if _uint(row.get('id'))}
    rows = [row for row in db.query('SELECT chapter_id,stage_id_list,affix_map_json FROM monster_cosplay_cfg '
                                    'WHERE activity_id=? ORDER BY chapter_id', (MONSTER_ACTIVITY,))
            if row['chapter_id'] in MONSTER_CHAPTERS]
    if {row['chapter_id'] for row in rows} != MONSTER_CHAPTERS:
        return None
    monsters = []
    for row in rows:
        chapter_id = row['chapter_id']
        settings = legacy.get(chapter_id, {})
        stages = set(json.loads(row['stage_id_list'] or '[]'))
        affix_map = {(affix['affix_id'], affix['stage_id']) for affix in json.loads(row['affix_map_json'] or '[]')}
        affixes = [{'affix_id': affix['affix_id'], 'stage_id': affix['stage_id']}
                   for affix in _records(settings.get('affix_list'))
                   if _uint(affix.get('affix_id')) and _uint(affix.get('stage_id'))
                   and (affix['affix_id'], affix['stage_id']) in affix_map]
        scores = [{key: score[key] for key in ('id', 'last_score', 'max_score')}
                  for score in _records(settings.get('finished_point_stage'))
                  if all(_uint(score.get(key)) for key in ('id', 'last_score', 'max_score')) and score['id'] in stages]
        times = settings.get('skill_enhance_times')
        monsters.append({'id': chapter_id, 'affix_list': affixes,
                         'finished_stage': [stage for stage in _ids(settings.get('finished_stage')) if stage in stages],
                         'finished_point_stage': scores, 'skill_enhance_times': times if _uint(times) else 0})
    return {'activity_id': MONSTER_ACTIVITY, 'monster_list': monsters}
