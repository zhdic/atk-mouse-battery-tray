# -*- coding: utf-8 -*-
"""ATK / VXE / VGN 无线鼠标 HID 电量读取层（纯 ctypes，零第三方依赖）

协议: NK NANO / NK 8K 接收器 (373B:1216 / 373B:11DC 等)
  - usage page 0xFF05 接口, Report ID 0x08, 64 字节输出报告
  - 请求: 08 7D 72 02 00 01 07 01 00...00 (64 字节)
  - 响应校验: resp[1]==0x72 and resp[5]==0x07, 电量 = resp[7]
来源: yszyszysz233/2.4G-battery-viewer 逆向 + HaloBattery #671 实机确认
"""
import ctypes
import re
import sys
import threading
import time

sys.path.insert(0, r"D:\DS\mouse_battery")
import probe_ctypes as base  # 复用枚举/打开设备逻辑

NK_REQUEST = bytes([0x08, 0x7D, 0x72, 0x02, 0x00, 0x01, 0x07, 0x01]) + bytes(56)

kernel32 = base.kernel32
kernel32.WriteFile.argtypes = [base.c_void_p, base.c_void_p, ctypes.c_uint,
                               ctypes.POINTER(base.c_uint), base.c_void_p]
kernel32.WriteFile.restype = base.wintypes.BOOL
kernel32.ReadFile.argtypes = [base.c_void_p, base.c_void_p, ctypes.c_uint,
                              ctypes.POINTER(base.c_uint), base.c_void_p]
kernel32.ReadFile.restype = base.wintypes.BOOL
kernel32.CreateEventW.argtypes = [base.c_void_p, base.wintypes.BOOL,
                                  base.wintypes.BOOL, base.c_wchar_p]
kernel32.CreateEventW.restype = base.c_void_p
kernel32.WaitForSingleObject.argtypes = [base.c_void_p, ctypes.c_uint32]
kernel32.WaitForSingleObject.restype = ctypes.c_uint32
kernel32.GetOverlappedResult.argtypes = [base.c_void_p, base.c_void_p,
                                        ctypes.POINTER(base.c_uint),
                                        base.wintypes.BOOL]
kernel32.GetOverlappedResult.restype = base.wintypes.BOOL
kernel32.CancelIoEx.argtypes = [base.c_void_p, base.c_void_p]
kernel32.CancelIoEx.restype = base.wintypes.BOOL
kernel32.ResetEvent.argtypes = [base.c_void_p]
kernel32.ResetEvent.restype = base.wintypes.BOOL
WAIT_TIMEOUT = 0x102
FILE_FLAG_OVERLAPPED = 0x40000000


def open_device_overlapped(path):
    """以重叠 I/O 模式打开设备句柄（ReadFile 才能真正异步）"""
    h = kernel32.CreateFileW(path, base.GENERIC_READ | base.GENERIC_WRITE,
                             base.FILE_SHARE_READ | base.FILE_SHARE_WRITE,
                             None, base.OPEN_EXISTING,
                             base.FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OVERLAPPED,
                             None)
    val = h.value if hasattr(h, "value") else h
    if val is None or val == base.INVALID_HANDLE_VALUE:
        return None
    return h


class OVERLAPPED(ctypes.Structure):
    _fields_ = [("Internal", ctypes.c_ssize_t),
                ("InternalHigh", ctypes.c_ssize_t),
                ("Offset", ctypes.c_uint32), ("OffsetHigh", ctypes.c_uint32),
                ("hEvent", base.c_void_p)]


