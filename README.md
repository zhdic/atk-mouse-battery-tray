# ATK 鼠标电量托盘监控

Windows 上实时显示 **ATK / VXE / VGN 无线鼠标**（NK NANO / NK 8K 接收器）电量的系统托盘小工具。
纯 Python + ctypes 实现，**零第三方依赖**（无需 hidapi / pywin32），直接调用 Windows 系统 DLL。

## 功能

- 🔋 系统托盘图标实时显示电量百分比（每 5 秒刷新）
- 🎨 电量分级变色：≥50% 绿色 / 20-49% 黄色 / <20% 红色
- ⚡ 充电状态显示（图标右上角闪电标记）
- 📈 悬停显示最近读数趋势
- 🗄️ 所有读数存入 SQLite（`history.db`），可回看
- 💤 鼠标休眠检测（读不到响应时提示"动一下鼠标"，不卡死、不误报 0%）

## 环境要求

- Windows 10/11
- Python 3.8+
- 托盘图标需要两个库（HID 读取层本身是零依赖的）：

```bat
pip install pystray pillow
```

## 使用

```bat
启动托盘.bat
```

或手动：

```bat
python battery_tray.py
```

托盘菜单：**立即刷新** / **最近记录** / **退出**。

## 支持的接收器

| 接收器 | VID:PID | 说明 |
|---|---|---|
| ATK NK NANO | `373B:1216` | ATK/VXE 无线鼠标 |
| ATK NK 8K NANO | `373B:11DC` | 8K 回报率，随 A9 Pro Max 3.0 NK 等机型附带 |

> ⚠️ **与 ATK HUB 冲突**：ATK HUB 的后台服务（AtkHubAgentService）会独占接收器。
> 使用本工具前请在 `services.msc` 中停止该服务；本工具退出后服务可手动启动。

## 协议说明（逆向结果）

NK 系列接收器走厂商自定义 HID 接口（usage page `0xFF05`），64 字节输出/输入报告：

**请求**（64 字节）：

```
08 7D 72 02 00 01 07 01 00 00 ... 00
│  │  │  │  │  │  │  └─ 数据字节
│  │  │  │  │  │  └── opcode 07 01
│  │  │  │  │  └──── 长度
│  │  │  │  └────── 地址
│  │  │  └───────── status
│  │  └──────────── cmd
│  └─────────────── report id
```

**响应校验**：`resp[1] == 0x72 and resp[5] == 0x07`

**电量** = `resp[7]`（0-100）

**充电状态** = `resp[8] & 0x01`（非 0 = 充电中）

技术细节：

- 设备打开用共享模式（`FILE_SHARE_READ|FILE_SHARE_WRITE`），不独占、不影响鼠标使用
- 同步句柄负责写请求（`WriteFile`），重叠句柄负责读响应（`ReadFile` + 800ms 超时），
  避免鼠标休眠时无限阻塞
- 协议来源：[yszyszysz233/2.4G-battery-viewer](https://github.com/yszyszysz233/2.4G-battery-viewer)
  （逆向实测）+ [HaloBattery #671](https://github.com/HeyOkay/HaloBattery/pull/714)
  （11DC 按 1216 方式读取，实机确认）

## 文件结构

```
battery_tray.py    托盘主程序（pystray + Pillow 绘制图标）
hid_atk.py         HID 读取层（ctypes 调 setupapi/hid/kernel32）
probe_ctypes.py    设备枚举与协议探针（开发调试用）
nk_probe.py        NK 协议探针
启动托盘.bat        一键启动
```

## 许可

MIT
