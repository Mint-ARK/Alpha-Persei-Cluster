"""Daily login chat greetings, separate from calendar gift mail."""
import concurrent.futures
import datetime
import json
import logging
import threading
import time

import ai_bot_config
import ai_bot_service
import ai_chat_compaction
import ai_event_memory
from ai_calendar import get_calendar_events
from ai_context_builder import get_context_builder
from ai_translator import AITranslator, _load_user_extra
from event_bus import Events, bus

logger = logging.getLogger(__name__)
_executor = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix='AIHello')
_pending = set()
_pending_lock = threading.Lock()
_event_pending = {}
_EVENT_COOLDOWNS = {'hero_skin': 10 * 60, 's_rank_draw': 90, Events.TRUST_LEVEL_UP: 5 * 60}
_DEFAULT_EVENT_COOLDOWN = 120


def _character(db, cid):
    return db.get_ai_character(cid) or db.get_ai_character_by_hero_id(cid)


def greeting_plan(db, uid, today):
    """Respect existing all/holiday/birthday/none preferences; one canonical role slot."""
    extra = json.loads(db.get('users', uid)['extra'] or '{}')
    preferences = {}
    for raw_id, mode in extra.get('ai_greeting_settings', {}).items():
        character = _character(db, int(raw_id))
        if character:
            preferences.setdefault(int(character['char_id']), []).append(mode)
    translator = AITranslator(db=db)
    events = [{'type': 'login', 'name': '今日首次登录'}]
    events += [event for event in get_calendar_events(today, uid=uid, db=db)['events']
               if event['type'] in ('user_birthday', 'holiday', 'solar_term')]
    plan = {}
    for event in events:
        for cid in translator.resolve_candidates(uid, db, event):
            character = _character(db, cid)
            if not character or not character.get('is_active'):
                continue
            canonical = int(character['char_id'])
            modes = preferences.get(canonical, [])
            if 'none' in modes:
                continue
            # Explicit preference aliases are canonicalized before dispatch.
            allowed = (not modes or 'all' in modes
                       or ('birthday' in modes and event['type'] == 'user_birthday')
                       or ('holiday' in modes and event['type'] in ('holiday', 'solar_term')))
            if allowed and db.get_ai_proactive_persona(uid, canonical):
                item = dict(type=event['type'], name=event['name'])
                if item not in plan.setdefault(canonical, []):
                    plan[canonical].append(item)
    return plan


def _deliver(db, uid, cid, day, send_message):
    state = db.get_ai_proactive_greeting(uid, cid, day)
    if not state or state['status'] != 'ready':
        return False
    message = db.get_ai_proactive_message(uid, state)
    if not message:
        db.set_ai_proactive_greeting_status(uid, cid, day, 'cancelled')
        return False
    if send_message(uid, cid, state['message_id'], message, db):
        db.set_ai_proactive_greeting_status(uid, cid, day, 'sent')
        return True
    return False


