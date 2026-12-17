# -*- coding: utf-8 -*-
"""ATK 鼠标电量托盘监控

功能:
  - 每 5 秒通过 HID 协议读取 ATK 鼠标电量（纯 ctypes，零第三方依赖）
  - 系统托盘图标实时显示电量百分比，低电量变色
  - 悬停显示电量趋势（最近读数）
  - 充电状态显示
  - 所有读数存入 SQLite (history.db)
"""
import io
import os
import sqlite3
import sys
import threading
import time
from datetime import datetime

# 管理员提权: 本机普通令牌注册托盘被拒(err=5), 提权后正常
if sys.platform == "win32" and not (os.environ.get("ATK_TRAY_ELEVATED") == "1"):
    import ctypes
    if not ctypes.windll.shell32.IsUserAnAdmin():
        ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable,
            f'"{os.path.abspath(__file__)}"',
            None, 1)
        sys.exit(0)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hid_atk
from PIL import Image, ImageDraw, ImageFont

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(APP_DIR, "history.db")
LOG_PATH = os.path.join(APP_DIR, "tray.log")
POLL_INTERVAL = 5.0
ICON_SIZE = 64
LOW_BATTERY = 20      #低于此值红色
MID_BATTERY = 50      #低于此值黄色

_state = {
    "level": None,
    "charging": None,
    "last_ts": None,
    "asleep": False,
    "error": None,
    "trend": [],
}


def log(msg):
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}\n")
    except Exception:
        pass


def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS readings ("
        " ts TEXT PRIMARY KEY, level INTEGER, charging INTEGER, raw TEXT)")
    conn.commit()
    return conn


def save_reading(level, charging, raw):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute("INSERT OR REPLACE INTO readings VALUES (?,?,?,?)",
                     (ts, level, 1 if charging else 0, raw.hex()))
        conn.commit()  # 必须提交, 否则关连接时回滚
        rows = conn.execute(
            "SELECT level FROM readings ORDER BY ts DESC LIMIT 8").fetchall()
    finally:
        conn.close()
    _state["trend"] = [r[0] for r in reversed(rows)]


def draw_icon(level, charging):
    """绘制托盘图标: 电池图形 + 百分比数字，颜色随电量"""
    img = Image.new("RGBA", (ICON_SIZE, ICON_SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if level is None:
        color = (160, 160, 160)
        pct_text = "?"
    else:
        color = (60, 200, 90) if level >= MID_BATTERY else \
                (230, 180, 40) if level >= LOW_BATTERY else (220, 70, 70)
        pct_text = str(level)
    try:
        font = ImageFont.truetype("arial.ttf", 22)
    except Exception:
        font = ImageFont.load_default()
    # 电池外框
    d.rounded_rectangle([6, 18, 50, 46], radius=5, outline=color, width=3)
    # 电池正极凸起
    d.rectangle([50, 26, 56, 38], fill=color)
    # 电量填充条
    if level is not None:
        fill_w = int(38 * max(0.06, min(1.0, level / 100.0)))
        d.rounded_rectangle([9, 21, 9 + fill_w, 43], radius=3, fill=color)
    # 百分比文字
    tw = d.textlength(pct_text, font=font)
    d.text(((ICON_SIZE - tw) / 2, 8), pct_text, fill=color, font=font)
    # 充电中: 右上角小闪电标记
    if charging:
        d.polygon([(52, 8), (44, 24), (50, 24), (44, 40), (56, 20), (50, 20)],
                  fill=(255, 210, 60))
    return img


def make_tooltip():
    if _state["level"] is None:
        base_txt = "ATK 鼠标: 读取中..." if _state["error"] is None else \
            f"ATK 鼠标: {_state['error']}"
    else:
        chg = " [充电中]" if _state["charging"] else ""
        base_txt = f"ATK A9 Pro Max 3.0  电量 {_state['level']}%{chg}"
        if _state["asleep"]:
            base_txt += "\n(鼠标休眠，动一下即可读取)"
    trend = _state["trend"]
    if len(trend) >= 2:
        base_txt += "\n趋势: " + " -> ".join(str(t) for t in trend)
    return base_txt


def poll_loop(reader, stop_event):
    """后台轮询线程"""
    while not stop_event.is_set():
        try:
            res = reader.read()
            if res["ok"]:
                _state.update(level=res["level"], charging=res["charging"],
                              asleep=False, error=None)
                save_reading(res["level"], res["charging"], res["raw"])
                log(f"电量 {res['level']}% charging={res['charging']}")
            else:
                _state["asleep"] = res.get("asleep", False)
                if not _state["asleep"]:
                    _state["error"] = res["error"]
                    log(f"读取失败: {res['error']}")
        except Exception as e:
            log(f"轮询异常: {e}")
        stop_event.wait(POLL_INTERVAL)


def main():
    conn = init_db()
    reader = hid_atk.AtkMouseReader()

    import pystray

    def do_refresh():
        try:
            res = reader.read()
            if res["ok"]:
                _state.update(level=res["level"], charging=res["charging"],
                              asleep=False, error=None)
                save_reading(res["level"], res["charging"], res["raw"])
                log(f"手动刷新: 电量 {res['level']}%")
        except Exception as e:
            log(f"手动刷新异常: {e}")

    def on_refresh(icon, item):
        threading.Thread(target=do_refresh, daemon=True).start()

    def show_history(icon, item):
        conn = sqlite3.connect(DB_PATH)
        try:
            rows = conn.execute(
                "SELECT ts, level, charging FROM readings "
                "ORDER BY ts DESC LIMIT 10").fetchall()
        finally:
            conn.close()
        lines = "\n".join(
            f"{ts}  {lvl}%{'⚡' if chg else ''}" for ts, lvl, chg in rows)
        icon.notify(lines or "暂无记录", "ATK 鼠标最近读数")

    def on_quit(icon, item):
        icon.stop()

    icon = pystray.Icon(
        "ATKMouseBattery",
        draw_icon(_state["level"], _state["charging"]),
        make_tooltip(),
        menu=pystray.Menu(
            pystray.MenuItem("立即刷新", on_refresh),
            pystray.MenuItem("最近记录", show_history),
            pystray.MenuItem("退出", on_quit),
        ),
    )

    stop_event = threading.Event()
    threading.Thread(target=poll_loop, args=(reader, stop_event),
                     daemon=True).start()

    def refresh_icon():
        icon.icon = draw_icon(_state["level"], _state["charging"])
        icon.title = make_tooltip()

    # pystray 自带周期回调的替代方案: 用独立线程刷新图标
    def icon_refresher():
        while not stop_event.is_set():
            refresh_icon()
            stop_event.wait(1.0)

    threading.Thread(target=icon_refresher, daemon=True).start()

    log("托盘程序启动")
    icon.run()


if __name__ == "__main__":
    main()
