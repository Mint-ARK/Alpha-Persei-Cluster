"""Slot and dependency rules for the template-independent login pilot."""

from dataclasses import dataclass
from typing import NamedTuple

from codec import decode
from enchantment_challenge import valid_groups
from generator import login_completion_payload
from transport import LOGIN_PLAINTEXT_COMMANDS, pack_down


class FrameKey(NamedTuple):
    cmd: int
    instance: int | None = None


@dataclass(frozen=True, slots=True)
class PlannedFrame:
    key: FrameKey
    payload: bytes
    source: str

    def pack(self):
        cmd = self.key.cmd
        return pack_down(cmd, self.payload, compress=cmd not in LOGIN_PLAINTEXT_COMMANDS,
                         force=cmd in FORCE_ZLIB)


@dataclass(frozen=True, slots=True)
class LoginContext:
    db: object
    uid: int
    res_version: str
    now_ts: int
    suppressed: frozenset[int]

    def allows(self, cmd):
        return cmd not in self.suppressed


# Projected from the verified login flow. The resource families must retain
# their individual positions even if one of their payloads is empty.
PILOT_SLOTS = (
    FrameKey(23015), FrameKey(10503), FrameKey(23009), FrameKey(12099), FrameKey(10600), FrameKey(40035), FrameKey(12009),
    FrameKey(12001), FrameKey(12119), FrameKey(12011), FrameKey(12111), FrameKey(12019),
    FrameKey(40021), FrameKey(40033), FrameKey(40023), FrameKey(56001), FrameKey(12089),
    FrameKey(12029), FrameKey(12039), FrameKey(12045), FrameKey(12097),
    FrameKey(28837), FrameKey(12123), FrameKey(40031), FrameKey(12033),
    FrameKey(17009), FrameKey(15009), FrameKey(15007), FrameKey(13009), FrameKey(13057), FrameKey(14009),
    FrameKey(73005), FrameKey(73007), FrameKey(24009), FrameKey(24029),
    FrameKey(24017), FrameKey(24019), FrameKey(24043), FrameKey(24045), FrameKey(24061),
    FrameKey(25009, 201), FrameKey(42001), FrameKey(25009, 203),
    FrameKey(43001), FrameKey(25009, 202),
    FrameKey(47001), FrameKey(47003), FrameKey(20007), FrameKey(20009),
    FrameKey(30001), FrameKey(30017), FrameKey(30099), FrameKey(32009), FrameKey(32011), FrameKey(16015),
    FrameKey(28001), FrameKey(28019), FrameKey(41001), FrameKey(46011),
    FrameKey(48001), FrameKey(48003), FrameKey(49023), FrameKey(49001),
    FrameKey(50001), FrameKey(51001),
    FrameKey(34007), FrameKey(34021), FrameKey(53001),
    FrameKey(34023), FrameKey(34101), FrameKey(34031),
    FrameKey(52001), FrameKey(52021), FrameKey(52025),
    FrameKey(11001), FrameKey(64077), FrameKey(76151), FrameKey(44021), FrameKey(44023), FrameKey(24051),
    FrameKey(89201), FrameKey(89101), FrameKey(89109), FrameKey(89125),
    FrameKey(89207), FrameKey(89421),
    FrameKey(11035), FrameKey(58173), FrameKey(11097), FrameKey(83124), FrameKey(83401), FrameKey(89011),
    FrameKey(86035), FrameKey(86037), FrameKey(75009), FrameKey(88305), FrameKey(88029),
    FrameKey(83021), FrameKey(35011), FrameKey(45201), FrameKey(45001), FrameKey(45101),
    FrameKey(83020), FrameKey(89701), FrameKey(89401),
    FrameKey(11013), FrameKey(11071, 3941101), FrameKey(11015), FrameKey(83026),
    FrameKey(88315), FrameKey(88211), FrameKey(88221), FrameKey(88001), FrameKey(88013), FrameKey(88019),
    FrameKey(88217), FrameKey(88023), FrameKey(88015), FrameKey(88027),
    FrameKey(89601), FrameKey(11071), FrameKey(83016), FrameKey(83017), FrameKey(64031, 9), FrameKey(84331),
    FrameKey(79601), FrameKey(44019), FrameKey(44007), FrameKey(44009),
    FrameKey(68171), FrameKey(60201, 323801), FrameKey(89013), FrameKey(89801),
    FrameKey(68151, 4322202), FrameKey(68185, 4342402), FrameKey(88309),
    FrameKey(68161, 4322301), FrameKey(68161), FrameKey(68181), FrameKey(60201, 3639701), FrameKey(64031),
    FrameKey(68151, 4322201), FrameKey(68151), FrameKey(68185, 4342401), FrameKey(68185), FrameKey(68155),
    FrameKey(59011),
    FrameKey(58001), FrameKey(58063), FrameKey(12023), FrameKey(21001), FrameKey(63005), FrameKey(55001),
    FrameKey(11003), FrameKey(18001), FrameKey(18005), FrameKey(67001),
    FrameKey(73001), FrameKey(80115), FrameKey(17021), FrameKey(81001), FrameKey(61047),
    FrameKey(58169), FrameKey(58191), FrameKey(58189), FrameKey(85035),
    FrameKey(85101), FrameKey(85105), FrameKey(58195), FrameKey(58203), FrameKey(75017),
    FrameKey(28801), FrameKey(60105), FrameKey(60107), FrameKey(62019), FrameKey(62011), FrameKey(62015),
    FrameKey(89021), FrameKey(17027), FrameKey(17033),
    FrameKey(14201), FrameKey(14501), FrameKey(14503), FrameKey(90051), FrameKey(91001), FrameKey(19029),
)
# Original template headers mark these full snapshots compressed even below 10 KiB.
FORCE_ZLIB = frozenset((46011, 52001))
SLOT_INDEX = {key: index for index, key in enumerate(PILOT_SLOTS)}
ACTIVITY_INSTANCES = frozenset((11035, 11071, 11097, 64031, 64077, 68151, 68161, 68185, 76151, 83401))
OPTIONAL_SLOTS = ACTIVITY_INSTANCES | {
    11003, 17027, 18005, 24045, 60201, 88029, 88211, 88221, 88001, 88013, 88019, 88217, 88023, 88015, 88027,
    59011, 62011, 62015, 68155, 89013, 89109, 89801,
}
DEPENDENCIES = {
    23009: (23015,),
    24009: (56001,),
    24017: (24009,),
    24045: (24043,),
    25009: (23009, 24009),
    47001: (56001,),
    20009: (20007,),
    16015: (10600,),
    28001: (56001, 24009),
    41001: (56001, 24009),
    48003: (48001,),
    49001: (56001, 24009, 49023),
    34031: (28001,),
    11001: (24009, 28001),
    11035: (11001,),
    11015: (11001,),
    11071: (11001,),
    11097: (11001,),
    83401: (11001,),
    64031: (11001,),
    64077: (11001,),
    76151: (11001,),
    68151: (20007, 20009, 11001),
    68155: (20007, 20009, 11001),
    68161: (20007, 20009, 11001),
    68185: (20007, 20009, 11001),
    89101: (89201,),
    89109: (89101,),
    89125: (89101,),
    45001: (45201,),
    45101: (45201,),
    55001: (24009,),
    18005: (18001,),
    44009: (44019, 44007),
    44023: (44021,),
    89013: (11001,),
    89801: (11001,),
    FrameKey(60201, 323801): (68171,),
    FrameKey(60201, 3639701): (68181,),
    83017: (83016,),
    58001: (14009,),
    58063: (58001,),
    58169: (58001,),
    88013: (88001,),
    88019: (88001,),
    88217: (88001,),
    88023: (88001,),
    88015: (88001,),
    88027: (88001,),
}


