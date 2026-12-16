# -*- coding: utf-8 -*-
"""ATK NK NANO / NK 8K 接收器 (373B:1216 / 373B:11DC) 电量协议探针
协议来源: yszyszysz233/2.4G-battery-viewer (逆向实测) + HaloBattery #671
  - usage page 0xFF05 接口, Report ID 0x08, 64 字节输出报告
  - 请求: 08 7D 72 02 00 01 07 01 00...00 (64 字节)
  - 响应校验: resp[1]==0x72 and resp[5]==0x07, 电量 = resp[7]
鼠标休眠时无响应，动一下鼠标再试。
"""
import ctypes
import sys
import time

import probe_ctypes as base  # 复用枚举/打开设备逻辑

NK_REQUEST = bytes([0x08, 0x7D, 0x72, 0x02, 0x00, 0x01, 0x07, 0x01]) + bytes(56)

kernel32 = base.kernel32
kernel32.WriteFile.argtypes = [base.c_void_p, base.c_void_p, ctypes.c_uint,
                               ctypes.POINTER(base.c_uint), base.c_void_p]
kernel32.WriteFile.restype = base.wintypes.BOOL
kernel32.ReadFile.argtypes = [base.c_void_p, base.c_void_p, ctypes.c_uint,
                               ctypes.POINTER(base.c_uint), base.c_void_p]
kernel32.ReadFile.restype = base.wintypes.BOOL


def probe_nk(path):
    print(f"\n--- NK 协议请求: {NK_REQUEST[:8].hex()} ... (64字节) ---")
    h = base.open_device(path)
    if not h:
        return None
    try:
        # 路 1: WriteFile 写入 + ReadFile 读取（管道传输）
        written = base.c_uint(0)
        if kernel32.WriteFile(h, NK_REQUEST, len(NK_REQUEST), ctypes.byref(written), None):
            time.sleep(0.2)
            buf = (base.c_ubyte * 64)()
            read = base.c_uint(0)
            if kernel32.ReadFile(h, buf, 64, ctypes.byref(read), None) and read.value:
                data = bytes(buf[:read.value])
                print(f"  [pipe] 响应 {len(data)} 字节: {data.hex()}")
                return data
            print(f"  [pipe] ReadFile 无数据, GetLastError={kernel32.GetLastError()}")
        else:
            print(f"  [pipe] WriteFile 失败, GetLastError={kernel32.GetLastError()}")
        # 路 2: HidD 输出报告 + 输入报告
        report = (base.c_ubyte * 64)()
        report[:] = NK_REQUEST
        if base.hid_dll.HidD_SetOutputReport(h, report, 64):
            time.sleep(0.2)
            resp = (base.c_ubyte * 64)()
            if base.hid_dll.HidD_GetInputReport(h, resp, 64):
                data = bytes(resp)
                if any(data):
                    print(f"  [hidd] 响应 {len(data)} 字节: {data.hex()}")
                    return data
            print(f"  [hidd] GetInputReport 失败, GetLastError={kernel32.GetLastError()}")
        else:
            print(f"  [hidd] SetOutputReport 失败, GetLastError={kernel32.GetLastError()}")
        return None
    finally:
        base.kernel32.CloseHandle(h)


def main():
    devs = base.list_atk_devices()
    if not devs:
        print("未发现 ATK 设备")
        return 1
    paths = []
    seen = set()
    for path, pid in devs:
        if path not in seen:
            seen.add(path)
            paths.append((path, pid))
    print(f"\n共 {len(paths)} 个接口，逐个尝试 NK 协议...")
    for path, pid in paths:
        iface = path.split("#")[1][:44] if "#" in path else path[:44]
        data = probe_nk(path)
        if data and len(data) >= 8 and data[1] == 0x72 and data[5] == 0x07:
            print(f"\n>>> 接口 [{iface}] PID={pid:#06x} 读取成功! 电量 = {data[7]}%")
            return 0
    print("\n>>> 全部接口无有效响应")
    return 2


if __name__ == "__main__":
    sys.exit(main())
