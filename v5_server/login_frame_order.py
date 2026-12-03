"""Place login snapshots without using the completion packet as a slot."""

from typing import NamedTuple

from transport import pack_down


class LoginSnapshot(NamedTuple):
    """A live, already encoded payload in the same slot shape as a template row."""

    seq: int
    cmd: int
    header: bytes
    encoded: bytes
    dynamic: int = 0
    payload_json: None = None

    @classmethod
    def generated(cls, cmd, payload):
        return cls(0, cmd, pack_down(cmd), payload)


# Neighbors from the recorded login sequence for templates missing a slot.
# V5-only frames sit beside the state they extend (24029 and 83017).
LOGIN_SLOT_ORDER = (
    23015, 10503, 23009, 12099, 10600, 40035,
    12009, 12001, 12119, 12011, 12111, 12019, 40021, 40033, 40023,
    56001, 12089, 12029, 12039, 12045, 12097, 28837, 40031,
    17009, 15009, 13009, 14009, 73005, 73007, 24009, 24029, 24043, 24045, 24061,
    25009, 42001, 47001, 47003, 20007, 20009, 30001, 30099, 32009, 32011,
    16015, 28001, 28019, 41001, 46011, 48001, 48003, 49023, 49001,
    50001, 51001, 34021, 53001, 34023, 34101, 34031, 52001, 52021,
    52025, 11001, 24051, 89201, 89011, 86035, 86037, 88029, 83021, 45201, 83020,
    83026, 88315, 83016, 83017, 79601, 68171, 60201, 89013,
    68151, 68185, 68161, 68181, 89801, 68155, 59011, 58001, 12023, 21001,
    63005, 55001, 11003, 18001, 67001, 73001,
    58189, 85035, 85105, 75017, 28801, 60105, 91001, 62019, 19029, 19039,
)


def insert_login_rows(frames, anchor, rows, *, after=None):
    """Use a neighboring business slot while preserving existing row order."""
    if not rows:
        return
    positions = {row[1]: index for index, row in enumerate(frames)}
    if anchor not in LOGIN_SLOT_ORDER:
        if after not in positions:
            raise ValueError(f"sc_{anchor} 缺少可用的登录排帧锚点")
        index = positions[after] + 1
        frames[index:index] = rows
        return
    slot = LOGIN_SLOT_ORDER.index(anchor)
    for command in reversed(LOGIN_SLOT_ORDER[:slot]):
        if command in positions:
            index = positions[command] + 1
            break
    else:
        index = next((positions[cmd] for cmd in LOGIN_SLOT_ORDER[slot + 1:] if cmd in positions), 0)
    index = max(index, positions.get(after, -1) + 1)
    frames[index:index] = rows


def replace_login_group(frames, owned_commands, anchor, rows, *, template_commands=None, after=None):
    """Replace an owned group at an existing template slot, or its business anchor."""
    template_commands = owned_commands if template_commands is None else template_commands
    result = []
    position = None
    prerequisite = max((i for i, row in enumerate(frames) if row[1] == after), default=-1)
    for index, row in enumerate(frames):
        if row[1] in owned_commands:
            if position is None and index > prerequisite and row[1] in template_commands:
                position = len(result)
        else:
            result.append(row)
    if position is None:
        insert_login_rows(result, anchor, rows, after=after)
    else:
        result[position:position] = rows
    return result