def _greet_character(db, uid, cid, events, today, send_message, *, event_key=None):
    day = today.isoformat()
    dispatch_key = event_key or day
    state = db.get_ai_proactive_greeting(uid, cid, dispatch_key)
    if state:
        return _deliver(db, uid, cid, dispatch_key, send_message)
    character = db.get_ai_character(cid)
    persona = db.get_ai_proactive_persona(uid, cid)
    clear_ts = db.get_ai_chat_clear_ts(uid, cid)
    cfg = ai_bot_config.resolve_character_config(db, uid, cid)
    provider = cfg.get('provider', '')
    if not cfg.get('providers', {}).get(provider, {}).get('api_key') and provider != 'ollama':
        return False  # No credentials: no request, no consumed daily budget.
    if not db.reserve_ai_proactive_greeting(uid, cid, dispatch_key, events):
        return False
    try:
        history = ai_bot_service._history_for_role(db, uid, cid, cfg)['messages']
        summary = ai_chat_compaction.load(db, uid, cid, history)
        messages = [{'role': row['role'], 'content': ai_bot_service._history_model_text(row)}
                    for row in ai_chat_compaction.uncompressed_rows(history, summary)
                    if row.get('role') in ('user', 'assistant')]
        now = datetime.datetime.now().astimezone()
        # Explicit simulated dates are only used by isolated probes; live uses this clock's date.
        now = now.replace(year=today.year, month=today.month, day=today.day)
        environment = dict(local_time=now.isoformat(timespec='seconds'),
                           timezone=now.tzname(), utc_offset=now.strftime('%z'),
                           weekday=('星期一', '星期二', '星期三', '星期四', '星期五', '星期六', '星期日')[now.weekday()])
        context = get_context_builder().build(uid, character, db=db, history=history, now=now.replace(tzinfo=None))
        task = ('管理员刚经历了这条游戏事件。以角色口吻说一两句简短关心或祝贺，不要认为这是登录问候。'
                if event_key else '管理员今天首次进入游戏，请主动发一条简短私聊问候，结合生日或节气、节日。')
        notification = (
            f'【本轮系统事件通知，仅用于生成，不保存为管理员发言】日期：{day}。'
            f'当前环境：{json.dumps(environment, ensure_ascii=False)}。这是本轮服务端实际时钟，问候早晚与日期以此为准。'
            f'事件：{json.dumps(events, ensure_ascii=False)}。'
            f'{task}'
            '若未列出生日或节日，不要自行编造。称呼与关系遵循实际上下文。'
            '只输出角色说的话，不输出标题、事件通知或系统说明；不要声称发放了道具或邮件。')
        system_prompt = '\n\n'.join(part.strip() for part in (
            cfg.get('system_prefix', ''), persona, context.get('text', ''),
            ai_chat_compaction.prompt_section(summary), notification) if part.strip())
        # Some model adapters require a final user turn. It is an ephemeral event task,
        # never passed to chat_sync and never stored as a fabricated player message.
        messages.append({'role': 'user', 'content': '请根据本轮系统事件通知，主动向管理员打个招呼。'})
        reply = ai_bot_service.call_llm(system_prompt, ai_bot_service.fit_context(system_prompt, messages, cfg), cfg)
        if not isinstance(reply, str) or not reply.strip():
            raise ValueError('Empty proactive greeting')
        eligible = (_event_character(db, uid, events[0]) == cid if event_key else cid in greeting_plan(db, uid, today))
        if not eligible:
            db.set_ai_proactive_greeting_status(uid, cid, dispatch_key, 'cancelled')
            return False
        message_id = db.complete_ai_proactive_greeting(
            uid, cid, dispatch_key, reply.strip(), persona, clear_ts, int(time.time()))
        if not message_id:
            db.set_ai_proactive_greeting_status(uid, cid, dispatch_key, 'cancelled')
            return False
    except Exception as exc:
        db.set_ai_proactive_greeting_status(uid, cid, dispatch_key, 'failed')
        key = cfg.get('providers', {}).get(provider, {}).get('api_key', '')
        logger.warning('主动问候失败 uid=%s cid=%s: %s', uid, cid,
                       ai_bot_service._sanitize_error(str(exc), key))
        return False
    return _deliver(db, uid, cid, dispatch_key, send_message)


def greet_login(uid, db, today=None, send_message=None):
    """One generation per day/role, with same-message recovery on same-day relogin."""
    today = today or datetime.date.today()
    if send_message is None:
        from server_net import push_ai_proactive_message
        send_message = push_ai_proactive_message
    sent = 0
    for cid, events in greeting_plan(db, uid, today).items():
        # Share the ordinary chat lock so one role does not answer conflicting contexts.
        with ai_bot_service._get_chat_lock(uid, cid):
            sent += bool(_greet_character(db, uid, cid, events, today, send_message))
    return sent


def submit_login_greeting(uid, db):
    """Coalesce repeated login events before queuing; bounded queue, no automatic retry loop."""
    day = datetime.date.today()
    key = (id(db), int(uid))
    with _pending_lock:
        if key in _pending or len(_pending) >= 32:
            return None
        _pending.add(key)

    def worker():
        try:
            if datetime.date.today() == day:
                return greet_login(uid, db, today=day)
            return 0
        except Exception:
            logger.exception('主动问候调度失败 uid=%s', uid)
            return 0
        finally:
            with _pending_lock:
                _pending.discard(key)
    try:
        return _executor.submit(worker)
    except Exception:
        with _pending_lock:
            _pending.discard(key)
        raise