class AtkMouseReader:
    """自动发现可用接口并读取电量。线程安全（每次查询独立打开句柄）。"""

    def __init__(self, vid=0x373B):
        self.vid = vid
        self._paths = None       # 缓存的接口路径列表
        self._good_path = None   # 验证过能读电量的接口
        self._lock = threading.Lock()

    def _enumerate(self):
        """枚举本 VID 的所有 HID 接口路径（去重）"""
        if self._paths is not None:
            return self._paths
        # 直接枚举，避免打印
        hdevinfo = base.setupapi.SetupDiGetClassDevsW(
            base.byref(base.HID_GUID), None, None,
            base.DIGCF_PRESENT | base.DIGCF_DEVICEINTERFACE)
        paths = []
        idx = 0
        while True:
            iface = base.SP_DEVICE_INTERFACE_DATA()
            iface.cbSize = base.sizeof(iface)
            if not base.setupapi.SetupDiEnumDeviceInterfaces(
                    hdevinfo, None, base.byref(base.HID_GUID), idx,
                    base.byref(iface)):
                break
            idx += 1
            req_size = base.c_uint(0)
            base.setupapi.SetupDiGetDeviceInterfaceDetailW(
                hdevinfo, base.byref(iface), None, 0,
                base.byref(req_size), None)
            buf = base.create_string_buffer(int(req_size.value))
            base.ctypes.cast(buf, base.POINTER(base.SP_DEVICE_INTERFACE_DETAIL_DATA))[0].cbSize = 8
            if not base.setupapi.SetupDiGetDeviceInterfaceDetailW(
                    hdevinfo, base.byref(iface), buf, req_size.value, None, None):
                continue
            path = buf.raw[4:].decode("utf-16-le", errors="ignore").split("\x00")[0]
            m = re.search(r"vid_([0-9a-f]{4})&pid_([0-9a-f]{4})", path, re.I)
            if m and int(m.group(1), 16) == self.vid and path not in paths:
                paths.append(path)
        base.setupapi.SetupDiDestroyDeviceInfoList(hdevinfo)
        self._paths = paths
        return paths

    def _query_path(self, path):
        """对单个接口发一次查询，返回 (电量int 或 None, 原始bytes 或 None)
        单句柄 + 重叠 I/O: 接收器只回应发出请求的那个句柄, 读写必须同一个句柄"""
        h = open_device_overlapped(path)
        if not h:
            return None, None
        try:
            ev = kernel32.CreateEventW(None, True, False, None)
            if not ev:
                return None, None
            try:
                buf = (base.c_ubyte * 64)()
                ov = OVERLAPPED()
                ov.hEvent = ev
                # 写: 重叠句柄必须传 overlapped 结构
                written = base.c_uint(0)
                if not kernel32.WriteFile(h, NK_REQUEST, len(NK_REQUEST),
                                          ctypes.byref(written),
                                          ctypes.byref(ov)):
                    if kernel32.GetLastError() != 997:
                        return None, None
                    kernel32.WaitForSingleObject(ev, 500)
                # 重置事件, 避免写操作的残留 signaled 状态误触发读等待
                kernel32.ResetEvent(ev)
                time.sleep(0.12)
                # 读: 同一个句柄 + 同一个事件, 带超时
                read = base.c_uint(0)
                if kernel32.ReadFile(h, buf, 64, ctypes.byref(read),
                                     ctypes.byref(ov)):
                    pass  # 立即完成
                else:
                    if kernel32.GetLastError() != 997:  # ERROR_IO_PENDING
                        return None, None
                    wait = kernel32.WaitForSingleObject(ev, 2000)
                    if wait == WAIT_TIMEOUT:
                        kernel32.CancelIoEx(h, ctypes.byref(ov))
                        return None, None  # 无响应 = 鼠标休眠
                    if wait != 0:
                        return None, None
                if not kernel32.GetOverlappedResult(h, ctypes.byref(ov),
                                                    ctypes.byref(read), False):
                    return None, None
                data = bytes(buf[:read.value])
                if len(data) >= 8 and data[1] == 0x72 and data[5] == 0x07:
                    return data[7], data
                return None, data if any(data) else None
            finally:
                base.kernel32.CloseHandle(ev)
        finally:
            base.kernel32.CloseHandle(h)

    def read(self):
        """读取电量。返回 dict:
        {ok, level, charging, raw, error}
        """
        with self._lock:
            paths = self._enumerate()
            if not paths:
                return {"ok": False, "error": "未发现 ATK 接收器，请检查 USB 连接"}
            order = ([self._good_path] + [p for p in paths if p != self._good_path]
                     if self._good_path else paths)
            for path in order:
                level, raw = self._query_path(path)
                if level is not None:
                    self._good_path = path
                    return {"ok": True, "level": level, "raw": raw,
                            "charging": self._parse_charging(raw)}
            return {"ok": False, "error": "读取无响应（鼠标可能休眠，动一下鼠标）",
                    "asleep": True}

    def _parse_charging(self, raw):
        """充电状态字节标定（index, mask）"""
        idx, mask = _CHARGING_BYTE
        if raw is None or len(raw) <= idx:
            return None
        return bool(raw[idx] & mask)


# 充电状态标定: 待实机对比充电/未充电的响应字节后确定
_CHARGING_BYTE = (8, 0x01)


if __name__ == "__main__":
    r = AtkMouseReader()
    for _ in range(3):
        res = r.read()
        print(res)
        time.sleep(2)
