"""Shared chapter archive mapping for capture conversion and save repair."""

from account_db import savepoint_transaction
from codec import decode
from login import CAPTURE_STAGE_ARCHIVES_KEY
from skuld_service import CFG, archive_ids as unlocked_skuld_archives


def capture_archive_ids(frames, cmd):
    ids = set()
    for frame in frames:
        if frame['cmd'] != cmd:
            continue
        values = decode(frame['payload'], f'sc_{cmd}').get('plot_list', ())
        if not isinstance(values, (list, tuple)) or any(
                type(value) is not int or not 0 < value <= 0xffffffff for value in values):
            raise ValueError(f'sc_{cmd} 包含无效的档案 ID')
        ids.update(values)
    return ids


def restore_stage_archives(db, uid, frames, stream_sha256, *, imported_skuld=False):
    if db.path != ':memory:':
        raise ValueError('只能在内存存档副本中恢复档案')
    if sum(frame['cmd'] == 24043 for frame in frames) != 1:
        raise ValueError('原始登录须包含唯一的 sc_24043 全量快照')

    unread = capture_archive_ids(frames, 24045)
    unlocked = capture_archive_ids(frames, 24043) | unread
    # The regular login derives Skuld archives from the target save's nodes.
    native = {int(key) for key in CFG['archives']}
    archive_ids = unlocked - native
    derived = (unlocked & native) & set(unlocked_skuld_archives(db, uid)) if imported_skuld else set()
    with savepoint_transaction(db):
        db.executemany(
            'INSERT INTO stage_archive_collect(uid,archive_id,view_flag) VALUES(?,?,?) '
            'ON CONFLICT(uid,archive_id) DO NOTHING',
            [(uid, archive_id, int(archive_id not in unread)) for archive_id in sorted(archive_ids | derived)],
        )
        db.set_system_config(CAPTURE_STAGE_ARCHIVES_KEY, stream_sha256)
    return dict(captured_unlocked=len(archive_ids), captured_unread=len(archive_ids & unread),
                node_managed_in_capture=len(unlocked & native), node_managed_restored=len(derived))
