# -*- coding: utf-8 -*-
"""ATK 鼠标电量协议探针（纯 ctypes 调用 Windows 系统 hid.dll / setupapi.dll）
枚举 ATK (VID 373B) 接收器的 HID 接口，尝试多种已知请求格式读取电量。
"""
import ctypes
import re
import sys
import time
from ctypes import (POINTER, Structure, byref, c_uint, c_uint16, c_ubyte,
                    c_void_p, c_wchar_p, create_string_buffer, sizeof,
                    wintypes)

setupapi = ctypes.WinDLL("setupapi")
kernel32 = ctypes.WinDLL("kernel32")
hid_dll = ctypes.WinDLL("hid.dll")

try:  # 控制台输出统一 UTF-8，避免中文乱码
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

INVALID_HANDLE_VALUE = c_void_p(-1).value


class GUID(Structure):
    _fields_ = [("Data1", c_uint), ("Data2", c_uint16), ("Data3", c_uint16),
                ("Data4", c_ubyte * 8)]


# HID 设备接口 GUID: {4d1e55b2-f16f-11cf-88cb-001111000030}
HID_GUID = GUID(0x4D1E55B2, 0xF16F, 0x11CF,
                (c_ubyte * 8)(0x88, 0xCB, 0x00, 0x11, 0x11, 0x00, 0x00, 0x30))


class HIDD_ATTRIBUTES(Structure):
    _fields_ = [("Size", c_uint), ("VendorID", ctypes.c_ushort),
                ("ProductID", ctypes.c_ushort), ("VersionNumber", ctypes.c_ushort)]


class SP_DEVICE_INTERFACE_DATA(Structure):
    _fields_ = [("cbSize", c_uint), ("InterfaceClassGuid", GUID),
                ("Flags", c_uint), ("Reserved", c_void_p)]


class SP_DEVICE_INTERFACE_DETAIL_DATA(Structure):
    _fields_ = [("cbSize", c_uint), ("DevicePath", wintypes.WCHAR * 1)]


# --- API 原型 ---
setupapi.SetupDiGetClassDevsW.argtypes = [POINTER(GUID), wintypes.LPCWSTR,
                                          wintypes.HWND, c_uint]
setupapi.SetupDiGetClassDevsW.restype = c_void_p
setupapi.SetupDiEnumDeviceInterfaces.argtypes = [c_void_p, c_void_p,
                                                 POINTER(GUID), c_uint, c_void_p]
setupapi.SetupDiEnumDeviceInterfaces.restype = wintypes.BOOL
setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [c_void_p, c_void_p,
                                                     c_void_p, c_uint,
                                                     POINTER(c_uint), c_void_p]
setupapi.SetupDiGetDeviceInterfaceDetailW.restype = wintypes.BOOL
setupapi.SetupDiDestroyDeviceInfoList.argtypes = [c_void_p]

kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, c_uint, c_uint, c_void_p,
                                 c_uint, c_uint, c_void_p]
kernel32.CreateFileW.restype = c_void_p
kernel32.CloseHandle.argtypes = [c_void_p]
kernel32.GetLastError.argtypes = []
kernel32.GetLastError.restype = c_uint

hid_dll.HidD_GetAttributes.argtypes = [c_void_p, c_void_p]
hid_dll.HidD_GetAttributes.restype = wintypes.BOOL
hid_dll.HidD_SetOutputReport.argtypes = [c_void_p, c_void_p, c_uint]
hid_dll.HidD_SetOutputReport.restype = wintypes.BOOL
hid_dll.HidD_GetInputReport.argtypes = [c_void_p, c_void_p, c_uint]
hid_dll.HidD_GetInputReport.restype = wintypes.BOOL
# 部分 Windows 版本不导出特征报告函数，按需探测
for _fn in ("HidD_SetFeatureReport", "HidD_GetFeatureReport"):
    if hasattr(hid_dll, _fn):
        getattr(hid_dll, _fn).argtypes = [c_void_p, c_void_p, c_uint]
        getattr(hid_dll, _fn).restype = wintypes.BOOL

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x1
FILE_SHARE_WRITE = 0x2
OPEN_EXISTING = 3
FILE_ATTRIBUTE_NORMAL = 0x80
DIGCF_PRESENT = 0x2
DIGCF_DEVICEINTERFACE = 0x10


