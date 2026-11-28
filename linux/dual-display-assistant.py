#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""双屏助手 - Deepin/DDE 双屏与内屏息屏可视化管理

功能
  1. 状态面板：自动识别笔记本内屏 / 外接屏，显示分辨率、位置、启用状态、内屏亮度
  2. 一键场景：复制+内屏息屏 / 双屏扩展 / 仅外接屏 / 恢复正常
  3. 详细设置：五种显示布局、分辨率选择、内屏亮度滑块与快捷档位
  4. 实时画面：多屏实时缩略图，可调刷新频率、暂停与手动截取
  5. 开机自动应用、安装到应用菜单

命令行
  dual-display-assistant           打开图形界面
  dual-display-assistant --tray    仅驻留托盘，不显示窗口（systemd 服务使用）
  dual-display-assistant --apply   按上次保存的配置静默应用（兼容旧自启项）
"""

import glob
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango  # noqa: E402

__version__ = "1.3.0"

APP_NAME = "双屏助手"
APP_ID = "org.local.DualDisplayAssistant"
SVC = "org.deepin.dde.Display1"
DPATH = "/org/deepin/dde/Display1"
DIFACE = "org.deepin.dde.Display1"
MIFACE = "org.deepin.dde.Display1.Monitor"

HOME = os.path.expanduser("~")
CONFIG_DIR = os.path.join(HOME, ".config", "dual-display-assistant")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
AUTOSTART_FILE = os.path.join(HOME, ".config", "autostart", "dual-display-assistant.desktop")
APPS_DIR = os.path.join(HOME, ".local", "share", "applications")
DESKTOP_FILE = os.path.join(APPS_DIR, "dual-display-assistant.desktop")
BIN_DIR = os.path.join(HOME, ".local", "bin")
INSTALL_PATH = os.path.join(BIN_DIR, "dual-display-assistant")
ICON_DIR = os.path.join(HOME, ".local", "share", "icons", "hicolor", "scalable", "apps")
ICON_FILE = os.path.join(ICON_DIR, "dual-display-assistant.svg")
ICON_NAME = "dual-display-assistant"

TRAY_BUS = "org.local.DualDisplayAssistant.Tray"
TRAY_PATH = "/StatusNotifierItem"
MENU_PATH = "/MenuBar"

SERVICE_NAME = "dual-display-assistant.service"
SERVICE_FILE = os.path.join(HOME, ".config", "systemd", "user", SERVICE_NAME)
CONFIRM_SECONDS = 12

LAPTOP_RE = re.compile(r"^(eDP|LVDS|DSI|EDP)", re.I)

MODE_LABELS = [
    ("mirror", "复制（镜像）", "两块屏显示相同画面"),
    ("extend-h", "扩展（左右）", "外接屏放在笔记本右侧"),
    ("extend-v", "扩展（上下）", "外接屏放在笔记本下方"),
    ("ext-only", "仅外接屏", "笔记本内屏断电关闭"),
    ("laptop-only", "仅笔记本屏", "外接屏断电关闭"),
]

# 实时画面：刷新档位（ID, 显示名, 间隔毫秒）
PREVIEW_RATES = [
    ("1", "每秒 1 帧", 1000),
    ("2", "每秒 2 帧", 500),
    ("5", "每秒 5 帧", 200),
]
PREVIEW_TILE_W = 360
PREVIEW_TILE_H_MAX = 215

CSS = b"""
.card        { background-color: alpha(@theme_fg_color, 0.055); border-radius: 14px; padding: 14px 16px; }
.card-off    { background-color: alpha(@theme_fg_color, 0.03); border-radius: 14px; padding: 14px 16px;
               color: alpha(@theme_fg_color, 0.5); }
.surface     { background-color: alpha(@theme_fg_color, 0.045); border-radius: 14px; padding: 14px 16px; }
.h1          { font-size: 17px; font-weight: bold; }
.h2          { font-size: 13px; font-weight: bold; }
.muted       { font-size: 11px; color: alpha(@theme_fg_color, 0.55); }
.key         { font-size: 12px; color: alpha(@theme_fg_color, 0.62); }
.val         { font-size: 12px; font-weight: bold; }
.badge       { font-size: 10px; padding: 2px 9px; border-radius: 9px;
               background-color: alpha(@theme_fg_color, 0.10);
               color: alpha(@theme_fg_color, 0.78); }