def _event_character(db, uid, event):
    extra = _load_user_extra(db, uid)
    if extra.get('ai_proactive_dnd') is True:
        return None
    modes = {}
    settings = extra.get('ai_greeting_settings')
    for raw_id, mode in settings.items() if isinstance(settings, dict) else ():
        if not str(raw_id).isdigit():
            continue
        character = _character(db, int(raw_id))
        if character and isinstance(mode, str):
            modes.setdefault(int(character['char_id']), set()).add(mode)
    translator = AITranslator(db=db)
    candidates = translator.resolve_candidates(uid, db, {'type': 'game_event'})
    if event.get('hero_id'):
        candidates = [event['hero_id'], *candidates]
    for ident in candidates:
        character = _character(db, ident)
        if not character or not character.get('is_active'):
            continue
        cid = int(character['char_id'])
        mode = modes.get(cid, set())
        if 'none' not in mode and (not modes or 'all' in mode) and db.get_ai_proactive_persona(uid, cid):
            return cid
    return None


def _event_bucket(kind):
    return 's_rank_draw' if kind in (Events.DRAW_PERFORM, Events.DRAW_TEN_RESULT) else kind


def _last_event_at(db, uid, bucket, key, now, cooldown):
    last = db.get_system_config(key)
    if last:
        return int(last)
    # Carry over only the matching legacy event, so a recent skin change cannot block a draw.
    legacy_last = int(db.get_system_config(f'ai.proactive.event_last_at.v1:{int(uid)}', '0'))
    if legacy_last and now - legacy_last < cooldown:
        rows = db.query("SELECT json_extract(value_json,'$.events[0].kind') AS event_kind FROM ops_common "
                        "WHERE uid=? AND kind='ai_proactive_chat' AND item_id LIKE ?",
                        (uid, f'event-{legacy_last}:%'))
        if any(_event_bucket(row['event_kind']) == bucket for row in rows):
            return legacy_last
    return 0


def _greet_event(uid, db, event, send_message=None):
    cid = _event_character(db, uid, event)
    if cid is None:
        return False
    cfg = ai_bot_config.resolve_character_config(db, uid, cid)
    provider = cfg.get('provider', '')
    if not cfg.get('providers', {}).get(provider, {}).get('api_key') and provider != 'ollama':
        return False
    if send_message is None:
        from server_net import push_ai_proactive_message
        send_message = push_ai_proactive_message
    lock = ai_bot_service._get_chat_lock(uid, cid)
    if not lock.acquire(blocking=False):
        return False
    try:
        if _event_character(db, uid, event) != cid:
            return False
        now = int(time.time())
        bucket = _event_bucket(event['kind'])
        cooldown = _EVENT_COOLDOWNS.get(bucket, _DEFAULT_EVENT_COOLDOWN)
        key = f'ai.proactive.event_last_at.v2:{int(uid)}:{bucket}'
        with db.transaction():
            last = _last_event_at(db, uid, bucket, key, now, cooldown)
            if last > 0 and now - last < cooldown:
                return False
            db.set_system_config(key, str(now))
        return _greet_character(db, uid, cid, [event], datetime.date.today(), send_message,
                                event_key=f'event-{now}-{bucket}')
    finally:
        lock.release()


def submit_event_greeting(uid, db, event):
    key = ai_event_memory.player_key(db, uid)
    bucket = _event_bucket(event['kind'])
    with _pending_lock:
        existing = _event_pending.get(key)
        if existing is not None:
            if bucket != 'hero_skin':
                existing.setdefault(bucket, event)
            return None
        if len(_event_pending) >= 16:
            return None
        pending = {bucket: event}
        _event_pending[key] = pending

    def worker():
        sent = False
        try:
            while True:
                with _pending_lock:
                    if not pending:
                        _event_pending.pop(key, None)
                        return sent
                    next_bucket, next_event = next(iter(pending.items()))
                try:
                    sent = _greet_event(uid, db, next_event) or sent
                except Exception:
                    logger.exception('游戏事件主动私聊失败 uid=%s', uid)
                finally:
                    with _pending_lock:
                        pending.pop(next_bucket, None)
        finally:
            with _pending_lock:
                if _event_pending.get(key) is pending:
                    _event_pending.pop(key)

    try:
        return _executor.submit(worker)
    except Exception:
        with _pending_lock:
            _event_pending.pop(key, None)
        raise


@bus.subscribe(Events.GAME_LOGIN_READY)
def on_login_ready(ctx, uid, **kwargs):
    return submit_login_greeting(uid, ctx.db)