def list_atk_devices():
    """枚举所有 HID 设备接口，返回路径里含 vid_373b 的设备"""
    print("=== 枚举 HID 设备接口 (VID 373B) ===")
    hdevinfo = setupapi.SetupDiGetClassDevsW(
        byref(HID_GUID), None, None, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE)
    if hdevinfo == INVALID_HANDLE_VALUE:
        print("SetupDiGetClassDevsW 失败")
        return []
    devices = []
    idx = 0
    while True:
        iface = SP_DEVICE_INTERFACE_DATA()
        iface.cbSize = sizeof(iface)
        if not setupapi.SetupDiEnumDeviceInterfaces(
                hdevinfo, None, byref(HID_GUID), idx, byref(iface)):
            break
        idx += 1
        # 拿路径
        req_size = c_uint(0)
        setupapi.SetupDiGetDeviceInterfaceDetailW(
            hdevinfo, byref(iface), None, 0, byref(req_size), None)
        buf = create_string_buffer(int(req_size.value))
        # x64 上 cbSize = 8 (DWORD + 指针)
        ctypes.cast(buf, POINTER(SP_DEVICE_INTERFACE_DETAIL_DATA))[0].cbSize = 8
        if not setupapi.SetupDiGetDeviceInterfaceDetailW(
                hdevinfo, byref(iface), buf, req_size.value, None, None):
            continue
        # DevicePath 从缓冲区偏移 4 开始（前面只有 cbSize DWORD）
        path = buf.raw[4:].decode("utf-16-le", errors="ignore").split("\x00")[0]
        m = re.search(r"vid_([0-9a-f]{4})&pid_([0-9a-f]{4})", path, re.I)
        if m and int(m.group(1), 16) == 0x373B:
            devices.append((path, int(m.group(2), 16)))
            print(f"  PID={int(m.group(2), 16):#06x}  path={path}")
    setupapi.SetupDiDestroyDeviceInfoList(hdevinfo)
    return devices


def open_device(path):
    h = kernel32.CreateFileW(path, GENERIC_READ | GENERIC_WRITE,
                             FILE_SHARE_READ | FILE_SHARE_WRITE,
                             None, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, None)
    val = h.value if hasattr(h, "value") else h
    if val is None or val == INVALID_HANDLE_VALUE:
        print(f"  CreateFile 失败, GetLastError={kernel32.GetLastError()}")
        return None
    return h


def probe(path, checksum, label):
    """尝试一种校验和变体：输出报告 -> 输入报告；特征报告两条路"""
    print(f"\n--- {label}: 请求 08 04 {'00'*14} {checksum:02X} ---")
    # 路 1: 输出报告 + 读输入报告
    h = open_device(path)
    if h:
        try:
            attrs = HIDD_ATTRIBUTES()
            attrs.Size = sizeof(attrs)
            hid_dll.HidD_GetAttributes(h, byref(attrs))
            print(f"  设备确认: VID={attrs.VendorID:#06x} PID={attrs.ProductID:#06x}")
            report = (c_ubyte * 17)()
            report[0] = 0x08
            report[1] = 0x04
            report[16] = checksum
            if hid_dll.HidD_SetOutputReport(h, report, 17):
                time.sleep(0.15)
                resp = (c_ubyte * 64)()
                if hid_dll.HidD_GetInputReport(h, resp, 64):
                    data = bytes(resp)
                    if any(data):
                        print(f"  [output] 响应 {len(data)} 字节: {data.hex()}")
                        return data
                print("  [output] 读输入报告无数据")
            else:
                print("  [output] SetOutputReport 失败")
        finally:
            kernel32.CloseHandle(h)
    # 路 2: 特征报告（部分系统无此导出则跳过）
    if not (hasattr(hid_dll, "HidD_SetFeatureReport")
            and hasattr(hid_dll, "HidD_GetFeatureReport")):
        return None
    h = open_device(path)
    if h:
        try:
            report = (c_ubyte * 17)()
            report[0] = 0x08
            report[1] = 0x04
            report[16] = checksum
            if hid_dll.HidD_SetFeatureReport(h, report, 17):
                time.sleep(0.15)
                resp = (c_ubyte * 64)()
                if hid_dll.HidD_GetFeatureReport(h, resp, 64):
                    data = bytes(resp)
                    if any(data):
                        print(f"  [feature] 响应 {len(data)} 字节: {data.hex()}")
                        return data
                print("  [feature] GetFeatureReport 无数据")
            else:
                print("  [feature] SetFeatureReport 失败")
        finally:
            kernel32.CloseHandle(h)
    return None


def main():
    devs = list_atk_devices()
    if not devs:
        print("未发现 ATK 设备，确认接收器已插入")
        return 1
    # 去重接口路径，逐个尝试
    paths = []
    seen = set()
    for path, pid in devs:
        if path not in seen:
            seen.add(path)
            paths.append((path, pid))
    print(f"\n共 {len(paths)} 个接口，逐个尝试三种请求变体...")
    for path, pid in paths:
        iface = path.split("#")[1][:44] if "#" in path else path[:44]
        for cs, label in [(0x49, "ATK_tray 变体"), (0x41, "atk-info 变体"),
                          (0x55, "定值变体"), (0x51, "atk-control 变体")]:
            print(f"\n=== 接口 [{iface}] PID={pid:#06x} {label} ===")
            resp = probe(path, cs, label)
            if resp:
                print(f"\n>>> 成功! 校验和 0x{cs:02X} 得到响应")
                return 0
    print("\n>>> 所有接口所有变体均无响应")
    return 2


if __name__ == "__main__":
    sys.exit(main())
