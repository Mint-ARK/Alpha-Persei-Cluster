"""Read one local Windows game connection with Windows capture facilities."""

from contextlib import contextmanager, ExitStack
from dataclasses import dataclass, field
import ctypes
import json
import os
from pathlib import PureWindowsPath
import select
import socket
import struct
import subprocess
import time

from record_login import LoginRecorder
from windows_packet_monitor import (
    PACKET_ETHERNET, PACKET_IP, PACKET_WIFI, PacketMonitorUnavailable, open_packet_monitor,
)


MASK = (1 << 32) - 1
HALF_WINDOW = 1 << 31
TCP_ROW = struct.Struct("<6I")
MAX_PENDING_BYTES = 2 * 1024 * 1024
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LLC_SNAP = b"\xaa\xaa\x03\x00\x00\x00"


class WindowsGameConnections:
    """Attribute the exact IPv4 TCP four-tuple to the local game process."""

    def __init__(self):
        from ctypes import wintypes

        self.table_api = ctypes.WinDLL("iphlpapi").GetExtendedTcpTable
        self.table_api.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), wintypes.BOOL,
                                   ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32)
        self.table_api.restype = ctypes.c_uint32
        kernel = ctypes.WinDLL("kernel32")
        self.open_process = kernel.OpenProcess
        self.open_process.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        self.open_process.restype = wintypes.HANDLE
        self.query_image = kernel.QueryFullProcessImageNameW
        self.query_image.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                     ctypes.POINTER(wintypes.DWORD))
        self.query_image.restype = wintypes.BOOL
        self.close_handle = kernel.CloseHandle
        self.close_handle.argtypes = (wintypes.HANDLE,)
        self.close_handle.restype = wintypes.BOOL
        self.next_refresh = 0.0
        self.sockets = {}
        self.images = {}

    def _refresh(self):
        # The table can grow between the size query and the actual read.
        size = ctypes.c_uint32(65536)
        for _ in range(4):
            buffer = ctypes.create_string_buffer(size.value)
            result = self.table_api(buffer, ctypes.byref(size), False, socket.AF_INET, 5, 0)
            if result == 0:
                break
            if result != 122:
                raise OSError(f"读取 Windows TCP 连接表失败（{result}）")
        else:
            raise OSError("Windows TCP 连接表正在变动，请重试")
        count = struct.unpack_from("<I", buffer)[0]
        rows = memoryview(buffer).cast("B")[4:4 + count * TCP_ROW.size]
        sockets = {}
        for state, local, lport, remote, rport, pid in TCP_ROW.iter_unpack(rows):
            if state in (1, 2) or not remote or not pid:
                continue
            key = (socket.inet_ntoa(struct.pack("<I", local)), socket.ntohs(lport & 0xffff),
                   socket.inet_ntoa(struct.pack("<I", remote)), socket.ntohs(rport & 0xffff))
            sockets[key] = pid
        self.sockets = sockets
        self.images.clear()
        self.next_refresh = time.monotonic() + 0.05

    def owns(self, endpoints):
        if time.monotonic() >= self.next_refresh:
            self._refresh()
        pid = self.sockets.get(endpoints)
        if pid is None:
            return None
        if pid not in self.images:
            handle = self.open_process(0x1000, False, pid)
            is_game = False
            if handle:
                try:
                    name = ctypes.create_unicode_buffer(32768)
                    from ctypes import wintypes
                    size = wintypes.DWORD(len(name))
                    if self.query_image(handle, 0, name, ctypes.byref(size)):
                        is_game = PureWindowsPath(name.value).name.casefold() == "aethergazer.exe"
                finally:
                    self.close_handle(handle)
            self.images[pid] = is_game
        return self.images[pid]


@dataclass
class TcpBytes:
    cursor: int | None = None
    waiting: dict[int, bytes] = field(default_factory=dict)

    def push(self, sequence, syn, body):
        if syn:
            sequence = (sequence + 1) & MASK
            if self.cursor is None:
                self.cursor = sequence
        if self.cursor is None or not body:
            return b""
        offset = ((sequence - self.cursor + HALF_WINDOW) & MASK) - HALF_WINDOW
        start = self.cursor + offset
        if start + len(body) <= self.cursor:
            return b""
        if len(body) > len(self.waiting.get(start, b"")):
            self.waiting[start] = body
        contiguous = bytearray()
        for key in sorted(self.waiting):
            if key > self.cursor:
                break
            payload = self.waiting.pop(key)
            if key + len(payload) > self.cursor:
                contiguous.extend(payload[self.cursor - key:])
                self.cursor = key + len(payload)
        if sum(map(len, self.waiting.values())) > MAX_PENDING_BYTES:
            raise ValueError("游戏 TCP 存在无法重组的缺段")
        return bytes(contiguous)


@dataclass
class GameStream:
    endpoints: tuple
    recorder: LoginRecorder
    upload: TcpBytes = field(default_factory=TcpBytes)
    download: TcpBytes = field(default_factory=TcpBytes)


