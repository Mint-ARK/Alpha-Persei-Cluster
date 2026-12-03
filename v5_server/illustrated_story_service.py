"""Authoritative story-read evidence and required illustration delivery."""
import json
import sqlite3


CAPTURE_GALLERY_KIND = 'capture_gallery_access'


def filter_captured_gallery_access(plots, pictures, picture_cfg):
    """Captured gallery access cannot substitute for an oath or its reading gates."""
    from oath_service import OATH_HERO_CFG
    oath_stories = {sid for hero in OATH_HERO_CFG.values() for sid in hero['plot_levels']}
    allowed_pictures = set()
    for pid in pictures:
        cfg = picture_cfg.get(pid)
        if (cfg and cfg['unlock_condition'] == 800 and not cfg['wedding_role_id']
                and cfg['params'] and cfg['params'][0] not in oath_stories):
            allowed_pictures.add(pid)
    return set(plots) - oath_stories, allowed_pictures


def read_captured_gallery_access(db, uid, picture_cfg):
    try:
        rows = db.query("SELECT value_json FROM ops_common WHERE uid=? AND kind=? AND item_id='v1'",
                        (uid, CAPTURE_GALLERY_KIND))
    except sqlite3.OperationalError as exc:
        if 'no such table: ops_common' in str(exc):
            return set(), set()
        raise
    if not rows:
        return set(), set()
    value = json.loads(rows[0]['value_json'])
    return filter_captured_gallery_access(value['plot'], value['inbetweening'], picture_cfg)


def _list(raw):
    if isinstance(raw, list):
        return raw
    try:
        value = json.loads(raw or '[]')
    except (TypeError, ValueError):
        return []
    return value if isinstance(value, list) else []


def read_archive_stories(db, uid):
    from archive_service import ArchiveService
    service = ArchiveService.get_instance()
    stories = set()
    for row in db.query('SELECT archive_id,video_list,super_heart_link_list FROM hero_archive WHERE uid=?', (uid,)):
        _, cfg = service.get_archive_config(row['archive_id'])
        if not cfg:
            continue
        normal = set(int(i) for i in cfg.get('plot_ids', []))
        stories.update(i for i in _list(row['video_list']) if type(i) is int and i in normal)
        super_ids = cfg.get('super_plot_ids', [])
        for item in _list(row['super_heart_link_list']):
            if not isinstance(item, dict) or item.get('is_viewed') not in (1, True):
                continue
            index = item.get('index')
            if type(index) is int and 1 <= index <= len(super_ids):
                stories.add(int(super_ids[index-1]))
    return stories


def read_oath_stories(db, uid):
    from oath_service import OATH_HERO_CFG
    levels = {int(r['hero_id']): int(r['oath_level'] or 0) for r in db.query(
        'SELECT hero_id,oath_level FROM hero_oath WHERE uid=? AND oath=1', (uid,))}
    result = set()
    for row in db.query('SELECT hero_id,text_id FROM hero_oath_plot WHERE uid=?', (uid,)):
        hero, story = int(row['hero_id']), int(row['text_id'])
        needed = OATH_HERO_CFG.get(hero, {}).get('plot_levels', {}).get(story)
        if needed is not None and levels.get(hero, 0) >= needed:
            result.add(story)
    return result


def publish_story_unlock(ctx, uid, story_ids):
    """Called by validated readers inside their transaction, including retries."""
    from codec import encode
    from illustrated_listener import trigger_story_unlock, _push_frame
    from middleware import DownFrame
    plots, pictures = [], []
    for story_id in dict.fromkeys(story_ids):
        new_plots, new_pictures = trigger_story_unlock(ctx.db, uid, int(story_id))
        plots.extend(new_plots)
        pictures.extend(new_pictures)
    encoder = getattr(ctx, 'codec_encode', None) or encode
    for cmd, key, rows in ((52027, 'plot_info', plots), (52011, 'inbetweening_info', pictures)):
        if rows:
            payload = encoder(f'sc_{cmd}', {key: rows})
            if not payload:
                raise ValueError(f'剧情阅读的必要图鉴通知 sc_{cmd} 为空')
            _push_frame(ctx, DownFrame(cmd, payload))