.scene       { padding: 12px 14px; }
button.scene { border-radius: 12px; }
.logbox      { background-color: alpha(@theme_fg_color, 0.045); border-radius: 12px; }
.logview,
.logview text { background-color: transparent; color: @theme_fg_color; }
.section-title { font-size: 14px; font-weight: bold; }
.preview-frame { background-color: alpha(@theme_fg_color, 0.05); border-radius: 10px; padding: 6px; }
.preview-image { background-color: #000; border-radius: 6px; }
.preview-meta  { font-size: 11px; color: alpha(@theme_fg_color, 0.75); }
"""

SCENES = [
    ("复制 + 内屏息屏", "两屏同画面，内屏不发光", "mirror", 0, "mirror-off"),
    ("双屏扩展", "左右拼接，内屏 50%", "extend-h", 50, "extend"),
    ("仅外接屏", "内屏断电，只用外接屏", "ext-only", 0, "ext"),
    ("仅笔记本屏", "外接屏断电，不显示", "laptop-only", 50, "laptop"),
    ("恢复正常", "复制模式，内屏 50%", "mirror", 50, "restore"),
]


# ---------------------------------------------------------------- 基础工具
def run(cmd, timeout=15):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, str(exc)
    return p.returncode, (p.stdout + p.stderr).strip()


def call_display(method, sig="", args=(), path=DPATH, iface=DIFACE):
    cmd = ["busctl", "--user", "call", SVC, path, iface, method]
    if sig:
        cmd.append(sig)
        cmd.extend(args)
    return run(cmd)


def get_prop(path, prop, iface=MIFACE):
    rc, out = run(["busctl", "--user", "get-property", SVC, path, iface, prop])
    if rc != 0:
        return None
    return parse_prop(out)


def parse_prop(raw):
    raw = raw.strip()
    m = re.match(r'^([a-z])\s+(.*)$', raw, re.S)
    if not m:
        return raw
    typ, val = m.group(1), m.group(2).strip()
    try:
        if typ in ("s", "o"):
            return val.strip('"')
        if typ == "b":
            return val == "true"
        if typ in ("n", "q", "i", "u", "y", "t"):
            return int(val)
        if typ in ("d", "x"):
            return float(val)
    except ValueError:
        pass
    return val


def load_config():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save_config(cfg):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- 显示器信息
class MonitorInfo:
    def __init__(self, path, name):
        self.path = path
        self.name = name
        self.connected = bool(get_prop(path, "Connected"))
        self.enabled = bool(get_prop(path, "Enabled"))
        self.width = get_prop(path, "Width") or 0
        self.height = get_prop(path, "Height") or 0
        self.x = get_prop(path, "X") or 0
        self.y = get_prop(path, "Y") or 0
        self.brightness = get_prop(path, "Brightness")
        self.manufacturer = get_prop(path, "Manufacturer") or ""
        self.model = get_prop(path, "Model") or ""
        self.mm_width = get_prop(path, "MmWidth") or 0
        self.mm_height = get_prop(path, "MmHeight") or 0
        self.refresh_rate = get_prop(path, "RefreshRate") or 0
        self.is_laptop = bool(LAPTOP_RE.match(name or ""))

    @property
    def size(self):
        return (self.width, self.height)


def list_monitors():
    rc, out = run(["busctl", "--user", "get-property", SVC, DPATH, DIFACE, "Monitors"])
    if rc != 0:
        return []
    result = []
    for path in re.findall(r'"(/[^"]+)"', out):
        name = get_prop(path, "Name")
        if not name:
            continue
        result.append(MonitorInfo(path, name))
    return result


def pick(mons):
    laptop = next((m for m in mons if m.is_laptop), None)
    ext = next((m for m in mons if not m.is_laptop and m.connected), None)
    if ext is None:
        # DDE 断电后会把外接屏的 Connected 置为 false，但显示器对象仍在，
        # 必须保留它才能重新启用，否则无法从「仅笔记本屏」切回复制/扩展。
        ext = next((m for m in mons if not m.is_laptop), None)
    return laptop, ext


def xrandr_modes():
    """返回 {输出名: [(宽,高), ...]}，顺序即优先级。"""
    rc, out = run(["xrandr", "--query"])
    if rc != 0:
        return {}
    table, cur = {}, None
    for line in out.splitlines():
        head = re.match(r"^(\S+)\s+(connected|disconnected|unknown connection)", line)
        if head:
            cur = table.setdefault(head.group(1), [])
            continue
        if cur is None:
            continue
        if not line.startswith((" ", "\t")):
            cur = None
            continue
        if "(0x" in line:
            continue
        m = re.match(r"^\s+(\d+)x(\d+)\s+\S", line)
        if m:
            wh = (int(m.group(1)), int(m.group(2)))
            if wh not in cur:
                cur.append(wh)
    return table


def current_mode(mons):
    laptop, ext = pick(mons)
    if not laptop:
        return "unknown"
    if ext and ext.enabled and laptop.enabled:
        if ext.x == laptop.x and ext.y == laptop.y:
            return "mirror"
        if ext.y != 0:
            return "extend-v"
        return "extend-h"
    if laptop.enabled and not (ext and ext.enabled):
        return "laptop-only"
    if ext and ext.enabled and not laptop.enabled:
        return "ext-only"
    return "unknown"


# ---------------------------------------------------------------- 操作
def apply_layout(mode, size=None):
    mons = list_monitors()
    laptop, ext = pick(mons)
    if laptop is None:
        raise RuntimeError("未检测到笔记本内屏")

    need_ext = mode != "laptop-only"
    if need_ext and ext is None:
        raise RuntimeError("未检测到外接显示器")

    def pos(mon, x, y):
        call_display("SetPosition", "nn", (str(x), str(y)), path=mon.path, iface=MIFACE)

    def enable(mon, on):
        call_display("Enable", "b", ("true" if on else "false",),
                     path=mon.path, iface=MIFACE)

    # 外接屏断电后 Connected=false，先通电再设分辨率，否则 SetModeBySize 会失败，
    # 导致无法从「仅笔记本屏」切回复制/扩展。
    if mode == "laptop-only":
        if ext is not None:
            enable(ext, False)
        enable(laptop, True)
    else:
        enable(laptop, True)
        enable(ext, True)

    if size and mode in ("mirror", "extend-h", "extend-v", "ext-only"):
        targets = [ext] if mode == "ext-only" else [laptop, ext]
        for mon in targets:
            if mon is None:
                continue
            rc, msg = call_display("SetModeBySize", "qq", (str(size[0]), str(size[1])),
                                   path=mon.path, iface=MIFACE)
            if rc != 0:
                raise RuntimeError("设置 %s 分辨率失败：%s" % (mon.name, msg))

    if mode == "mirror":
        pos(laptop, 0, 0)
        pos(ext, 0, 0)
        enable(laptop, True)
        enable(ext, True)
        primary = laptop.name
    elif mode == "extend-h":
        pos(laptop, 0, 0)
        pos(ext, laptop.width, 0)
        enable(laptop, True)
        enable(ext, True)
        primary = laptop.name
    elif mode == "extend-v":
        pos(laptop, 0, 0)
        pos(ext, 0, laptop.height)
        enable(laptop, True)
        enable(ext, True)
        primary = laptop.name
    elif mode == "ext-only":
        pos(ext, 0, 0)
        enable(ext, True)
        enable(laptop, False)
        primary = ext.name
    elif mode == "laptop-only":
        pos(laptop, 0, 0)
        enable(laptop, True)
        if ext is not None:
            enable(ext, False)
        primary = laptop.name
    else:
        raise RuntimeError("未知模式：%s" % mode)

    call_display("SetPrimary", "s", ('"%s"' % primary))
    rc, msg = call_display("ApplyChanges")
    if rc != 0:
        raise RuntimeError("应用显示配置失败：%s" % msg)
    call_display("Save")
    return mode


def backlight_dir():
    dirs = sorted(glob.glob("/sys/class/backlight/*"))
    return dirs[0] if dirs else None


def read_backlight_raw():
    d = backlight_dir()
    if not d:
        return None, None
    try:
        with open(os.path.join(d, "brightness"), "r") as fh:
            return int(fh.read().strip()), int(open(os.path.join(d, "max_brightness")).read().strip())
    except (OSError, ValueError):
        return None, None


def session_dbus_path():
    sid = os.environ.get("XDG_SESSION_ID")
    if not sid:
        rc, out = run(["loginctl", "show-user", os.environ.get("USER", ""), "-p", "Display", "--value"])
        sid = out.strip() if rc == 0 else ""
    if not sid:
        return None
    rc, out = run(["busctl", "call", "org.freedesktop.login1",
                   "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                   "GetSession", "s", sid])
    m = re.search(r'"(/[^"]+)"', out)
    return m.group(1) if rc == 0 and m else None


def set_brightness_pct(pct, save=True, prefer_dde=True):
    """把笔记本内屏亮度设为 0-100%，返回 (实际百分比, 使用的方式)。"""
    pct = max(0.0, min(100.0, float(pct)))
    raw_before, raw_max = read_backlight_raw()
    laptop, _ = pick(list_monitors())

    if prefer_dde and laptop is not None:
        method = "SetAndSaveBrightness" if save else "SetBrightness"
        call_display(method, "sd", ('"%s"' % laptop.name, "%.3f" % (pct / 100.0)),
                     path=DPATH, iface=DIFACE)
        time.sleep(0.15)
        raw_after, _ = read_backlight_raw()
        if raw_after is not None and raw_before is not None:
            want = round(raw_max * pct / 100.0)
            if abs(raw_after - want) <= max(2, raw_max // 200):
                return pct, "dde"

    # 兜底：logind（无需 root）
    bl = backlight_dir()
    if not bl or raw_max is None:
        raise RuntimeError("找不到背光设备")
    path = session_dbus_path()
    if not path:
        raise RuntimeError("无法定位登录会话，背光调节失败")
    value = int(round(raw_max * pct / 100.0))
    rc, msg = run(["busctl", "call", "org.freedesktop.login1", path,
                   "org.freedesktop.login1.Session", "SetBrightness", "ssu",
                   "backlight", os.path.basename(bl), str(value)])
    if rc != 0:
        raise RuntimeError("设置背光失败：%s" % msg)
    return pct, "logind"


def laptop_brightness_pct():
    """内屏当前亮度百分比：优先读内核背光（实时准确），回退到 DDE 属性。"""
    raw, mx = read_backlight_raw()
    if raw is not None and mx:
        return max(0, min(100, int(round(raw * 100.0 / mx))))
    laptop, _ = pick(list_monitors())
    if laptop and laptop.brightness is not None:
        return max(0, min(100, int(round(laptop.brightness * 100))))
    return None


def autostart_enabled():
    return os.path.exists(AUTOSTART_FILE)


def exec_target():
    return INSTALL_PATH if os.path.exists(INSTALL_PATH) else os.path.abspath(__file__)


def set_autostart(enable):
    if enable:
        os.makedirs(os.path.dirname(AUTOSTART_FILE), exist_ok=True)
        py = sys.executable or "/usr/bin/python3"
        content = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=%s\n"
            "Comment=开机自动应用上次的屏幕布局与亮度\n"
            'Exec="%s" "%s" --apply\n'
            "X-GNOME-Autostart-Delay=6\n"
            "Terminal=false\n"
            "NoDisplay=true\n" % (APP_NAME, py, exec_target())
        )
        with open(AUTOSTART_FILE, "w", encoding="utf-8") as fh:
            fh.write(content)
        return True
    if os.path.exists(AUTOSTART_FILE):
        os.remove(AUTOSTART_FILE)
    return False


def install_service():
    """创建并启用用户级服务：登录自动启动，异常退出自动拉起，手动退出不再拉起。"""
    os.makedirs(os.path.dirname(SERVICE_FILE), exist_ok=True)
    py = sys.executable or "/usr/bin/python3"
    content = (
        "[Unit]\n"
        "Description=双屏助手（后台常驻）\n"
        "After=graphical-session.target\n"
        "\n"
        "[Service]\n"
        "Type=simple\n"
        "Environment=DUAL_DISPLAY_SERVICE=1\n"
        'ExecStart="%s" "%s" --tray\n'
        "Restart=always\n"
        "RestartSec=5\n"
        "RestartPreventExitStatus=0\n"
        "\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    ) % (py, exec_target())
    with open(SERVICE_FILE, "w", encoding="utf-8") as fh:
        fh.write(content)
    run(["systemctl", "--user", "daemon-reload"])
    run(["systemctl", "--user", "enable", SERVICE_NAME])
    return SERVICE_FILE


def install_launcher():
    os.makedirs(BIN_DIR, exist_ok=True)
    os.makedirs(APPS_DIR, exist_ok=True)
    src = os.path.abspath(__file__)
    if src != INSTALL_PATH:
        shutil.copy2(src, INSTALL_PATH)
    os.chmod(INSTALL_PATH, 0o755)
    py = sys.executable or "/usr/bin/python3"
    ensure_icon()
    content = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name={name}\n"
        "Comment=双屏布局与内屏息屏快速切换\n"
        'Exec="{py}" "{path}"\n'
        "Icon={icon}\n"
        "Terminal=false\n"
        "Categories=Settings;HardwareSettings;\n"
        "StartupNotify=true\n"
    ).format(name=APP_NAME, py=py, path=INSTALL_PATH, icon=ICON_NAME)
    with open(DESKTOP_FILE, "w", encoding="utf-8") as fh:
        fh.write(content)
    install_service()
    run(["update-desktop-database", APPS_DIR])
    return INSTALL_PATH, DESKTOP_FILE


def headless_apply():
    cfg = load_config()
    mode = cfg.get("mode")
    if not mode:
        return
    try:
        apply_layout(mode, tuple(cfg.get("size") or []))
        if cfg.get("brightness") is not None:
            set_brightness_pct(cfg["brightness"], save=False)
        ext_pct = cfg.get("ext_brightness")
        if ext_pct:
            _, ext = pick(list_monitors())
            if ext is not None and mode != "laptop-only":
                set_output_brightness(ext.name, ext_pct)
    except Exception:
        pass


# ---------------------------------------------------------------- 外接屏亮度 / EDID
def set_output_brightness(name, pct):
    """外接屏软件调光（xrandr --brightness，10% 为下限，避免全黑）。"""
    val = max(0.10, min(1.0, float(pct) / 100.0))
    rc, msg = run(["xrandr", "--output", name, "--brightness", "%.2f" % val])
    if rc != 0:
        raise RuntimeError(msg or "xrandr 调光失败")
    return val


def output_brightness_map():
    """读取每个输出当前的 xrandr 亮度系数。"""
    rc, out = run(["xrandr", "--verbose"])
    if rc != 0:
        return {}
    res, cur = {}, None
    for line in out.splitlines():
        head = re.match(r"^(\S+)\s+connected", line)
        if head:
            cur = head.group(1)
            continue
        if cur:
            m = re.search(r"Brightness:\s*([\d.]+)", line)
            if m:
                try:
                    res[cur] = float(m.group(1))
                except ValueError:
                    pass
                cur = None
    return res


def _hex_blocks(text):
    """从 xrandr --props 输出中取出每个输出的 EDID 十六进制串。"""
    result, name, collecting, chunks = {}, None, False, []
    for raw in text.splitlines():
        head = re.match(r"^(\S+)\s+connected", raw)
        if head:
            if name and chunks:
                result[name] = "".join(chunks)
            name, collecting, chunks = head.group(1), False, []
            continue
        if not raw.strip():
            continue
        if raw.startswith((" ", "\t")):
            if re.match(r"^\s+EDID:", raw):
                collecting = True
                continue
            if collecting:
                body = raw.strip()
                if re.fullmatch(r"[0-9a-fA-F]+", body):
                    chunks.append(body)
                else:
                    collecting = False
            continue
        if name and chunks:
            result[name] = "".join(chunks)
        name, collecting, chunks = None, False, []
    if name and chunks:
        result[name] = "".join(chunks)
    return result


def decode_edid(hexstr):
    try:
        data = bytes.fromhex(hexstr)
    except ValueError:
        return {}
    if len(data) < 128 or data[:8] != b"\x00\xff\xff\xff\xff\xff\xff\x00":
        return {}

    info = {}
    mfg = (data[8] << 8) | data[9]
    vendor = "".join(chr(((mfg >> shift) & 0x1F) + 64) for shift in (10, 5, 0))
    if vendor.isalpha():
        info["vendor"] = vendor
    info["product"] = "0x%04X" % (data[10] | (data[11] << 8))

    serial = data[12] | (data[13] << 8) | (data[14] << 16) | (data[15] << 24)
    if serial:
        info["serial"] = str(serial)

    year, week = data[17] + 1990, data[16]
    if 1990 <= year <= 2100:
        info["year"] = year
        info["week"] = week if 0 < week <= 53 else None

    if data[21] and data[22]:
        info["width_mm"] = data[21] * 10
        info["height_mm"] = data[22] * 10
    info["edid_version"] = "%d.%d" % (data[18], data[19])

    for i in range(54, min(len(data), 126), 18):
        desc = data[i:i + 18]
        if desc[0] or desc[1]:
            continue
        text = desc[5:18].split(b"\x0a")[0].decode("ascii", "ignore").strip(" \x00")
        if not text or set(text) <= {"F", "0", " "}:
            continue
        tag = desc[3]
        if tag == 0xFC:
            info["model"] = text
        elif tag == 0xFF:
            info["serial_str"] = text
        elif tag == 0xFE:
            info["note"] = text
    return info


def edid_map():
    rc, out = run(["xrandr", "--props"])
    if rc != 0:
        return {}
    return {name: decode_edid(hexstr) for name, hexstr in _hex_blocks(out).items()}


# ---------------------------------------------------------------- 托盘图标
ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">
  <rect x="1" y="1" width="62" height="62" rx="15" fill="#0081ff"/>
  <rect x="11.5" y="15.5" width="41" height="26" rx="4" fill="none" stroke="#ffffff" stroke-width="3.4"/>
  <rect x="28" y="44.5" width="8" height="3.6" fill="#ffffff"/>
  <rect x="19" y="48.5" width="26" height="3.4" rx="1.7" fill="#ffffff"/>
  <path d="M34.6 21.2a7.6 7.6 0 1 0 7.6 7.6 6.1 6.1 0 1 1-7.6-7.6z" fill="#ffffff"/>
</svg>
"""

SNI_XML = """<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="WindowId" type="i" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="IconPixmap" type="a(iiay)" access="read"/>
    <property name="OverlayIconName" type="s" access="read"/>
    <property name="OverlayIconPixmap" type="a(iiay)" access="read"/>
    <property name="AttentionIconName" type="s" access="read"/>
    <property name="AttentionIconPixmap" type="a(iiay)" access="read"/>
    <property name="AttentionMovieName" type="s" access="read"/>
    <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
    <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
    <signal name="NewTitle"/>
    <signal name="NewIcon"/>
    <signal name="NewAttentionIcon"/>
    <signal name="NewOverlayIcon"/>
    <signal name="NewMenu"/>
    <signal name="NewToolTip"/>
    <signal name="NewStatus"><arg type="s"/></signal>
  </interface>
</node>"""

MENU_XML = """<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
    <method name="GetLayout">
      <arg type="i" direction="in"/>
      <arg type="i" direction="in"/>
      <arg type="as" direction="in"/>
      <arg type="u" direction="out"/>
      <arg type="(ia{sv}av)" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg type="ai" direction="in"/>
      <arg type="as" direction="in"/>
      <arg type="a(ia{sv})" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg type="i" direction="in"/>
      <arg type="s" direction="in"/>
      <arg type="v" direction="out"/>
    </method>
    <method name="Event">
      <arg type="i" direction="in"/>
      <arg type="s" direction="in"/>
      <arg type="v" direction="in"/>
      <arg type="u" direction="in"/>
    </method>
    <method name="EventGroup">
      <arg type="a(isvu)" direction="in"/>
      <arg type="ai" direction="out"/>
    </method>
    <method name="AboutToShow">
      <arg type="i" direction="in"/>
      <arg type="b" direction="out"/>
    </method>
    <method name="AboutToShowGroup">
      <arg type="ai" direction="in"/>
      <arg type="ai" direction="out"/>
      <arg type="ai" direction="out"/>
    </method>
    <signal name="ItemsPropertiesUpdated">
      <arg type="a(ia{sv})"/>
      <arg type="a(ias)"/>
    </signal>
    <signal name="LayoutUpdated">
      <arg type="u"/>
      <arg type="i"/>
    </signal>
  </interface>
</node>"""


def icon_surface(size):
    """用 cairo 直接画出图标（48/128 等位图，供托盘 IconPixmap 与主题使用）。"""
    import cairo
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    ctx = cairo.Context(surf)
    ctx.scale(size / 64.0, size / 64.0)

    def rounded(x, y, w, h, r):
        ctx.new_sub_path()
        ctx.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        ctx.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
        ctx.close_path()

    ctx.set_source_rgb(0.0, 0.505, 1.0)
    rounded(1, 1, 62, 62, 15)
    ctx.fill()

    ctx.set_line_width(3.4)
    ctx.set_source_rgb(1, 1, 1)
    rounded(11.5, 15.5, 41, 26, 4)
    ctx.stroke()
    ctx.rectangle(28, 44.5, 8, 3.6)
    ctx.fill()
    rounded(19, 48.5, 26, 3.4, 1.7)
    ctx.fill()

    # 新月：表示"息屏"
    ctx.arc(34.0, 28.9, 7.4, 0, 2 * math.pi)
    ctx.fill()
    ctx.set_operator(cairo.OPERATOR_CLEAR)
    ctx.arc(36.9, 25.9, 6.0, 0, 2 * math.pi)
    ctx.fill()
    ctx.set_operator(cairo.OPERATOR_OVER)
    surf.flush()
    return surf


_PIXMAP_CACHE = {}


def icon_pixmap(size):
    """返回 SNI 需要的 ARGB32（网络字节序）像素数据。"""
    if size not in _PIXMAP_CACHE:
        surf = icon_surface(size)
        raw = bytes(surf.get_data())
        argb = bytearray(len(raw))
        argb[0::4] = raw[3::4]
        argb[1::4] = raw[2::4]
        argb[2::4] = raw[1::4]
        argb[3::4] = raw[0::4]
        _PIXMAP_CACHE[size] = bytes(argb)
    return _PIXMAP_CACHE[size]


_SCENE_PIXBUF_CACHE = {}


def scene_pixbuf(kind, size=28):
    """一键场景示意图：笔记本 + 外接屏，灰色表示断电/息屏。"""
    key = (kind, size)
    if key in _SCENE_PIXBUF_CACHE:
        return _SCENE_PIXBUF_CACHE[key]
    import cairo
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    ctx = cairo.Context(surf)
    ctx.scale(size / 64.0, size / 64.0)
    ctx.set_line_width(2.6)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)

    def colors(active):
        if active:
            return (1.0, 1.0, 1.0), (0.13, 0.13, 0.13)
        return (0.93, 0.93, 0.93), (0.62, 0.64, 0.66)

    def draw_laptop(active):
        fill, stroke = colors(active)
        ctx.set_source_rgb(*fill)
        ctx.rectangle(5, 20, 24, 16)
        ctx.fill()
        ctx.set_source_rgb(*stroke)
        ctx.rectangle(5, 20, 24, 16)
        ctx.stroke()
        ctx.move_to(2, 38)
        ctx.line_to(32, 38)
        ctx.line_to(29, 42)
        ctx.line_to(5, 42)
        ctx.close_path()
        ctx.stroke()

    def draw_monitor(active, top):
        fill, stroke = colors(active)
        ctx.set_source_rgb(*fill)
        ctx.rectangle(34, top, 25, 18)
        ctx.fill()
        ctx.set_source_rgb(*stroke)
        ctx.rectangle(34, top, 25, 18)
        ctx.stroke()
        ctx.move_to(46.5, top + 18)
        ctx.line_to(46.5, top + 25)
        ctx.stroke()
        ctx.move_to(38.5, top + 25)
        ctx.line_to(54.5, top + 25)
        ctx.stroke()

    states = {
        "mirror": (True, True, 12),
        "mirror-off": (False, True, 12),
        "extend": (True, True, 17),
        "ext": (False, True, 12),
        "laptop": (True, False, 12),
        "restore": (True, True, 12),
    }
    laptop_on, monitor_on, top = states.get(kind, (True, True, 12))
    draw_laptop(laptop_on)
    draw_monitor(monitor_on, top)
    surf.flush()
    pixbuf = Gdk.pixbuf_get_from_surface(surf, 0, 0, size, size)
    _SCENE_PIXBUF_CACHE[key] = pixbuf
    return pixbuf