@dataclass(frozen=True)
class TcpPacket:
    endpoints: tuple
    sequence: int
    flags: int
    payload: bytes


def wifi_ethertype_offset(raw):
    """Locate the EtherType in the LLC/SNAP header of a single 802.11 data frame."""
    if len(raw) < 24 or raw[0] & 0x4f != 0x08:
        return None
    if raw[1] & 0x04 or raw[22] & 0x0f:  # More fragments or a nonzero fragment number.
        return None
    start = 24
    if raw[1] & 0x03 == 0x03:  # Both To DS and From DS: an extra MAC address.
        start += 6
    if raw[0] & 0x80:  # QoS control, optionally followed by HT control.
        if len(raw) < start + 2 or raw[start] & 0x80:  # A-MSDU uses subframe headers.
            return None
        start += 2
        if raw[1] & 0x80:
            start += 4
    if raw[start:start + len(LLC_SNAP)] != LLC_SNAP:
        return None
    return start + len(LLC_SNAP)


def decode_ipv4_tcp(packet_type, raw):
    """Decode complete IPv4 TCP segments from Ethernet, Wi-Fi, or IP."""
    if packet_type == PACKET_IP:
        start = 0
    else:
        if packet_type == PACKET_ETHERNET:
            ethertype_offset = 12
        elif packet_type == PACKET_WIFI:
            ethertype_offset = wifi_ethertype_offset(raw)
        else:
            return None
        if ethertype_offset is None or len(raw) < ethertype_offset + 2:
            return None
        start = ethertype_offset + 2
        ethertype = int.from_bytes(raw[ethertype_offset:start], "big")
        while ethertype in (0x8100, 0x88A8):
            if len(raw) < start + 4:
                return None
            ethertype = int.from_bytes(raw[start + 2:start + 4], "big")
            start += 4
        if ethertype != 0x0800:
            return None
    if len(raw) < start + 20 or raw[start] >> 4 != 4 or raw[start + 9] != socket.IPPROTO_TCP:
        return None
    ip_size = (raw[start] & 15) * 4
    if ip_size < 20 or int.from_bytes(raw[start + 6:start + 8], "big") & 0x3fff:
        return None
    tcp_start = start + ip_size
    # Some local offload paths report zero before filling the IPv4 length.
    size = int.from_bytes(raw[start + 2:start + 4], "big") or len(raw) - start
    end = start + size
    if end > len(raw) or end < tcp_start + 20:
        return None
    tcp_size = (raw[tcp_start + 12] >> 4) * 4
    if tcp_size < 20 or tcp_start + tcp_size > end:
        return None
    sport, dport, seq = struct.unpack_from("!HHI", raw, tcp_start)
    source = socket.inet_ntoa(raw[start + 12:start + 16])
    target = socket.inet_ntoa(raw[start + 16:start + 20])
    return TcpPacket((source, sport, target, dport), seq, raw[tcp_start + 13],
                     raw[tcp_start + tcp_size:end])


class AutomaticLoginCapture:
    def __init__(self, output, backhome_output, owns_connection, interfaces):
        self.output = output
        self.backhome_output = backhome_output
        self.owns_connection = owns_connection
        self.interfaces = interfaces
        self.pending = {}
        self.streams = {}
        self.active = None

    def feed(self, packet):
        endpoints = packet.endpoints
        reverse = endpoints[2:] + endpoints[:2]
        key = min(endpoints, reverse)
        if self.active is not None and key != self.active:
            return None
        syn, ack, fin, reset = (bool(packet.flags & mask) for mask in (2, 16, 1, 4))
        sequence = packet.sequence
        flow = self.streams.get(key)
        if flow is None:
            if (syn and not ack and endpoints[0] in self.interfaces
                    and endpoints[2] not in self.interfaces and not endpoints[2].startswith("127.")):
                if key not in self.pending and len(self.pending) >= 128:
                    self.pending.pop(next(iter(self.pending)))
                self.pending[key] = (endpoints, sequence, None)
            pending = self.pending.get(key)
            if pending is None:
                return None
            endpoints_up, initial_sequence, reply_sequence = pending
            if syn and ack and endpoints != endpoints_up:
                reply_sequence = sequence
                self.pending[key] = (endpoints_up, initial_sequence, reply_sequence)
            owned = self.owns_connection(endpoints_up)
            if owned is not True:
                if owned is False or fin or reset:
                    self.pending.pop(key, None)
                return None
            self.pending.pop(key, None)
            if len(self.streams) >= 16:
                self.streams.pop(next(iter(self.streams)))
            flow = self.streams[key] = GameStream(
                endpoints_up, LoginRecorder(self.output, backhome_output=self.backhome_output))
            flow.upload.push(initial_sequence, True, b"")
            if reply_sequence is not None:
                flow.download.push(reply_sequence, True, b"")

        outgoing = endpoints == flow.endpoints
        if not outgoing and reverse != flow.endpoints:
            return None
        recorder = flow.recorder
        result = None
        try:
            data = (flow.upload if outgoing else flow.download).push(sequence, syn, packet.payload)
            if data and outgoing:
                was_started = recorder.started
                recorder.feed_up(data)
                if recorder.started and not was_started:
                    remote, port = flow.endpoints[2:]
                    label = self.interfaces[flow.endpoints[0]]
                    print(f"已识别游戏 TCP：{remote}:{port}（{label}）", flush=True)
            elif data and recorder.feed_down(data):
                saved = recorder.save()
                if saved is not None:
                    if self.backhome_output is None or saved == self.backhome_output:
                        result = saved, recorder.source_uid
                    else:
                        self.active = key
                        print("账号快照已保存。请在同一连接进入自己的后宅，等候详情 58003。", flush=True)
        except ValueError as error:
            recorder.error = error
        if result is not None:
            return result
        if recorder.error or fin or reset:
            self.streams.pop(key, None)
            if key == self.active:
                raise ValueError(f"已保存账号快照，后宅采集未完成：{recorder.error or '游戏连接已断开'}")
        elif max(len(recorder.up_parser.buf), len(recorder.down_parser.buf)) > MAX_PENDING_BYTES:
            self.streams.pop(key, None)
            if key == self.active:
                raise ValueError("已保存账号快照，后宅数据流无法重组")
        return None


