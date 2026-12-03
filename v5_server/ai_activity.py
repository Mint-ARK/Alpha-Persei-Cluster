"""Attach persisted game actions to user-visible AI messages."""

import json


def mail_record(record):
    return {name: record[name] for name in ("mail_id", "title", "content", "attachments", "sent_at") if name in record}


def decorate_history(db, uid, messages):
    assistant = {(int(message["char_id"]), int(message["id"])): message for message in messages
                 if message.get("role") == "assistant"}
    if not assistant:
        return
    ids = json.dumps(sorted({msg_id for _, msg_id in assistant}))
    rows = db.query(
        "SELECT kind,value_json FROM ops_common WHERE uid=? AND ("
        "(kind='ai_chat_mail' AND (json_extract(value_json,'$.reply_msg_id') IN (SELECT value FROM json_each(?)) "
        "OR json_extract(value_json,'$.reply_memory_id') IN (SELECT value FROM json_each(?)))) OR "
        "(kind='ai_proactive_chat' AND item_id LIKE 'event-%' AND "
        "(json_extract(value_json,'$.message_id') IN (SELECT value FROM json_each(?)) "
        "OR json_extract(value_json,'$.memory_id') IN (SELECT value FROM json_each(?)))))",
        (uid, ids, ids, ids, ids),
    )
    for row in rows:
        state = json.loads(row["value_json"])
        is_mail = row["kind"] == "ai_chat_mail"
        keys = ("reply_msg_id", "reply_memory_id") if is_mail else ("message_id", "memory_id")
        for msg_id in dict.fromkeys(state.get(key) for key in keys):
            message = assistant.get((state.get("char_id"), msg_id))
            if not message:
                continue
            if is_mail:
                message.setdefault("mail_records", []).append(mail_record(state))
            else:
                event = (state.get("events") or [{}])[0]
                message.update(proactive_reason=event.get("name"), event_type=event.get("kind"),
                               proactive_message_id=state.get("message_id"))


def activity(db, uid):
    conversations = db.query("SELECT char_id,MAX(timestamp) AS last_time FROM ai_chat_memory "
                             "WHERE uid=? GROUP BY char_id", (uid,))
    by_character = {row["char_id"]: {**row, "proactive_unread": 0, "latest_proactive_msg_id": 0} for row in conversations}
    events = db.query(
        "SELECT f.sender_uid AS char_id,MAX(f.timestamp) AS last_time,MAX(f.msg_id) AS latest_proactive_msg_id,"
        "SUM(CASE WHEN COALESCE(json_extract(o.value_json,'$.panel_read'),0)=0 THEN 1 ELSE 0 END) AS proactive_unread "
        "FROM ops_common o JOIN friend_chat f ON f.uid=o.uid AND f.msg_id=json_extract(o.value_json,'$.message_id') "
        "WHERE o.uid=? AND o.kind='ai_proactive_chat' AND o.item_id LIKE 'event-%' "
        "AND json_extract(o.value_json,'$.status') IN ('ready','sent') GROUP BY f.sender_uid", (uid,),
    )
    for row in events:
        char_id = row["char_id"]
        last_time = max(row["last_time"], by_character.get(char_id, {}).get("last_time", 0))
        by_character[char_id] = {**row, "last_time": last_time}
    return {"characters": sorted(by_character.values(), key=lambda row: (-row["last_time"], row["char_id"])),
            "proactive_unread": sum(row["proactive_unread"] for row in by_character.values())}


def mark_activity_read(db, uid, char_id, through_msg_id):
    changed = db.execute(
        "UPDATE ops_common SET value_json=json_set(value_json,'$.panel_read',1) "
        "WHERE uid=? AND kind='ai_proactive_chat' AND item_id LIKE 'event-%' "
        "AND json_extract(value_json,'$.char_id')=? AND json_extract(value_json,'$.message_id')<=? "
        "AND json_extract(value_json,'$.status') IN ('ready','sent') "
        "AND COALESCE(json_extract(value_json,'$.panel_read'),0)=0", (uid, char_id, through_msg_id),
    )
    return max(0, changed.rowcount)