@dataclass(frozen=True, slots=True)
class LoginPilotPlan:
    """An offline slice of login. Missing sources prevent a completion frame."""

    frames: tuple[PlannedFrame, ...]
    missing_required: tuple[FrameKey, ...]


class MissingLoginFrames(ValueError):
    def __init__(self, keys):
        self.keys = tuple(keys)
        super().__init__("必需登录帧缺少数据源 " + ", ".join(
            str(cmd) if instance is None else f"{cmd}/{instance}"
            for cmd, instance in self.keys
        ))


def assemble_login_plan(context, candidates, *, preview=False):
    """Validate and sort materialized frames without accessing the account DB."""
    frames = {}
    ranks = {}
    for frame in candidates:
        key = frame.key
        slot = key
        if key.cmd in ACTIVITY_INSTANCES:
            if type(key.instance) is not int or key.instance <= 0:
                raise ValueError(f"活动登录帧 {key.cmd} 缺少活动 ID")
            if key not in SLOT_INDEX:
                slot = FrameKey(key.cmd)
        if slot not in SLOT_INDEX:
            raise ValueError(f"未登记登录槽位 {key}")
        if key in frames:
            raise ValueError(f"重复登录帧 {key} 来自 {frames[key].source} 和 {frame.source}")
        if not context.allows(key.cmd) or not isinstance(frame.payload, bytes):
            raise ValueError(f"无效登录帧 {key} 来自 {frame.source}")
        if key.cmd == 42001:
            groups = decode(frame.payload, "sc_42001").get("enchantment_battle_list", ())
            if not valid_groups(groups):
                raise ValueError("sc_42001 必须包含三个有效的联合特勤关卡组")
        frames[key] = frame
        ranks[key] = SLOT_INDEX[slot]

    missing = tuple(key for key in PILOT_SLOTS if key.cmd not in OPTIONAL_SLOTS
                    and context.allows(key.cmd) and key not in frames)
    if missing and not preview:
        raise MissingLoginFrames(missing)

    ordered = sorted(frames, key=ranks.__getitem__)
    seen = set()
    for key in ordered:
        for parent in DEPENDENCIES.get(key, DEPENDENCIES.get(key.cmd, ())):
            if parent not in seen:
                raise ValueError(f"登录帧 {key} 前缺少 {parent}")
        seen.add(key.cmd)

    result = tuple(frames[key] for key in ordered)
    if not missing:
        if 23009 not in seen:
            raise ValueError("登录完成帧前缺少 23009")
        result += (PlannedFrame(FrameKey(10201), login_completion_payload(context.now_ts), "login"),)
    return LoginPilotPlan(result, missing)