def active_ipv4_interfaces():
    query = (
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
        "$up=@(foreach($nic in [Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()){"
        "if($nic.OperationalStatus -ne 'Up'){continue};"
        "foreach($entry in $nic.GetIPProperties().UnicastAddresses){"
        "if($entry.Address.AddressFamily -eq 'InterNetwork'){"
        "[pscustomobject]@{Address=$entry.Address.ToString();Name=$nic.Name}"
        "}}}); ConvertTo-Json -InputObject $up -Compress"
    )
    try:
        network = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", query],
                                 check=True, capture_output=True, timeout=10, creationflags=CREATE_NO_WINDOW)
        adapters = {row["Address"]: row["Name"]
                    for row in json.loads(network.stdout.decode("utf-8-sig"))}
    except (subprocess.SubprocessError, ValueError, OSError) as error:
        raise ValueError("无法读取 Windows IPv4 网卡") from error
    interfaces = {ip: name for ip, name in adapters.items() if not ip.startswith(("127.", "169.254."))}
    if not interfaces:
        raise ValueError("Windows 未找到已联网的 IPv4 网卡")
    return interfaces


@contextmanager
def open_windows_ip_capture(interfaces):
    """Use Winsock's native IP-level receive mode on older Windows versions."""
    def read(timeout):
        deadline = time.monotonic() + timeout
        while (remaining := deadline - time.monotonic()) > 0:
            ready, _, _ = select.select(readers, [], [], min(remaining, 0.25))
            for reader in ready:
                yield PACKET_IP, reader.recv(65535)

    with ExitStack() as cleanup:
        readers = []
        for ip in interfaces:
            try:
                reader = socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_IP)
            except OSError as error:
                if error.winerror == 10013:
                    raise PermissionError("Windows 自动 TCP 需要管理员权限，请以管理员身份重新打开启动壳") from error
                raise
            cleanup.enter_context(reader)
            try:
                reader.bind((ip, 0))
                reader.ioctl(socket.SIO_RCVALL, 3)  # RCVALL_IPLEVEL.
            except OSError as error:
                if error.winerror == 10013:
                    raise PermissionError("Windows 自动 TCP 需要管理员权限，请以管理员身份重新打开启动壳") from error
                continue
            readers.append(reader)
        if not readers:
            raise ValueError("Windows 无法在可用网卡上开启 IPv4 采集")
        yield read


def capture_windows_login(output, backhome_output=None, *, timeout=600):
    if os.name != "nt":
        raise ValueError("自动 TCP 当前只支持 Windows PC 客户端")
    interfaces = active_ipv4_interfaces()
    matcher = AutomaticLoginCapture(output, backhome_output, WindowsGameConnections().owns, interfaces)
    with ExitStack() as capture:
        try:
            read = capture.enter_context(open_packet_monitor())
            backend = "Windows Pktmon"
        except PacketMonitorUnavailable as error:
            print(f"{error}，使用 Windows IP 采集。", flush=True)
            read = capture.enter_context(open_windows_ip_capture(interfaces))
            backend = "Windows IP 采集"
        print(f"自动 TCP 已就绪（{backend}），请重新登录本机 PC 官服客户端。", flush=True)
        for packet_type, raw in read(timeout):
            packet = decode_ipv4_tcp(packet_type, raw)
            if packet and (packet.payload or packet.flags & 7):
                if (result := matcher.feed(packet)) is not None:
                    return result
    if output.exists():
        raise ValueError(f"未收到后宅详情 58003，账号快照已保留在 {output}")
    raise ValueError("未捕获到完整的官服登录，请确认客户端已建立新的游戏 TCP 连接")
