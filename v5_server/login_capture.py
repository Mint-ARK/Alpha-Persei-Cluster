"""Inspect archived V3 login data with the V5 transport layer."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from transport import FrameParser, unpack_down


LOGIN_START_COMMAND = 10200
LOGIN_END_COMMAND = 10201
BACKHOME_DETAIL_REQUEST = 58002
BACKHOME_DETAIL_COMMAND = 58003
READ_CHUNK_BYTES = 64 * 1024


def parse_login_stream(raw, *, allow_backhome=False):
    """Read one login, optionally followed by its BackHome detail frame."""
    parser = FrameParser("down")
    frames = []
    for offset in range(0, len(raw), READ_CHUNK_BYTES):
        for frame in parser.feed(raw[offset:offset + READ_CHUNK_BYTES]):
            try:
                decoded = unpack_down(frame)
            except ValueError as exc:
                raise ValueError(f"第 {len(frames) + 1} 帧无效：{exc}") from exc
            if frame[2] == 1 and not decoded["compressed"]:
                raise ValueError(f"第 {len(frames) + 1} 帧的压缩负载无效")
            frames.append(decoded)

    if parser.buf:
        raise ValueError(f"文件末尾有 {len(parser.buf)} 个字节未组成完整帧")
    end_positions = [index for index, frame in enumerate(frames)
                     if frame["cmd"] == LOGIN_END_COMMAND]
    login_only = len(frames) >= 2 and end_positions == [len(frames) - 1]
    with_backhome = (allow_backhome and len(frames) >= 3 and end_positions == [len(frames) - 2]
                     and frames[-1]["cmd"] == BACKHOME_DETAIL_COMMAND)
    if not (login_only or with_backhome):
        if allow_backhome:
            raise ValueError("需要一段完整的登录下行帧流，末尾为 10201 或 10201 紧接 58003")
        raise ValueError("需要一段完整的登录下行帧流，且 10201 只在最后出现一次")
    return frames


def decode_backhome_detail(payload):
    from codec import decode

    detail = decode(payload, "sc_58003")
    if detail.get("result") != 0 or detail.get("_errors"):
        raise ValueError("后宅详情 58003 未成功或内容不完整")
    return detail


def read_login_capture(path, *, allow_backhome=False):
    """Read raw .bin bytes or the original archive object with a hex field."""
    data = path.read_bytes()
    if path.suffix.lower() == ".json":
        archive = json.loads(data)
        if not isinstance(archive, dict) or not isinstance(archive.get("hex"), str):
            raise ValueError("旧版 JSON 归档必须包含字符串类型的 hex 字段")
        data = bytes.fromhex(archive["hex"])
    return data, parse_login_stream(data, allow_backhome=allow_backhome)


def main(argv=None):
    parser = argparse.ArgumentParser(description="只读检查 V3 登录下行二进制或旧版 JSON 归档")
    parser.add_argument("capture", type=Path, help="以 10201 结束的 .bin 或含 hex 字段的 .json")
    parser.add_argument("--with-backhome", action="store_true", help="同时检查末尾追加后宅详情的归档")
    args = parser.parse_args(argv)
    try:
        raw, frames = read_login_capture(args.capture, allow_backhome=args.with_backhome)
        if frames[-1]["cmd"] == BACKHOME_DETAIL_COMMAND:
            decode_backhome_detail(frames[-1]["payload"])
    except (OSError, ValueError) as exc:
        parser.exit(1, f"登录归档无效：{exc}\n")

    print(json.dumps({
        "stream_bytes": len(raw),
        "stream_sha256": hashlib.sha256(raw).hexdigest(),
        "frames": len(frames),
        "compressed_frames": sum(frame["compressed"] for frame in frames),
        "end_command": frames[-1]["cmd"],
        "command_counts": dict(Counter(frame["cmd"] for frame in frames)),
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
