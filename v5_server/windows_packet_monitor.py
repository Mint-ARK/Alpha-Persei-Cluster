"""Read Windows Packet Monitor's real-time stream in a private session."""

from contextlib import contextmanager, ExitStack
import ctypes
import os
from queue import Empty, Full, Queue
import struct
import time


MAX_PACKET_SIZE = 9000
PACKET_TYPE_OFFSET = 14
PACKET_ETHERNET = 1
PACKET_WIFI = 2
PACKET_IP = 3


class PacketMonitorUnavailable(ValueError):
    """This Windows installation cannot provide a private live stream."""


class _DataDescriptor(ctypes.Structure):
    _fields_ = [
        ("data", ctypes.c_void_p),
        ("data_size", ctypes.c_uint32),
        ("metadata_offset", ctypes.c_uint32),
        ("packet_offset", ctypes.c_uint32),
        ("packet_length", ctypes.c_uint32),
        ("missed_write", ctypes.c_uint32),
        ("missed_read", ctypes.c_uint32),
    ]


class _StreamConfiguration(ctypes.Structure):
    _fields_ = [
        ("context", ctypes.c_void_p),
        ("event_callback", ctypes.c_void_p),
        ("data_callback", ctypes.c_void_p),
        ("buffer_multiplier", ctypes.c_uint16),
        ("truncation_size", ctypes.c_uint16),
    ]


def _bind(dll, name, *argtypes):
    fn = getattr(dll, "PacketMonitor" + name)
    fn.argtypes = argtypes
    fn.restype = ctypes.c_int32
    return fn


def _check(result, action):
    if result == 0:
        return
    code = result & 0xffffffff
    if code == 0x80070005:
        raise PermissionError("Windows 自动 TCP 需要管理员权限，请以管理员身份重新打开启动壳")
    raise PacketMonitorUnavailable(f"Pktmon {action}失败（0x{code:08X}）")


@contextmanager
def open_packet_monitor():
    """Yield a bounded in-memory iterator for IPv4-capable network adapters."""
    ptr, u32, size = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_size_t
    try:
        dll = ctypes.WinDLL("Pktmonapi.dll", winmode=0x800)  # Load from System32.
        initialize = _bind(dll, "Initialize", u32, ptr, ctypes.POINTER(ptr))
        uninitialize = _bind(dll, "Uninitialize", ptr)
        create_session = _bind(dll, "CreateLiveSession", ptr, ctypes.c_wchar_p, ctypes.POINTER(ptr))
        close_session = _bind(dll, "CloseSessionHandle", ptr)
        sources = _bind(dll, "EnumDataSources", ptr, u32, ctypes.c_ubyte, size, ctypes.POINTER(size), ptr)
        add_source = _bind(dll, "AddSingleDataSourceToSession", ptr, ptr)
        create_stream = _bind(dll, "CreateRealtimeStream", ptr, ctypes.POINTER(_StreamConfiguration),
                              ctypes.POINTER(ptr))
        close_stream = _bind(dll, "CloseRealtimeStream", ptr)
        attach = _bind(dll, "AttachOutputToSession", ptr, ptr)
        activate = _bind(dll, "SetSessionActive", ptr, ctypes.c_ubyte)
    except (AttributeError, OSError) as error:
        raise PacketMonitorUnavailable("系统缺少 Pktmon 实时会话接口") from error

    packets = Queue(maxsize=512)
    fault = None
    callback_type = ctypes.WINFUNCTYPE(None, ptr, ctypes.POINTER(_DataDescriptor))
    event_type = ctypes.WINFUNCTYPE(None, ptr, ptr, u32)

    @callback_type
    def on_packet(_, desc):
        packet = desc.contents
        if not packet.data or packet.packet_length > MAX_PACKET_SIZE:
            return
        if (packet.metadata_offset + PACKET_TYPE_OFFSET + 2 > packet.data_size
                or packet.packet_offset + packet.packet_length > packet.data_size):
            return
        packet_type = ctypes.c_uint16.from_address(
            packet.data + packet.metadata_offset + PACKET_TYPE_OFFSET).value
        if packet_type not in (PACKET_ETHERNET, PACKET_WIFI, PACKET_IP):
            return
        data = ctypes.string_at(packet.data + packet.packet_offset, packet.packet_length)
        if packet_type == PACKET_IP and (len(data) < 20 or data[0] >> 4 != 4 or data[9] != 6):
            return
        try:
            packets.put_nowait((packet_type, data))
        except Full:
            pass

    @event_type
    def on_event(_, info, kind):
        nonlocal fault
        if kind == 2:
            code = struct.unpack("<I", ctypes.string_at(info + 4, 4))[0] if info else 0
            fault = f"Pktmon 实时采集已中断（{code}）"

    def read(timeout):
        end = time.monotonic() + timeout
        while (remaining := end - time.monotonic()) > 0:
            if fault:
                raise ValueError(fault)
            try:
                yield packets.get(timeout=min(remaining, 0.25))
            except Empty:
                continue

    with ExitStack() as cleanup:
        handle, session, stream = ptr(), ptr(), ptr()
        _check(initialize(0x10000, None, ctypes.byref(handle)), "初始化")
        cleanup.callback(uninitialize, handle)
        _check(create_session(handle, f"V5 login capture {os.getpid()}", ctypes.byref(session)), "建立独立会话")
        cleanup.callback(close_session, session)
        needed = size()
        sources(handle, 1, 0, 0, ctypes.byref(needed), None)
        if needed.value < ctypes.sizeof(ptr):
            raise PacketMonitorUnavailable("Pktmon 未发现网络接口")
        data = ctypes.create_string_buffer(needed.value)
        _check(sources(handle, 1, 0, len(data), ctypes.byref(needed), data), "枚举网卡")
        count = u32.from_buffer(data).value
        offset = ctypes.sizeof(ptr)
        if not count or offset + count * offset > len(data):
            raise PacketMonitorUnavailable("Pktmon 没有返回可用的网卡")
        for adapter in (ptr * count).from_buffer(data, offset):
            _check(add_source(session, adapter), "选择网卡")
        config = _StreamConfiguration(
            None, ctypes.cast(on_event, ptr), ctypes.cast(on_packet, ptr), 8, MAX_PACKET_SIZE)
        _check(create_stream(handle, ctypes.byref(config), ctypes.byref(stream)), "建立实时读取")
        cleanup.callback(close_stream, stream)
        _check(attach(session, stream), "绑定实时读取")
        _check(activate(session, 1), "开始采集")
        cleanup.callback(activate, session, 0)
        yield read