def ensure_icon():
    """把图标写入用户图标主题目录（SVG + 多种尺寸 PNG + index.theme）。"""
    root = os.path.join(HOME, ".local", "share", "icons", "hicolor")
    os.makedirs(ICON_DIR, exist_ok=True)
    if not os.path.exists(ICON_FILE):
        with open(ICON_FILE, "w", encoding="utf-8") as fh:
            fh.write(ICON_SVG)
    for size in (24, 48, 128, 256):
        d = os.path.join(root, "%dx%d" % (size, size), "apps")
        os.makedirs(d, exist_ok=True)
        png = os.path.join(d, ICON_NAME + ".png")
        if not os.path.exists(png):
            try:
                icon_surface(size).write_to_png(png)
            except Exception:  # noqa: BLE001
                pass
    idx = os.path.join(root, "index.theme")
    if not os.path.exists(idx) and os.path.exists("/usr/share/icons/hicolor/index.theme"):
        try:
            shutil.copy2("/usr/share/icons/hicolor/index.theme", idx)
        except OSError:
            pass
    run(["gtk-update-icon-cache", "-f", "-t", root])
    return ICON_FILE


class TrayIcon:
    """StatusNotifierItem（SNI）+ dbusmenu，用于 DDE 任务栏托盘。"""

    def __init__(self, win):
        self.win = win
        self.revision = 1
        self.registered = False
        self.error = ""
        self.tooltip_body = ""
        self.menu = self._build_menu()
        self.menu_by_id = {it["id"]: it for it in self.menu}

        self.conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)

        node = Gio.DBusNodeInfo.new_for_xml(SNI_XML)
        self.conn.register_object(TRAY_PATH, node.lookup_interface("org.kde.StatusNotifierItem"),
                                  self._sni_call, self._sni_get, None)
        mnode = Gio.DBusNodeInfo.new_for_xml(MENU_XML)
        self.conn.register_object(MENU_PATH, mnode.lookup_interface("com.canonical.dbusmenu"),
                                  self._menu_call, self._menu_get, None)

        self.owner_id = None
        self._register_with_watcher()

    # -------- 注册
    def _register_with_watcher(self):
        # 始终用「会话总线唯一名 + 路径」注册，避免曾用固定 bus name 注册
        # 在重启后留下第二个托盘图标。
        # SNI 规范：传对象路径时 watcher 会自动用发送方的唯一总线名，
        # 不能直接把 ":1.x/StatusNotifierItem" 当服务名传。
        targets = [TRAY_PATH, TRAY_BUS]
        for target in targets:
            if target == TRAY_BUS and self.owner_id is None:
                self.owner_id = Gio.bus_own_name_on_connection(
                    self.conn, TRAY_BUS, Gio.BusNameOwnerFlags.NONE, None, None)
            try:
                self.conn.call_sync(
                    "org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher",
                    "org.kde.StatusNotifierWatcher", "RegisterStatusNotifierItem",
                    GLib.Variant("(s)", (target,)), None,
                    Gio.DBusCallFlags.NONE, 3000, None)
                self.registered = True
                return True
            except GLib.Error as exc:
                self.error = exc.message
        return False

    def _build_menu(self):
        win = self.win
        return [
            {"id": 1, "label": "显示主窗口", "cb": win.show_from_tray},
            {"id": 2, "type": "separator"},
            {"id": 3, "label": "复制 + 内屏息屏", "cb": lambda: win.tray_apply("mirror", 0)},
            {"id": 4, "label": "双屏扩展", "cb": lambda: win.tray_apply("extend-h", 50)},
            {"id": 5, "label": "仅外接屏", "cb": lambda: win.tray_apply("ext-only", 0)},
            {"id": 6, "label": "仅笔记本屏（外屏断电）",
             "cb": lambda: win.tray_apply("laptop-only", 50)},
            {"id": 7, "label": "恢复正常", "cb": lambda: win.tray_apply("mirror", 50)},
            {"id": 8, "type": "separator"},
            {"id": 9, "label": "开机自动应用", "toggle": autostart_enabled,
             "cb": win.tray_toggle_autostart},
            {"id": 10, "type": "separator"},
            {"id": 11, "label": "退出", "cb": win.quit_app},
        ]

    # -------- SNI
    def _sni_get(self, _conn, _sender, _path, _iface, prop):
        if prop == "Category":
            return GLib.Variant("s", "ApplicationStatus")
        if prop == "Id":
            return GLib.Variant("s", "dual-display-assistant")
        if prop == "Title":
            return GLib.Variant("s", APP_NAME)
        if prop == "Status":
            return GLib.Variant("s", "Active")
        if prop == "WindowId":
            return GLib.Variant("i", 0)
        if prop == "IconName":
            return GLib.Variant("s", ICON_NAME)
        if prop == "IconPixmap":
            return GLib.Variant("a(iiay)", [(22, 22, icon_pixmap(22)),
                                            (48, 48, icon_pixmap(48))])
        if prop in ("OverlayIconPixmap", "AttentionIconPixmap"):
            return GLib.Variant("a(iiay)", [])
        if prop in ("OverlayIconName", "AttentionIconName", "AttentionMovieName"):
            return GLib.Variant("s", "")
        if prop == "ToolTip":
            return GLib.Variant("(sa(iiay)ss)",
                                (ICON_NAME, [(22, 22, icon_pixmap(22))],
                                 APP_NAME, self.tooltip_body))
        if prop == "ItemIsMenu":
            return GLib.Variant("b", False)
        if prop == "Menu":
            return GLib.Variant("o", MENU_PATH)
        if prop == "IconThemePath":
            return GLib.Variant("as", [os.path.join(HOME, ".local", "share", "icons")])
        return None

    def _sni_call(self, _conn, _sender, _path, _iface, method, _params, invocation):
        if method in ("Activate", "SecondaryActivate"):
            GLib.idle_add(self._later, self.win.show_from_tray)
        invocation.return_value(None)

    def _later(self, func):
        func()
        return False

    # -------- dbusmenu
    def _menu_get(self, _conn, _sender, _path, _iface, prop):
        if prop == "Version":
            return GLib.Variant("u", 3)
        if prop == "TextDirection":
            return GLib.Variant("s", "ltr")
        if prop == "Status":
            return GLib.Variant("s", "normal")
        if prop == "IconThemePath":
            return GLib.Variant("as", [os.path.join(HOME, ".local", "share", "icons")])
        return None

    def _item_props(self, item):
        if item.get("type") == "separator":
            return {"type": GLib.Variant("s", "separator")}
        props = {
            "label": GLib.Variant("s", item["label"]),
            "enabled": GLib.Variant("b", True),
            "visible": GLib.Variant("b", True),
        }
        if item.get("toggle"):
            props["toggle-type"] = GLib.Variant("s", "checkbox")
            props["toggle-state"] = GLib.Variant("i", 1 if item["toggle"]() else 0)
        return props

    def _node(self, iid):
        if iid == 0:
            props = {"children-display": GLib.Variant("s", "submenu")}
            # 注意：av 元素直接放 GVariant，PyGObject 会自动包一层 v；
            # 若再套 GLib.Variant("v", ...) 会变成 v(v(...))，Qt 侧解析失败导致空菜单。
            children = [self._node(it["id"]) for it in self.menu]
            return GLib.Variant("(ia{sv}av)", (0, props, children))
        item = self.menu_by_id.get(iid)
        props = self._item_props(item) if item else {}
        return GLib.Variant("(ia{sv}av)", (iid, props, []))

    def _menu_call(self, _conn, _sender, _path, _iface, method, params, invocation):
        if method == "GetLayout":
            invocation.return_value(GLib.Variant.new_tuple(
                GLib.Variant("u", self.revision), self._node(0)))
        elif method == "GetGroupProperties":
            ids, _names = params.unpack()
            out = []
            for iid in ids:
                if iid == 0:
                    props = {"children-display": GLib.Variant("s", "submenu")}
                else:
                    item = self.menu_by_id.get(iid)
                    if not item:
                        continue
                    props = self._item_props(item)
                out.append(GLib.Variant("(ia{sv})", (iid, props)))
            arr = GLib.Variant.new_array(GLib.VariantType("(ia{sv})"), out)
            invocation.return_value(GLib.Variant.new_tuple(arr))
        elif method == "GetProperty":
            iid, name = params.unpack()
            item = self.menu_by_id.get(iid)
            props = self._item_props(item) if item else {}
            invocation.return_value(
                GLib.Variant("(v)", (props.get(name, GLib.Variant("s", "")),)))
        elif method == "AboutToShow":
            self.bump_layout()
            invocation.return_value(GLib.Variant("(b)", (False,)))
        elif method == "AboutToShowGroup":
            invocation.return_value(GLib.Variant("(aiai)", ([], [])))
        elif method == "Event":
            iid, event_id, _data, _ts = params.unpack()
            if event_id == "clicked":
                item = self.menu_by_id.get(iid)
                if item and item.get("cb"):
                    GLib.idle_add(self._later, item["cb"])
            invocation.return_value(None)
        elif method == "EventGroup":
            invocation.return_value(GLib.Variant("(ai)", ([],)))
        else:
            invocation.return_value(None)

    # -------- 对外
    def bump_layout(self):
        self.revision += 1
        try:
            self.conn.emit_signal(None, MENU_PATH, "com.canonical.dbusmenu", "LayoutUpdated",
                                  GLib.Variant("(ui)", (self.revision, 0)))
        except (GLib.Error, TypeError):
            pass

    def set_tooltip(self, body):
        if body == self.tooltip_body:
            return
        self.tooltip_body = body
        try:
            self.conn.emit_signal(None, TRAY_PATH, "org.kde.StatusNotifierItem", "NewToolTip",
                                  GLib.Variant("()", ()))
        except (GLib.Error, TypeError):
            pass
        self.bump_layout()

    def reconnect(self):
        """DDE 托盘在休眠唤醒后会重建，重新注册才能让图标重新出现。"""
        ok = self._register_with_watcher()
        if ok:
            try:
                self.conn.emit_signal(None, TRAY_PATH, "org.kde.StatusNotifierItem", "NewIcon",
                                      GLib.Variant("()", ()))
                self.conn.emit_signal(None, TRAY_PATH, "org.kde.StatusNotifierItem", "NewStatus",
                                      GLib.Variant("(s)", ("Active",)))
            except (GLib.Error, TypeError):
                pass
            self.bump_layout()
        return ok

    def destroy(self):
        try:
            self.conn.emit_signal(None, TRAY_PATH, "org.kde.StatusNotifierItem", "NewStatus",
                                  GLib.Variant("(s)", ("Passive",)))
            if self.owner_id is not None:
                Gio.bus_unown_name(self.owner_id)
        except (GLib.Error, TypeError):
            pass


