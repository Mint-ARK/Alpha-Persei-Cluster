"""Capture one routed login and create a new V5 save at the login marker."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from ipaddress import IPv4Address
import json
from pathlib import Path
import sqlite3
import time

from record_login import record_connection
import save_generator


def import_capture(capture, destination, master, requested_uid):
    from tools.convert_login_capture import convert_capture

    with save_generator._creation_lock(save_generator.SLOTS):
        if destination.exists():
            raise FileExistsError(f"存档已存在：{destination}")
        occupied = save_generator.used_uids(save_generator.SLOTS)
        uid = save_generator.allocate_uid(occupied) if requested_uid is None else requested_uid
        if uid in occupied:
            raise ValueError("此 UID 已被本地存档使用，请换一个 UID")
        return convert_capture(capture, master, uid, destination)


def _convert_saved_capture(capture, destination, master, uid, *, with_backhome=False, report_file=None,
                           backhome_file=None, source_uid=None, passive=False, from_file=False):
    if from_file:
        print("开始转档，正在读取已有抓包文件。", flush=True)
    else:
        print("已收到后宅详情 58003，开始合并转档。" if with_backhome else "已收到登录结束帧 10201，开始转档。", flush=True)
    try:
        if uid is None and source_uid is None:
            raise ValueError("未能确认抓包玩家的原 UID，请指定本地 UID 后重新转档")
        local_uid = save_generator.validate_uid(source_uid if uid is None else uid)
        report = import_capture(capture, destination, master, local_uid)
    except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
        print(f"转档失败：{exc}\n登录抓包已保留：{capture}", flush=True)
        return 1
    report_line = ""
    if report_file is not None:
        try:
            report_file.parent.mkdir(parents=True, exist_ok=True)
            with report_file.open("x", encoding="utf-8") as stream:
                json.dump(report, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
            report_line = f"报告：{report_file}\n"
        except OSError as exc:
            print(f"存档已生成，报告写入失败：{exc}", flush=True)
    backhome_line = f"后宅抓包：{backhome_file}\n" if backhome_file is not None else ""
    print(f"存档已生成：{report['output']}（UID {report['uid']}）\n"
          f"{report_line}"
          f"抓包：{capture}\n"
          f"{backhome_line}"
          f"备份：{report['backup']}\n"
          "正常启动 V5 并刷新区服列表后可选择新档。"
          + ("" if passive else "现在可以按 Ctrl+C 结束中转。"),
          flush=True)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="main.py capture",
        description="采集一次官服游戏 TCP 登录并转档。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "自动 TCP（Windows 管理员终端）\n"
            "  python main.py capture --auto-tcp --with-backhome\n"
            "手动中转（客户端需连接本机中转地址）\n"
            "  python main.py capture <上游地址> <上游端口> --listen-port 18105\n"
            "导入已有抓包\n"
            "  python main.py capture --import-file <文件.bin> --uid <本地UID>"
        ),
    )
    parser.add_argument("upstream_host", nargs="?", help="手动中转的官服游戏 TCP 上游地址")
    parser.add_argument("upstream_port", nargs="?", type=int, help="手动中转的官服游戏 TCP 上游端口")
    parser.add_argument("--auto-tcp", action="store_true",
                        help="以 Windows 自带能力自动识别本机 PC 客户端游戏 TCP，需要管理员权限")
    parser.add_argument("--listen-host", type=IPv4Address, default=IPv4Address("127.0.0.1"),
                        help="手动中转监听的 IPv4 地址，默认 127.0.0.1")
    parser.add_argument("--listen-port", type=int, default=18105, help="手动中转监听端口，默认 18105")
    parser.add_argument("--name", help="新存档名，省略时按启动时间命名")
    parser.add_argument("--uid", type=save_generator.validate_uid,
                        help="新档的本地 UID，默认沿用抓到的官服 UID。UID 已占用时停止转档")
    parser.add_argument("--master", type=Path, help="只读参考库，优先使用现有干净模板，缺少模板时使用 account.db")
    parser.add_argument("--capture-file", type=Path, help="尚未使用的 .bin 路径，默认保存在 V5 的 logs/captures 目录")
    parser.add_argument("--with-backhome", action="store_true",
                        help="保存登录快照后，保持同一连接进入自己的后宅，再合并转档")
    parser.add_argument("--import-file", type=Path,
                        help="导入已有 .bin 或 .backhome.bin 文件，需指定本地 UID")
    args = parser.parse_args(argv)
    if args.import_file is not None:
        if (args.auto_tcp or args.upstream_host is not None or args.upstream_port is not None
                or args.capture_file is not None or args.with_backhome):
            parser.error("导入已有文件时无需设置实时采集参数")
        if args.uid is None:
            parser.error("导入已有文件需要使用 --uid 指定本地 UID")
    elif args.auto_tcp:
        if args.upstream_host is not None or args.upstream_port is not None:
            parser.error("自动 TCP 模式无需提供上游地址或端口")
    else:
        if not args.upstream_host or args.upstream_port is None:
            parser.error("手动中转需要提供官服上游地址和端口，或使用 --auto-tcp")
        if not (1 <= args.listen_port <= 65535 and 1 <= args.upstream_port <= 65535):
            parser.error("端口须在 1–65535 之间")
        if args.listen_host.is_unspecified or args.listen_host.is_multicast:
            parser.error("请指定一个本机 IPv4 地址")
    try:
        name = save_generator.save_filename(args.name or time.strftime("导入存档_%Y%m%d_%H%M%S"))
    except ValueError as exc:
        parser.error(str(exc))
    if name.startswith(("_", ".")) or name.lower().startswith("test_") or "_bak_" in name.lower() or "_backup_" in name.lower():
        parser.error("请使用可在区服列表显示的存档名")
    destination = save_generator.SLOTS / name
    capture_dir = save_generator.SLOTS / "logs" / "captures"
    capture = (args.capture_file or capture_dir / Path(name).with_suffix(".bin")).resolve()
    backhome_capture = capture.with_name(f"{capture.stem}.backhome.bin") if args.with_backhome else None
    report_file = capture.with_suffix(".report.json")
    template = save_generator.SERVER / "saves" / "templates" / "new_player_template.golden.db"
    master = (args.master or (template if template.is_file() else save_generator.SERVER / "account.db")).resolve()
    if not master.is_file():
        parser.error(f"参考库不存在：{master}")
    if args.import_file is not None:
        source = args.import_file.resolve()
        if source.suffix.lower() != ".bin" or not source.is_file():
            parser.error("请选择存在的 .bin 或 .backhome.bin 文件")
        report_file = capture_dir / Path(name).with_suffix(".report.json")
        if destination.exists() or report_file.exists():
            parser.error("存档或转档报告已存在，请换一个存档名")
        return _convert_saved_capture(source, destination, master, args.uid, report_file=report_file,
                                      passive=True, from_file=True)
    if (destination.exists() or capture.exists() or capture.suffix.lower() != ".bin"
            or report_file.exists()
            or (backhome_capture is not None and backhome_capture.exists())):
        parser.error("请选择尚未使用的存档名和 .bin 路径")

    try:
        capture.parent.mkdir(parents=True, exist_ok=True)
        if args.auto_tcp:
            from windows_login_capture import capture_windows_login

            saved, source_uid = capture_windows_login(capture, backhome_capture)
            return _convert_saved_capture(saved, destination, master, args.uid,
                                          with_backhome=args.with_backhome, report_file=report_file,
                                          backhome_file=backhome_capture, source_uid=source_uid, passive=True)
        print("请让客户端的游戏 TCP 连接经过下面的本机地址，然后正常登录。"
              + ("收到 10201 后保存账号快照，请等提示后进入后宅。" if args.with_backhome
                 else "收到 10201 后自动保存和转档。"),
              flush=True)
        with ThreadPoolExecutor(max_workers=1) as worker:
            conversion = None

            def start_conversion(saved, source_uid):
                nonlocal conversion
                conversion = worker.submit(_convert_saved_capture, saved, destination, master, args.uid,
                                           with_backhome=args.with_backhome, report_file=report_file,
                                           backhome_file=backhome_capture, source_uid=source_uid)

            record_connection(args.upstream_host, args.upstream_port, capture,
                              listen_host=str(args.listen_host), listen_port=args.listen_port,
                              on_saved=start_conversion, backhome_output=backhome_capture)
            return conversion.result()
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError) as exc:
        stage = "自动采集结束" if args.auto_tcp else "登录中转结束"
        parser.exit(1, f"{stage}：{exc}\n")