# ---------------------------------------------------------------- 界面
class DisplayAssistant(Gtk.ApplicationWindow):
    def __init__(self, app):
        Gtk.ApplicationWindow.__init__(self, application=app, title=APP_NAME)
        self.set_default_size(1060, 800)
        self._loading = False
        self._mons = []
        self._laptop = None
        self._ext = None
        self._edid = {}
        self._out_bright = {}
        self._info_target = "laptop"
        self.tray = None
        self._pending_confirm = None
        self._hide_hinted = False
        self._res_id = None
        self._last_ext_connected = None
        self._display_bus = None
        self._display_sig = None
        self._preview_sig = None
        self._preview_live = True
        self._preview_tiles = {}
        self._preview_key = None
        self.connect("delete-event", self._on_delete)
        self.connect("show", self._on_window_show)
        self.connect("hide", self._on_window_hide)
        self.connect("destroy", self._on_window_destroy)
        self._watch_display_bus()

        header = Gtk.HeaderBar()
        header.set_show_close_button(True)
        header.set_title(APP_NAME)
        self.header = header

        self.set_titlebar(header)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        outer.set_margin_top(12)
        outer.set_margin_bottom(12)
        outer.set_margin_start(20)
        outer.set_margin_end(20)
        scroll.add(outer)
        self.add(scroll)

        outer.add(self._build_monitors_section())
        outer.add(self._build_scenes_section())
        outer.add(self._build_preview_section())

        columns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        columns.set_homogeneous(True)
        columns.pack_start(self._build_settings_section(), True, True, 0)
        columns.pack_start(self._build_info_section(), True, True, 0)
        outer.add(columns)

        outer.add(self._build_log_section())

        self.refresh(False)
        self.log("就绪：" + self._summary(current_mode(self._mons)))
        self.log("提示：两块屏的亮度可分别拖动调节；复制模式下内屏亮度到 0 即“息屏”但仍在输出。")

    # ---------------- 组件
    def _section(self, title, subtitle=None):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl = Gtk.Label(xalign=0)
        lbl.set_markup("<span weight='bold' size='large'>%s</span>" % GLib.markup_escape_text(title))
        head.pack_start(lbl, False, False, 0)
        if subtitle:
            sub = Gtk.Label(label=subtitle, xalign=0)
            sub.get_style_context().add_class("muted")
            head.pack_start(sub, False, False, 0)
        box.add(head)
        return box

    def _panel(self, title):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.get_style_context().add_class("surface")
        lbl = Gtk.Label(label=title, xalign=0)
        lbl.get_style_context().add_class("section-title")
        box.pack_start(lbl, False, False, 0)
        return box

    def _build_monitors_section(self):
        sec = self._section("🖥️ 显示器", "两块屏可分别调节亮度")
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        row.set_homogeneous(True)
        self.card_laptop = self._make_card("笔记本内屏", True)
        self.card_ext = self._make_card("外接显示器", False)
        row.pack_start(self.card_laptop["box"], True, True, 0)
        row.pack_start(self.card_ext["box"], True, True, 0)
        sec.add(row)
        return sec

    def _make_card(self, role, is_laptop):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.get_style_context().add_class("card")

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        name_lbl = Gtk.Label(label="—", xalign=0)
        name_lbl.get_style_context().add_class("h1")
        role_lbl = Gtk.Label(label=role)
        role_lbl.get_style_context().add_class("badge")
        head.pack_start(name_lbl, False, False, 0)
        head.pack_end(role_lbl, False, False, 0)

        meta = Gtk.Label(label="正在检测…", xalign=0)
        meta.get_style_context().add_class("muted")
        meta.set_ellipsize(Pango.EllipsizeMode.END)

        box.pack_start(head, False, False, 0)
        box.pack_start(meta, False, False, 0)
        box.pack_start(Gtk.Separator(), False, False, 4)

        brow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        icon = Gtk.Image.new_from_icon_name("display-brightness-symbolic", Gtk.IconSize.BUTTON)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0 if is_laptop else 10, 100, 1)
        scale.set_draw_value(False)
        scale.set_hexpand(True)
        value = Gtk.Label(label="—")
        value.set_width_chars(5)
        value.set_xalign(1)
        value.get_style_context().add_class("val")
        brow.pack_start(icon, False, False, 0)
        brow.pack_start(scale, True, True, 0)
        brow.pack_start(value, False, False, 0)
        box.pack_start(brow, False, False, 0)

        hint = Gtk.Label(label="", xalign=0)
        hint.get_style_context().add_class("muted")
        box.pack_start(hint, False, False, 0)

        scale.connect("value-changed", self._on_card_scale_changed, is_laptop)
        scale.connect("button-release-event", self._on_card_scale_released, is_laptop)

        return {"box": box, "name": name_lbl, "role": role_lbl, "meta": meta,
                "scale": scale, "value": value, "hint": hint, "is_laptop": is_laptop}

    def _build_scenes_section(self):
        sec = self._section("⚡ 一键场景")
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.set_homogeneous(True)
        for title, desc, mode, pct, icon in SCENES:
            btn = Gtk.Button()
            btn.get_style_context().add_class("scene")
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            img = Gtk.Image.new_from_pixbuf(scene_pixbuf(icon))
            t = Gtk.Label(label=title, xalign=0)
            t.get_style_context().add_class("h2")
            t.set_ellipsize(Pango.EllipsizeMode.END)
            head.pack_start(img, False, False, 0)
            head.pack_start(t, False, False, 0)
            d = Gtk.Label(label=desc, xalign=0)
            d.get_style_context().add_class("muted")
            d.set_line_wrap(True)
            box.pack_start(head, False, False, 0)
            box.pack_start(d, False, False, 0)
            btn.add(box)
            btn.connect("clicked", self._on_scene, mode, pct, title)
            row.pack_start(btn, True, True, 0)
        sec.add(row)
        return sec

    def _build_settings_section(self):
        panel = self._panel("🎛️ 显示与布局")

        grid = Gtk.Grid(column_spacing=12, row_spacing=10)
        grid.attach(self._label("🧩 显示布局"), 0, 0, 1, 1)
        self.mode_combo = Gtk.ComboBoxText()
        for mid, label, _desc in MODE_LABELS:
            self.mode_combo.append(mid, label)
        self.mode_combo.set_hexpand(True)
        grid.attach(self.mode_combo, 1, 0, 1, 1)

        grid.attach(self._label("📐 分辨率"), 0, 1, 1, 1)
        self.res_combo = Gtk.ComboBoxText()
        self.res_combo.set_hexpand(True)
        self.res_combo.connect("changed", self._on_res_changed)
        grid.attach(self.res_combo, 1, 1, 1, 1)

        grid.attach(self._label("🚀 开机自动应用"), 0, 2, 1, 1)
        self.auto_switch = Gtk.Switch()
        self.auto_switch.set_halign(Gtk.Align.START)
        self.auto_switch.set_hexpand(False)
        self.auto_switch.connect("state-set", self._on_autostart)
        grid.attach(self.auto_switch, 1, 2, 1, 1)

        hint = Gtk.Label(label="登录后自动恢复当前布局与两块屏的亮度", xalign=0)
        hint.get_style_context().add_class("muted")
        hint.set_line_wrap(True)
        grid.attach(hint, 1, 3, 1, 1)

        grid.attach(self._label("📦 应用菜单"), 0, 4, 1, 1)
        self.install_btn = Gtk.Button(label="安装到应用菜单")
        self.install_btn.connect("clicked", self._on_install)
        grid.attach(self.install_btn, 1, 4, 1, 1)

        grid.attach(self._label("☀️ 内屏快捷"), 0, 5, 1, 1)
        lp = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        lp.get_style_context().add_class("linked")
        for text, val in (("息屏", 0), ("25%", 25), ("50%", 50), ("100%", 100)):
            b = Gtk.Button(label=text)
            b.connect("clicked", self._on_preset, True, val)
            lp.pack_start(b, True, True, 0)
        grid.attach(lp, 1, 5, 1, 1)

        grid.attach(self._label("🌗 外屏快捷"), 0, 6, 1, 1)
        ep = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        ep.get_style_context().add_class("linked")
        for text, val in (("30%", 30), ("50%", 50), ("75%", 75), ("100%", 100)):
            b = Gtk.Button(label=text)
            b.connect("clicked", self._on_preset, False, val)
            ep.pack_start(b, True, True, 0)
        grid.attach(ep, 1, 6, 1, 1)

        panel.add(grid)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.apply_btn = Gtk.Button(label="立即应用")
        self.apply_btn.get_style_context().add_class("suggested-action")
        self.apply_btn.connect("clicked", self._on_apply)
        actions.pack_end(self.apply_btn, False, False, 0)
        panel.add(actions)
        return panel

    def _build_info_section(self):
        panel = self._panel("🔍 面板规格")

        switcher = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        switcher.get_style_context().add_class("linked")
        self.info_btn_laptop = Gtk.ToggleButton(label="笔记本内屏")
        self.info_btn_ext = Gtk.ToggleButton(label="外接显示器")
        self.info_btn_laptop.set_active(True)
        self.info_btn_laptop.connect("toggled", self._on_info_toggle, "laptop")
        self.info_btn_ext.connect("toggled", self._on_info_toggle, "ext")
        switcher.pack_start(self.info_btn_laptop, True, True, 0)
        switcher.pack_start(self.info_btn_ext, True, True, 0)
        panel.pack_start(switcher, False, False, 0)

        self.info_grid = Gtk.Grid(column_spacing=14, row_spacing=5)
        panel.pack_start(self.info_grid, False, False, 0)
        return panel

    def _on_info_toggle(self, btn, target):
        if self._loading or not btn.get_active():
            return
        self._info_target = target
        other = self.info_btn_ext if target == "laptop" else self.info_btn_laptop
        if other.get_active():
            other.set_active(False)
        self._render_info()

    def _render_info(self):
        for child in list(self.info_grid.get_children()):
            self.info_grid.remove(child)

        mon = self._laptop if self._info_target == "laptop" else self._ext
        if mon is None:
            lbl = Gtk.Label(label="未检测到该显示器", xalign=0)
            lbl.get_style_context().add_class("muted")
            self.info_grid.attach(lbl, 0, 0, 2, 1)
            self.info_grid.show_all()
            return

        edid = self._edid.get(mon.name, {})
        vendor = edid.get("vendor") or mon.manufacturer or "—"
        model = edid.get("model") or mon.model or "—"
        serial = edid.get("serial_str") or edid.get("serial") or "—"

        date = "—"
        if edid.get("year"):
            date = "%d 年" % edid["year"]
            if edid.get("week"):
                date += " 第 %d 周" % edid["week"]

        w_mm = edid.get("width_mm") or mon.mm_width
        h_mm = edid.get("height_mm") or mon.mm_height
        if w_mm and h_mm:
            inch = math.hypot(w_mm, h_mm) / 25.4
            size = "%.1f × %.1f cm · %.1f 英寸" % (w_mm / 10.0, h_mm / 10.0, inch)
            ppi = math.hypot(mon.width, mon.height) / inch if inch and mon.width else 0
        else:
            size, ppi = "—", 0

        interface = "eDP 内置" if mon.is_laptop else re.sub(r"-\d+$", "", mon.name)
        rows = [
            ("型号", model),
            ("厂商", vendor),
            ("序列号", serial),
            ("生产日期", date),
            ("面板尺寸", size),
            ("当前模式", "%d × %d @ %.0f Hz" % (mon.width, mon.height, mon.refresh_rate or 0)),
            ("像素密度", "%.0f PPI" % ppi if ppi else "—"),
            ("接口", interface),
            ("EDID 版本", edid.get("edid_version", "—")),
            ("位置 / 状态", "(%d, %d) · %s" % (mon.x, mon.y, "已启用" if mon.enabled else "已关闭")),
        ]

        for idx, (key, val) in enumerate(rows):
            kl = Gtk.Label(label=key, xalign=0)
            kl.get_style_context().add_class("key")
            vl = Gtk.Label(label=str(val), xalign=0)
            vl.get_style_context().add_class("val")
            vl.set_ellipsize(Pango.EllipsizeMode.END)
            vl.set_max_width_chars(26)
            vl.set_selectable(True)
            self.info_grid.attach(kl, 0, idx, 1, 1)
            self.info_grid.attach(vl, 1, idx, 1, 1)
        self.info_grid.show_all()

    def _build_log_section(self):
        sec = self._section("📋 操作记录")
        self.log_buf = Gtk.TextBuffer()
        view = Gtk.TextView(buffer=self.log_buf)
        view.set_editable(False)
        view.set_cursor_visible(False)
        view.set_monospace(True)
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        view.set_left_margin(10)
        view.set_right_margin(10)
        view.set_top_margin(8)
        view.set_bottom_margin(8)
        view.get_style_context().add_class("logview")
        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sw.set_min_content_height(96)
        sw.get_style_context().add_class("logbox")
        sw.add(view)
        sec.add(sw)
        return sec

    # ---------------- 实时画面
    def _build_preview_section(self):
        sec = self._section("📺 实时画面", "实时查看每块屏幕正在显示的内容")

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        live_lbl = Gtk.Label(label="实时刷新", xalign=0)
        live_lbl.get_style_context().add_class("h2")
        controls.pack_start(live_lbl, False, False, 0)
        self.preview_switch = Gtk.Switch()
        self.preview_switch.set_active(True)
        self.preview_switch.connect("state-set", self._on_preview_toggle)
        controls.pack_start(self.preview_switch, False, False, 0)

        rate_lbl = Gtk.Label(label="刷新频率", xalign=0)
        rate_lbl.get_style_context().add_class("h2")
        controls.pack_start(rate_lbl, False, False, 0)
        self.preview_rate = Gtk.ComboBoxText()
        for rid, label, _ms in PREVIEW_RATES:
            self.preview_rate.append(rid, label)
        self.preview_rate.set_active_id("2")
        self.preview_rate.connect("changed", self._on_preview_rate)
        controls.pack_start(self.preview_rate, False, False, 0)

        snap = Gtk.Button(label="立即截取")
        snap.connect("clicked", self._on_preview_snap)
        controls.pack_end(snap, False, False, 0)
        sec.add(controls)

        self.preview_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        sec.add(self.preview_box)

        hint = Gtk.Label(
            label="复制模式下两屏画面相同；扩展模式分别显示各自区域。暂停后仍可点「立即截取」查看一次。",
            xalign=0)
        hint.get_style_context().add_class("muted")
        hint.set_line_wrap(True)
        sec.add(hint)
        return sec

    def _preview_monitors(self):
        return [m for m in self._mons
                if m.connected and m.enabled and m.width > 0 and m.height > 0]

    def _preview_size(self, mon):
        w = PREVIEW_TILE_W
        h = int(round(w * mon.height / mon.width)) if mon.width else 203
        return w, max(120, min(h, PREVIEW_TILE_H_MAX))

    def _sync_preview_tiles(self):
        mons = self._preview_monitors()
        key = tuple((m.name, m.width, m.height, m.x, m.y) for m in mons)
        if key == self._preview_key:
            for tile in self._preview_tiles.values():
                self._render_preview_tile(tile)
            return
        self._preview_key = key
        for child in list(self.preview_box.get_children()):
            self.preview_box.remove(child)
        self._preview_tiles = {}
        if not mons:
            lbl = Gtk.Label(label="当前没有可预览的屏幕（可能已断电或未连接）", xalign=0)
            lbl.get_style_context().add_class("muted")
            self.preview_box.pack_start(lbl, True, True, 0)
            self.preview_box.show_all()
            return
        for mon in mons:
            frame = Gtk.Frame()
            frame.get_style_context().add_class("preview-frame")
            body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            img = Gtk.Image()
            w, h = self._preview_size(mon)
            img.set_size_request(w, h)
            img.set_halign(Gtk.Align.CENTER)
            img.get_style_context().add_class("preview-image")
            meta = Gtk.Label(label="%s · %d×%d · (%d, %d)" % (
                mon.name, mon.width, mon.height, mon.x, mon.y), xalign=0)
            meta.get_style_context().add_class("preview-meta")
            meta.set_ellipsize(Pango.EllipsizeMode.END)
            body.pack_start(img, False, False, 0)
            body.pack_start(meta, False, False, 0)
            frame.add(body)
            self.preview_box.pack_start(frame, True, True, 0)
            tile = {"image": img, "meta": meta, "mon": mon, "size": (w, h)}
            self._preview_tiles[mon.name] = tile
            self._render_preview_tile(tile)
        self.preview_box.show_all()

    def _render_preview_tile(self, tile):
        mon = tile["mon"]
        w, h = tile["size"]
        root = Gdk.get_default_root_window()
        pixbuf = None
        if root is not None:
            try:
                pixbuf = Gdk.pixbuf_get_from_window(root, mon.x, mon.y, mon.width, mon.height)
            except (GLib.Error, TypeError):
                pixbuf = None
        if pixbuf is None:
            blank = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, w, h)
            blank.fill(0x000000ff)
            tile["image"].set_from_pixbuf(blank)
            tile["meta"].set_label("%s · 画面捕获失败" % mon.name)
            return
        scaled = pixbuf.scale_simple(w, h, GdkPixbuf.InterpType.BILINEAR)
        if scaled is not None:
            tile["image"].set_from_pixbuf(scaled)
        tile["meta"].set_label("%s · %d×%d · (%d, %d)" % (
            mon.name, mon.width, mon.height, mon.x, mon.y))

    def _preview_interval(self):
        active = self.preview_rate.get_active_id()
        for rid, _label, ms in PREVIEW_RATES:
            if rid == active:
                return ms
        return 500

    def _preview_start(self):
        if self._preview_sig is not None or not self._preview_live or not self.get_visible():
            return
        self._preview_sig = GLib.timeout_add(self._preview_interval(), self._preview_tick)
        self._preview_tick()

    def _preview_stop(self):
        if self._preview_sig is not None:
            GLib.source_remove(self._preview_sig)
            self._preview_sig = None

    def _preview_tick(self):
        if not self._preview_live or not self.get_visible():
            self._preview_sig = None
            return False
        self._sync_preview_tiles()
        return True

    def _on_preview_toggle(self, _switch, state):
        self._preview_live = state
        if state:
            self._preview_start()
        else:
            self._preview_stop()
        self.log("实时画面：%s" % ("开启" if state else "暂停"))
        return False

    def _on_preview_rate(self, _combo):
        if self._preview_sig is not None:
            self._preview_stop()
            self._preview_start()

    def _on_preview_snap(self, _btn):
        self._sync_preview_tiles()
        self.log("已抓取当前各屏幕画面")

    def _on_window_show(self, *_args):
        self._preview_start()

    def _on_window_hide(self, *_args):
        self._preview_stop()

    def _on_window_destroy(self, *_args):
        self._preview_stop()

    def _label(self, text):
        lbl = Gtk.Label(label=text, xalign=0)
        lbl.get_style_context().add_class("h2")
        return lbl

    # ---------------- 热插拔
    def _watch_display_bus(self):
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            self._display_sig = bus.signal_subscribe(
                SVC, DIFACE, "PropertiesChanged", DPATH, None,
                Gio.DBusSignalFlags.NONE, self._on_display_props, None)
            self._display_bus = bus
        except (GLib.Error, AttributeError):
            self._display_bus = None
            self._display_sig = None

    def _on_display_props(self, _conn, _sender, _path, _iface,
                          _signal, params, _data):
        try:
            _name, changed, invalidated = params.unpack()
        except (ValueError, TypeError):
            return
        if "Monitors" not in changed and "Monitors" not in invalidated:
            return
        GLib.timeout_add_seconds(2, self._after_hotplug)

    def _after_hotplug(self):
        self.refresh(False)
        now = bool(self._ext is not None and self._ext.connected)
        if self._last_ext_connected is None:
            self._last_ext_connected = now
            return False
        if now == self._last_ext_connected:
            return False
        self._last_ext_connected = now
        if now:
            cfg = load_config()
            if cfg.get("mode") and cfg.get("mode") != "laptop-only":
                headless_apply()
                self.refresh(False)
                self.log("检测到外接屏接入，已自动恢复保存的布局与亮度")
            else:
                self.log("检测到外接屏接入（当前配置仅用内屏，未自动切换）")
        else:
            self.log("检测到外接屏断开")
        return False

    # ---------------- 托盘
    def attach_tray(self):
        try:
            ensure_icon()
            tray = TrayIcon(self)
        except Exception as exc:  # noqa: BLE001
            self.log("✗ 托盘创建失败：%s" % exc)
            GLib.timeout_add_seconds(5, self._retry_tray)
            return
        if not tray.registered:
            self.log("✗ 托盘注册失败：%s" % (tray.error or "未知原因"))
            GLib.timeout_add_seconds(5, self._retry_tray)
            return
        self.tray = tray
        self.log("已驻留任务栏托盘：左键打开窗口，右键快速切换；关闭窗口后继续后台运行。")
        self.update_tray()

    def _retry_tray(self):
        if self.tray is None:
            self.attach_tray()
        return False

    def reconnect_after_resume(self):
        """系统唤醒后：刷新状态、重新注册托盘、恢复保存的布局与亮度。"""
        self.log("检测到系统唤醒：重新连接托盘并恢复显示配置")
        self.refresh(False)
        if self.tray is not None and not self.tray.reconnect():
            self.tray.destroy()
            self.tray = None
        if self.tray is None:
            self.attach_tray()
        headless_apply()
        self.refresh(False)

    def _on_delete(self, *_args):
        if self.tray is not None:
            self.hide()
            return True
        return False

    def show_from_tray(self):
        self.show_all()
        self.present()

    def tray_apply(self, mode, pct):
        self._apply(mode, pct, "托盘菜单")

    def tray_toggle_autostart(self):
        enabled = set_autostart(not autostart_enabled())
        self.log("开机自动应用：%s" % ("已开启" if enabled else "已关闭"))
        self.refresh(False)
        self.update_tray()

    def quit_app(self):
        if self.tray is not None:
            self.tray.destroy()
            self.tray = None
        app = self.get_application()
        if os.environ.get("DUAL_DISPLAY_SERVICE"):
            rc, _msg = run(["systemctl", "--user", "stop", SERVICE_NAME], timeout=5)
            if rc == 0:
                return
        if app is not None:
            app.quit()

    def update_tray(self):
        if self.tray is None:
            return
        self.tray.set_tooltip(self._summary(current_mode(self._mons)))

    # ---------------- 日志
    def log(self, msg):
        stamp = time.strftime("%H:%M:%S")
        self.log_buf.insert(self.log_buf.get_end_iter(), "[%s] %s\n" % (stamp, msg))
        GLib.idle_add(self._scroll_log)

    def _scroll_log(self):
        view = self.log_buf.get_text(self.log_buf.get_start_iter(),
                                     self.log_buf.get_end_iter(), False)
        if view.count("\n") > 200:
            self.log_buf.delete(self.log_buf.get_start_iter(),
                                self.log_buf.get_iter_at_line(100))
        return False

    # ---------------- 刷新
    def refresh(self, verbose):
        self._loading = True
        try:
            self._mons = list_monitors()
            self._laptop, self._ext = pick(self._mons)
            self._edid = edid_map()
            layout = current_mode(self._mons)
            self._update_cards()
            self._update_mode_combo(layout)
            self._update_res_combo()
            self._render_info()
            self._sync_preview_tiles()
            self.auto_switch.set_active(autostart_enabled())
            self.header.set_subtitle(self._summary(layout))
            if os.path.exists(DESKTOP_FILE):
                self.install_btn.set_label("已在应用菜单中")
                self.install_btn.set_sensitive(False)
            self.update_tray()
        finally:
            self._loading = False
        if verbose:
            self.log("已刷新：" + self._summary(current_mode(self._mons)))

    def _summary(self, layout):
        parts = []
        if self._laptop:
            parts.append(self._laptop.name)
        if self._ext:
            parts.append(self._ext.name)
        label = dict((m[0], m[1]) for m in MODE_LABELS).get(layout, layout)
        lap = laptop_brightness_pct()
        if lap is not None:
            parts.append("内屏 %d%%" % lap)
        if self._ext and self._ext.enabled:
            parts.append("外屏 %d%%" % int(round(self._out_bright.get(self._ext.name, 1.0) * 100)))
        return " · ".join(parts + [label])

    def _update_cards(self):
        out = self._out_bright = output_brightness_map()
        for card, mon in ((self.card_laptop, self._laptop), (self.card_ext, self._ext)):
            ctx = card["box"].get_style_context()
            if mon is None:
                ctx.remove_class("card")
                ctx.add_class("card-off")
                card["name"].set_text("未接入")
                card["meta"].set_text("—")
                card["value"].set_text("—")
                card["hint"].set_text("")
                card["scale"].set_sensitive(False)
                continue
            ctx.remove_class("card-off")
            ctx.add_class("card")
            card["name"].set_text(mon.name)
            state = "已启用" if mon.enabled else ("已断电" if not mon.connected else "已关闭")
            card["meta"].set_text("%d×%d · %.0f Hz · %s · 位置 (%d, %d)" % (
                mon.width, mon.height, mon.refresh_rate or 0, state, mon.x, mon.y))
            if not mon.connected and not mon.enabled:
                pct = int(round(out.get(mon.name, 1.0) * 100))
                card["hint"].set_text("已断电 · 点「恢复正常」重新启用")
            elif mon.is_laptop:
                pct = laptop_brightness_pct()
                pct = 0 if pct is None else pct
                card["hint"].set_text("硬件背光 · 调到 0% 即内屏息屏")
            else:
                pct = int(round(out.get(mon.name, 1.0) * 100))
                card["hint"].set_text("软件调光（xrandr）· 下限 10%")
            card["scale"].set_sensitive(mon.enabled)
            card["scale"].set_value(pct)
            card["value"].set_text("%d%%" % pct)

    def _update_mode_combo(self, layout):
        if layout in [m[0] for m in MODE_LABELS]:
            self.mode_combo.set_active_id(layout)
        else:
            self.mode_combo.set_active_id("mirror")

    def _update_res_combo(self):
        table = xrandr_modes()
        modes = []
        if self._laptop and self._ext:
            ext_modes = table.get(self._ext.name, [])
            for size in table.get(self._laptop.name, []):
                if size in ext_modes:
                    modes.append(size)
        elif self._laptop:
            modes = list(table.get(self._laptop.name, []))
        elif self._ext:
            modes = list(table.get(self._ext.name, []))

        self.res_combo.remove_all()
        seen = set()
        for w, h in modes:
            key = "%dx%d" % (w, h)
            if key in seen:
                continue
            seen.add(key)
            self.res_combo.append(key, "%d × %d" % (w, h))
        target = self._res_id
        if not target:
            saved = load_config().get("size")
            if saved:
                target = "%dx%d" % tuple(saved)
        if target and self.res_combo.set_active_id(target):
            pass
        elif modes:
            self.res_combo.set_active(0)
            self._res_id = self.res_combo.get_active_id()

    # ---------------- 交互
    def _on_res_changed(self, combo):
        if not self._loading:
            self._res_id = combo.get_active_id()

    def _on_card_scale_changed(self, scale, is_laptop):
        card = self.card_laptop if is_laptop else self.card_ext
        card["value"].set_text("%d%%" % int(round(scale.get_value())))

    def _on_card_scale_released(self, scale, _event, is_laptop):
        if self._loading:
            return False
        self._apply_monitor_brightness(is_laptop, int(round(scale.get_value())))
        return False

    def _apply_monitor_brightness(self, is_laptop, pct):
        try:
            if is_laptop:
                real, how = set_brightness_pct(pct, save=True)
                self.log("内屏亮度 → %d%%（%s）" %
                         (int(round(real)), "DDE" if how == "dde" else "logind 兜底"))
                self._remember(brightness=int(pct))
            elif self._ext is not None:
                set_output_brightness(self._ext.name, pct)
                self.log("外接屏亮度 → %d%%（软件调光）" % pct)
                self._remember(ext_brightness=int(pct))
        except Exception as exc:  # noqa: BLE001
            self.log("✗ 亮度设置失败：%s" % exc)
        self.refresh(False)

    def _on_preset(self, _btn, is_laptop, value):
        self._apply_monitor_brightness(is_laptop, value)

    def _on_scene(self, _btn, mode, pct, title):
        self.mode_combo.set_active_id(mode)
        self._apply(mode, pct, "场景「%s」" % title)

    def _on_apply(self, _btn):
        mode = self.mode_combo.get_active_id() or "mirror"
        pct = int(round(self.card_laptop["scale"].get_value()))
        self._apply(mode, pct, "立即应用")

    def _apply(self, mode, pct, source):
        size = None
        if self.res_combo.get_active_id():
            w, h = self.res_combo.get_active_id().split("x")
            size = (int(w), int(h))
        if size is None:
            saved = load_config().get("size")
            if saved:
                size = tuple(saved)
        before = self._capture_state()
        label = dict((m[0], m[1]) for m in MODE_LABELS).get(mode, mode)
        self.log("%s：%s%s" % (source, label, "" if size is None else " @ %dx%d" % size))
        try:
            apply_layout(mode, size)
        except Exception as exc:  # noqa: BLE001
            self.log("✗ %s" % exc)
            self.refresh(False)
            return
        # 内屏关闭时调背光无意义，但仍记录意图
        try:
            if mode != "ext-only":
                set_brightness_pct(pct, save=True)
                self.log("内屏亮度 → %d%%" % pct)
            ext_pct = load_config().get("ext_brightness")
            if self._ext is not None and mode != "laptop-only" and ext_pct:
                set_output_brightness(self._ext.name, ext_pct)
                self.log("外接屏亮度 → %d%%" % ext_pct)
        except Exception as exc:  # noqa: BLE001
            self.log("✗ 亮度设置失败：%s" % exc)
        after = self._capture_state()
        after["mode"] = mode
        after["size"] = list(size) if size else None
        after["brightness"] = pct
        self.log("已应用，请在 %d 秒内确认保留..." % CONFIRM_SECONDS)
        self._begin_confirm(before, after, label)

    def _remember(self, **kwargs):
        cfg = load_config()
        cfg.update({k: v for k, v in kwargs.items() if v is not None})
        save_config(cfg)

    def _capture_state(self):
        """记录当前布局、分辨率和两屏亮度，用于超时后还原。"""
        self.refresh(False)
        mode = current_mode(self._mons)
        if mode not in [m[0] for m in MODE_LABELS]:
            mode = load_config().get("mode") or "mirror"
        size = [self._laptop.width, self._laptop.height] if self._laptop else None
        brightness = laptop_brightness_pct()
        ext_pct = None
        if self._ext is not None:
            ext_pct = int(round(self._out_bright.get(self._ext.name, 1.0) * 100))
        return {"mode": mode, "size": size, "brightness": brightness,
                "ext_brightness": ext_pct}

    def _restore_state(self, state):
        apply_layout(state.get("mode", "mirror"),
                     tuple(state["size"]) if state.get("size") else None)
        if state.get("brightness") is not None:
            set_brightness_pct(state["brightness"], save=True)
        if state.get("ext_brightness") and state.get("mode") != "laptop-only":
            _laptop, ext = pick(list_monitors())
            if ext is not None:
                set_output_brightness(ext.name, state["ext_brightness"])

    def _begin_confirm(self, before, after, title):
        self._finish_confirm(True, quiet=True)
        visible = self.get_visible()
        dialog = Gtk.Dialog(title="确认显示设置",
                            parent=self if visible else None,
                            flags=Gtk.DialogFlags.MODAL if visible else 0)
        dialog.set_deletable(False)
        dialog.add_button("还原设置", Gtk.ResponseType.REJECT)
        dialog.add_button("确认保留", Gtk.ResponseType.ACCEPT)
        content = dialog.get_content_area()
        content.set_spacing(8)
        content.set_margin_top(18)
        content.set_margin_bottom(14)
        content.set_margin_start(20)
        content.set_margin_end(20)

        label = Gtk.Label(label="已切换到「%s」，是否保留此设置？" % title)
        label.set_line_wrap(True)
        label.set_max_width_chars(42)
        countdown = Gtk.Label(label="%d 秒后未确认将自动还原" % CONFIRM_SECONDS)
        countdown.get_style_context().add_class("muted")
        content.pack_start(label, False, False, 0)
        content.pack_start(countdown, False, False, 0)

        pending = {"dialog": dialog, "before": before, "after": after,
                   "timer": None, "countdown": countdown, "remaining": CONFIRM_SECONDS}
        self._pending_confirm = pending

        def tick():
            if self._pending_confirm is not pending:
                return False
            pending["remaining"] -= 1
            left = pending["remaining"]
            if left <= 0:
                self._finish_confirm(False, reason="超时")
                return False
            countdown.set_text("%d 秒后未确认将自动还原" % left)
            return True

        pending["timer"] = GLib.timeout_add_seconds(1, tick)
        dialog.connect("response", self._on_confirm_response)
        dialog.show_all()

    def _on_confirm_response(self, _dialog, response):
        self._finish_confirm(response == Gtk.ResponseType.ACCEPT)

    def _finish_confirm(self, commit, reason=None, quiet=False):
        pending = self._pending_confirm
        if pending is None:
            return
        self._pending_confirm = None
        if pending["timer"] is not None:
            GLib.source_remove(pending["timer"])
        pending["dialog"].destroy()
        target = pending["after"] if commit else pending["before"]
        if not commit:
            try:
                self._restore_state(target)
            except Exception as exc:  # noqa: BLE001
                self.log("✗ 还原失败：%s" % exc)
        self._remember(mode=target["mode"], size=target["size"],
                       brightness=target["brightness"],
                       ext_brightness=target["ext_brightness"])
        self.refresh(False)
        if not quiet:
            if commit:
                self.log("✓ 已保留设置：" + self._summary(current_mode(self._mons)))
            else:
                self.log("↩ 已还原到切换前的设置%s" %
                         ("（%s）" % reason if reason else ""))

    def _on_autostart(self, switch, state):
        if self._loading:
            return False
        try:
            enabled = set_autostart(state)
            self.log("开机自动应用：%s" % ("已开启" if enabled else "已关闭"))
        except OSError as exc:
            self.log("✗ 写入自启动项失败：%s" % exc)
            return False
        return False

    def _on_install(self, _btn):
        try:
            app_path, desk = install_launcher()
            self.install_btn.set_label("已安装")
            self.install_btn.set_sensitive(False)
            self.log("已安装到应用菜单：%s" % desk)
            if autostart_enabled():
                set_autostart(True)
            self.log("可从开始菜单搜索「%s」启动，路径 %s" % (APP_NAME, app_path))
        except OSError as exc:
            self.log("✗ 安装失败：%s" % exc)


class AssistantApp(Gtk.Application):
    def __init__(self, hidden=False):
        Gtk.Application.__init__(self, application_id=APP_ID)
        self._hidden = hidden
        self._win = None
        self._sleep_bus = None
        self._sleep_sig = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            self._sleep_sig = bus.signal_subscribe(
                "org.freedesktop.login1", "org.freedesktop.login1.Manager",
                "PrepareForSleep", "/org/freedesktop/login1", None,
                Gio.DBusSignalFlags.NONE, self._on_prepare_for_sleep, None)
            self._sleep_bus = bus
        except (GLib.Error, AttributeError):
            self._sleep_bus = None
            self._sleep_sig = None

    def do_shutdown(self):
        try:
            if self._sleep_bus is not None and self._sleep_sig is not None:
                self._sleep_bus.signal_unsubscribe(self._sleep_sig)
        finally:
            Gtk.Application.do_shutdown(self)

    def _on_prepare_for_sleep(self, _conn, _sender, _path, _iface,
                              _signal, params, _data):
        try:
            sleeping, = params.unpack()
        except (ValueError, TypeError):
            return
        if not sleeping:
            GLib.timeout_add_seconds(5, self._after_resume)

    def _after_resume(self):
        if self._win is not None:
            self._win.reconnect_after_resume()
        return False

    def do_activate(self):
        win = self._win or self.get_active_window()
        if win is None:
            win = DisplayAssistant(self)
            self._win = win
            win.attach_tray()
        if self._hidden:
            win.hide()
            if autostart_enabled():
                GLib.timeout_add_seconds(3, self._startup_apply)
        else:
            win.show_all()
            win.present()

    def _startup_apply(self):
        headless_apply()
        if self._win is not None:
            self._win.refresh(False)
        return False


def main():
    if "--version" in sys.argv[1:]:
        print("%s %s" % (APP_NAME, __version__))
        return 0
    if "--apply" in sys.argv[1:]:
        headless_apply()
        return 0
    if "--install" in sys.argv[1:]:
        app_path, desk = install_launcher()
        print("程序: %s\n菜单项: %s" % (app_path, desk))
        return 0

    if "--tray" in sys.argv[1:]:
        rc, _msg = run(["busctl", "--user", "status", APP_ID], timeout=5)
        if rc == 0:
            return 0

    provider = Gtk.CssProvider()
    provider.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    app = AssistantApp(hidden="--tray" in sys.argv[1:])
    return app.run([sys.argv[0]] + [a for a in sys.argv[1:] if not a.startswith("--")])


if __name__ == "__main__":
    sys.exit(main())
