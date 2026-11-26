#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""双屏助手 Windows 版 —— 纯标准库实现（tkinter + ctypes）

功能：
  1. 枚举本机显示器，识别/指定内屏
  2. 复制 / 左右扩展 / 上下扩展 / 仅外接屏 / 仅内屏
  3. 内屏亮度（WMI）与外接屏亮度（DDC/CI，dxva2）
  4. 切换后 12 秒确认，超时自动还原
  5. 托盘驻留、开机自启、配置持久化

限制：
  - Windows 的“复制”依赖显卡驱动对 clone mode 的支持，部分机型只能做到同分辨率同位置
  - 外接屏亮度需要显示器支持 DDC/CI；不支持时会提示并记录日志
"""

import ctypes
import json
import os
import subprocess
import sys
import time
import tkinter as tk
from ctypes import wintypes
from tkinter import messagebox, ttk

APP_NAME = "双屏助手"
VERSION = "1.0.0"
CONFIRM_SECONDS = 12
IS_WIN = os.name == "nt"

CONFIG_DIR = os.path.join(
    os.environ.get("APPDATA", os.path.expanduser("~")), "dual-display-assistant")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
STARTUP_DIR = os.path.join(
    os.environ.get("APPDATA", ""), "Microsoft", "Windows",
    "Start Menu", "Programs", "Startup")
STARTUP_FILE = os.path.join(STARTUP_DIR, "双屏助手.lnk")
LEGACY_STARTUP_FILE = os.path.join(STARTUP_DIR, "dual-display-assistant.bat")
ICON_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.ico")

MODE_LABELS = [
    ("mirror", "复制（镜像）"),
    ("extend-h", "扩展（左右）"),
    ("extend-v", "扩展（上下）"),
    ("ext-only", "仅外接屏"),
    ("laptop-only", "仅笔记本屏"),
]
SCENES = [
    ("复制 + 内屏息屏", "两屏同画面，内屏不发光", "mirror", 0),
    ("双屏扩展", "左右拼接，内屏 50%", "extend-h", 50),
    ("仅外接屏", "内屏断电，只用外接屏", "ext-only", 0),
    ("仅笔记本屏", "外接屏断电，不显示", "laptop-only", 50),
    ("恢复正常", "复制模式，内屏 50%", "mirror", 50),
]

# ---------------------------------------------------------------- Win32 结构
DM_POSITION = 0x00000020
DM_PELSWIDTH = 0x00080000
DM_PELSHEIGHT = 0x00100000
DM_DISPLAYFREQUENCY = 0x00400000

CDS_UPDATEREGISTRY = 0x01
CDS_GLOBAL = 0x08
CDS_SET_PRIMARY = 0x10
CDS_RESET = 0x40000000
DISP_CHANGE_SUCCESSFUL = 0

DISPLAY_DEVICE_ATTACHED_TO_DESKTOP = 0x01
ENUM_CURRENT_SETTINGS = -1


class POINTL(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class DMPrint(ctypes.Structure):
    _fields_ = [(n, ctypes.c_short) for n in (
        "dmOrientation", "dmPaperSize", "dmPaperLength", "dmPaperWidth",
        "dmScale", "dmCopies", "dmDefaultSource", "dmPrintQuality")]


class DMDisplay(ctypes.Structure):
    _fields_ = [("dmPosition", POINTL),
                ("dmDisplayOrientation", wintypes.DWORD),
                ("dmDisplayFixedOutput", wintypes.DWORD)]


class DMUnion(ctypes.Union):
    _fields_ = [("print", DMPrint), ("display", DMDisplay)]


class DEVMODEW(ctypes.Structure):
    _fields_ = [
        ("dmDeviceName", ctypes.c_wchar * 32),
        ("dmSpecVersion", wintypes.WORD),
        ("dmDriverVersion", wintypes.WORD),
        ("dmSize", wintypes.WORD),
        ("dmDriverExtra", wintypes.WORD),
        ("dmFields", wintypes.DWORD),
        ("dmUnion", DMUnion),
        ("dmColor", ctypes.c_short),
        ("dmDuplex", ctypes.c_short),
        ("dmYResolution", ctypes.c_short),
        ("dmTTOption", ctypes.c_short),
        ("dmCollate", ctypes.c_short),
        ("dmFormName", ctypes.c_wchar * 32),
        ("dmLogPixels", wintypes.WORD),
        ("dmBitsPerPel", wintypes.DWORD),
        ("dmPelsWidth", wintypes.DWORD),
        ("dmPelsHeight", wintypes.DWORD),
        ("dmDisplayFlags", wintypes.DWORD),
        ("dmDisplayFrequency", wintypes.DWORD),
        ("dmICMMethod", wintypes.DWORD),
        ("dmICMIntent", wintypes.DWORD),
        ("dmMediaType", wintypes.DWORD),
        ("dmDitherType", wintypes.DWORD),
        ("dmReserved1", wintypes.DWORD),
        ("dmReserved2", wintypes.DWORD),
        ("dmPanningWidth", wintypes.DWORD),
        ("dmPanningHeight", wintypes.DWORD),
    ]


class DISPLAY_DEVICEW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("DeviceName", ctypes.c_wchar * 32),
        ("DeviceString", ctypes.c_wchar * 128),
        ("StateFlags", wintypes.DWORD),
        ("DeviceID", ctypes.c_wchar * 128),
        ("DeviceKey", ctypes.c_wchar * 128),
    ]


class PHYSICAL_MONITOR(ctypes.Structure):
    _fields_ = [("hPhysicalMonitor", wintypes.HANDLE),
                ("szPhysicalMonitorDescription", ctypes.c_wchar * 128)]


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]


TRAY_GUID = GUID(0x8F3C2A10, 0x4B6D, 0x4E21,
                 (ctypes.c_ubyte * 8)(0x9A, 0x3F, 0x7C, 0x2E, 0x5D, 0x8B, 0x1A, 0x60))


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hwnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", ctypes.c_wchar * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", ctypes.c_wchar * 256),
        ("uTimeoutOrVersion", wintypes.UINT),
        ("szInfoTitle", ctypes.c_wchar * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wintypes.HICON),
    ]


class MSG(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("message", wintypes.UINT),
                ("wParam", wintypes.WPARAM), ("lParam", wintypes.LPARAM),
                ("time", wintypes.DWORD), ("pt", POINTL), ("lPrivate", wintypes.DWORD)]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", ctypes.c_void_p),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HANDLE),
                ("lpszMenuName", ctypes.c_wchar_p),
                ("lpszClassName", ctypes.c_wchar_p)]


# ---------------------------------------------------------------- API 绑定
if IS_WIN:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    dxva2 = ctypes.WinDLL("dxva2", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.EnumDisplayDevicesW.argtypes = [ctypes.c_wchar_p, wintypes.DWORD,
                                           ctypes.POINTER(DISPLAY_DEVICEW), wintypes.DWORD]
    user32.EnumDisplaySettingsW.argtypes = [ctypes.c_wchar_p, wintypes.DWORD,
                                            ctypes.POINTER(DEVMODEW), wintypes.DWORD]
    user32.ChangeDisplaySettingsExW.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(DEVMODEW),
                                                wintypes.HWND, wintypes.DWORD, wintypes.LPARAM]
    user32.ChangeDisplaySettingsExW.restype = ctypes.c_long
    user32.EnumDisplayMonitors.argtypes = [wintypes.HANDLE, wintypes.HANDLE,
                                           ctypes.c_void_p, wintypes.LPARAM]
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.c_void_p]
    user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_wchar_p]
    user32.LoadIconW.restype = wintypes.HICON
    user32.LoadImageW.argtypes = [wintypes.HINSTANCE, ctypes.c_wchar_p,
                                  wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.LoadImageW.restype = wintypes.HICON
    user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.PeekMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND,
                                    wintypes.UINT, wintypes.UINT, wintypes.UINT]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT,
                                      wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = wintypes.LPARAM
    kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE
    shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    shell32.Shell_NotifyIconW.restype = wintypes.BOOL
    dxva2.GetPhysicalMonitorsFromHMONITOR.argtypes = [wintypes.HMONITOR, wintypes.DWORD,
                                                      ctypes.POINTER(PHYSICAL_MONITOR)]
    dxva2.GetMonitorBrightness.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD),
                                           ctypes.POINTER(wintypes.DWORD),
                                           ctypes.POINTER(wintypes.DWORD)]
    dxva2.SetMonitorBrightness.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    dxva2.DestroyPhysicalMonitors.argtypes = [wintypes.DWORD, ctypes.POINTER(PHYSICAL_MONITOR)]
else:
    user32 = shell32 = dxva2 = kernel32 = None


# ---------------------------------------------------------------- 工具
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


def ps(command):
    """执行 PowerShell 命令并返回输出。"""
    try:
        p = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True, text=True, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)


# ---------------------------------------------------------------- 显示器
class Display:
    def __init__(self, name, desc, mode, primary=False, attached=True):
        self.name = name
        self.desc = desc
        self.width = mode.dmPelsWidth
        self.height = mode.dmPelsHeight
        self.freq = mode.dmDisplayFrequency
        self.x = mode.dmUnion.display.dmPosition.x
        self.y = mode.dmUnion.display.dmPosition.y
        self.primary = primary
        self.attached = attached

    @property
    def label(self):
        return "%s (%s)" % (self.desc or self.name, self.name)

    @property
    def size(self):
        return (self.width, self.height)


def current_mode(dev):
    dm = DEVMODEW()
    dm.dmSize = ctypes.sizeof(DEVMODEW)
    if not user32.EnumDisplaySettingsW(dev, ENUM_CURRENT_SETTINGS, ctypes.byref(dm), 0):
        return None
    return dm


def list_modes(dev):
    modes, seen, idx = [], set(), 0
    while idx < 400:
        dm = DEVMODEW()
        dm.dmSize = ctypes.sizeof(DEVMODEW)
        if not user32.EnumDisplaySettingsW(dev, idx, ctypes.byref(dm), 0):
            break
        key = (dm.dmPelsWidth, dm.dmPelsHeight)
        if key not in seen:
            seen.add(key)
            modes.append(key)
        idx += 1
    return modes


def list_displays():
    if not IS_WIN:
        return []
    result, idx = [], 0
    while idx < 32:
        dev = DISPLAY_DEVICEW()
        dev.cb = ctypes.sizeof(dev)
        if not user32.EnumDisplayDevicesW(None, idx, ctypes.byref(dev), 0):
            break
        if dev.StateFlags & DISPLAY_DEVICE_ATTACHED_TO_DESKTOP:
            mode = current_mode(dev.DeviceName)
            if mode is not None:
                result.append(Display(dev.DeviceName, dev.DeviceString, mode,
                                      bool(dev.StateFlags & 0x04),
                                      bool(dev.StateFlags & DISPLAY_DEVICE_ATTACHED_TO_DESKTOP)))
        idx += 1
    return result


def pick_displays(display_list, cfg=None):
    cfg = cfg if cfg is not None else load_config()
    laptop = next((d for d in display_list if d.name == cfg.get("internal_name")), None)
    if laptop is None:
        laptop = next((d for d in display_list if d.primary), display_list[0] if display_list else None)
    ext = next((d for d in display_list if d is not laptop and d.attached), None)
    return laptop, ext


def _apply_display(dev, width, height, x, y, primary=False, enable=True):
    dm = DEVMODEW()
    dm.dmSize = ctypes.sizeof(DEVMODEW)
    if not user32.EnumDisplaySettingsW(dev, ENUM_CURRENT_SETTINGS, ctypes.byref(dm), 0):
        return "无法读取 %s 的当前模式" % dev
    if not enable:
        dm.dmPelsWidth = 0
        dm.dmPelsHeight = 0
        dm.dmFields = DM_PELSWIDTH | DM_PELSHEIGHT
    else:
        dm.dmPelsWidth = int(width)
        dm.dmPelsHeight = int(height)
        dm.dmUnion.display.dmPosition.x = int(x)
        dm.dmUnion.display.dmPosition.y = int(y)
        dm.dmFields = DM_POSITION | DM_PELSWIDTH | DM_PELSHEIGHT
    flags = CDS_UPDATEREGISTRY | CDS_GLOBAL
    if primary:
        flags |= CDS_SET_PRIMARY
    rc = user32.ChangeDisplaySettingsExW(dev, ctypes.byref(dm), None, flags, 0)
    return None if rc == DISP_CHANGE_SUCCESSFUL else "应用 %s 失败（代码 %d）" % (dev, rc)


def apply_layout(mode, size=None, internal_name=None):
    displays = list_displays()
    laptop, ext = pick_displays(displays)
    if laptop is None:
        raise RuntimeError("未检测到显示器")
    if mode != "laptop-only" and ext is None:
        raise RuntimeError("未检测到外接显示器")
    w, h = size if size else (laptop.width, laptop.height)

    if mode == "mirror":
        steps = [(laptop, w, h, 0, 0, True, True), (ext, w, h, 0, 0, False, True)]
    elif mode == "extend-h":
        steps = [(laptop, w, h, 0, 0, True, True), (ext, w, h, laptop.width, 0, False, True)]
    elif mode == "extend-v":
        steps = [(laptop, w, h, 0, 0, True, True), (ext, w, h, 0, laptop.height, False, True)]
    elif mode == "ext-only":
        steps = [(ext, w, h, 0, 0, True, True), (laptop, w, h, 0, 0, False, False)]
    elif mode == "laptop-only":
        steps = [(laptop, w, h, 0, 0, True, True)]
        if ext is not None:
            steps.append((ext, ext.width, ext.height, ext.x, ext.y, False, False))
    else:
        raise RuntimeError("未知模式：%s" % mode)

    for dev, dw, dh, x, y, primary, enable in steps:
        err = _apply_display(dev.name, dw, dh, x, y, primary, enable)
        if err:
            raise RuntimeError(err)
    return mode


# ---------------------------------------------------------------- 亮度
def set_internal_brightness(pct):
    cmd = ("Get-CimInstance -Namespace root\\wmi -ClassName WmiMonitorBrightnessMethods "
           "| ForEach-Object { $_.WmiSetBrightness(1, %d) }" % int(pct))
    rc, out = ps(cmd)
    if rc != 0:
        raise RuntimeError("内屏亮度调整失败：%s" % out)
    return pct


def get_internal_brightness():
    rc, out = ps("(Get-CimInstance -Namespace root\\wmi -ClassName WmiMonitorBrightness "
                 "-ErrorAction SilentlyContinue | Select-Object -First 1).CurrentBrightness")
    if rc == 0 and out.strip().isdigit():
        return int(out.strip())
    return None


def _monitor_handles():
    """返回 {设备名: HMONITOR}。"""
    result = {}
    if not IS_WIN:
        return result

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD),
                    ("szDevice", ctypes.c_wchar * 32)]

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR,
                                     wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                                     wintypes.LPARAM)

    def callback(hmon, _hdc, _rect, _data):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(info)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            result[info.szDevice] = hmon
        return True

    cb = WNDENUMPROC(callback)
    user32.EnumDisplayMonitors(None, None, ctypes.cast(cb, ctypes.c_void_p), 0)
    return result


def set_external_brightness(dev_name, pct):
    hmon = _monitor_handles().get(dev_name)
    if not hmon:
        raise RuntimeError("找不到显示器句柄：%s" % dev_name)
    arr = (PHYSICAL_MONITOR * 1)()
    if not dxva2.GetPhysicalMonitorsFromHMONITOR(hmon, 1, arr):
        raise RuntimeError("显示器不支持 DDC/CI：%s" % dev_name)
    try:
        if not dxva2.SetMonitorBrightness(arr[0].hPhysicalMonitor, int(pct)):
            raise RuntimeError("DDC/CI 设置亮度被拒绝：%s" % dev_name)
    finally:
        dxva2.DestroyPhysicalMonitors(1, arr)
    return pct


def get_external_brightness(dev_name):
    hmon = _monitor_handles().get(dev_name)
    if not hmon:
        return None
    arr = (PHYSICAL_MONITOR * 1)()
    if not dxva2.GetPhysicalMonitorsFromHMONITOR(hmon, 1, arr):
        return None
    try:
        mn, cur, mx = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
        if not dxva2.GetMonitorBrightness(arr[0].hPhysicalMonitor,
                                          ctypes.byref(mn), ctypes.byref(cur), ctypes.byref(mx)):
            return None
        return int(round(cur.value * 100.0 / mx.value)) if mx.value else None
    finally:
        dxva2.DestroyPhysicalMonitors(1, arr)


# ---------------------------------------------------------------- 自启动
def _ps_quote(text):
    return str(text).replace("'", "''")


def autostart_enabled():
    return os.path.exists(STARTUP_FILE) or os.path.exists(LEGACY_STARTUP_FILE)


def set_autostart(enable):
    for path in (STARTUP_FILE, LEGACY_STARTUP_FILE):
        if os.path.exists(path):
            os.remove(path)
    if not enable:
        return False
    os.makedirs(STARTUP_DIR, exist_ok=True)
    pyw = sys.executable.replace("python.exe", "pythonw.exe")
    script = os.path.abspath(__file__)
    cmd = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s');"
        "$s.TargetPath='%s';"
        "$s.Arguments='\"%s\" --tray';"
        "$s.IconLocation='%s,0';"
        "$s.Save()"
    ) % (_ps_quote(STARTUP_FILE), _ps_quote(pyw),
         _ps_quote(script), _ps_quote(ICON_FILE))
    rc, out = ps(cmd)
    if rc != 0:
        with open(LEGACY_STARTUP_FILE, "w", encoding="utf-8") as fh:
            fh.write('@echo off\nstart "" "%s" "%s" --tray\n' % (pyw, script))
    return True


# ---------------------------------------------------------------- 托盘
class Tray:
    WM_TRAY = 0x0500

    def __init__(self, app):
        self.app = app
        self.hwnd = None
        self.nid = None
        self.wndproc_ref = None
        if not IS_WIN:
            return
        try:
            self._create()
        except Exception as exc:  # noqa: BLE001
            app.log("托盘创建失败：%s" % exc)

    def _create(self):
        WNDPROC = ctypes.WINFUNCTYPE(wintypes.LPARAM, wintypes.HWND,
                                     wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

        def wndproc(hwnd, msg, wparam, lparam):
            if msg == self.WM_TRAY and lparam in (0x0200, 0x0205):
                self.app.show_window()
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self.wndproc_ref = WNDPROC(wndproc)
        wc = WNDCLASSW()
        wc.lpfnWndProc = ctypes.cast(self.wndproc_ref, ctypes.c_void_p).value
        wc.hInstance = kernel32.GetModuleHandleW(None)
        wc.lpszClassName = "DualDisplayAssistantTray"
        user32.RegisterClassW(ctypes.byref(wc))
        self.hwnd = user32.CreateWindowExW(0, wc.lpszClassName, "tray", 0, 0, 0, 0, 0,
                                           wintypes.HWND(-3), None, wc.hInstance, None)
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(nid)
        nid.hwnd = self.hwnd
        nid.uID = 1
        nid.uFlags = 0x01 | 0x02 | 0x04 | 0x20  # NIF_MESSAGE | ICON | TIP | GUID
        nid.uCallbackMessage = self.WM_TRAY
        nid.hIcon = user32.LoadImageW(None, ICON_FILE, 1, 16, 16, 0x10) or \
            user32.LoadIconW(None, ctypes.c_wchar_p(32512))
        nid.szTip = APP_NAME
        nid.guidItem = TRAY_GUID
        # 用固定 GUID 先清掉上次异常退出可能残留的图标，再添加当前图标。
        shell32.Shell_NotifyIconW(0x02, ctypes.byref(nid))  # NIM_DELETE
        shell32.Shell_NotifyIconW(0x00, ctypes.byref(nid))  # NIM_ADD
        self.nid = nid
        self.app.root.after(50, self.poll)

    def poll(self):
        if self.hwnd:
            msg = MSG()
            while user32.PeekMessageW(ctypes.byref(msg), self.hwnd, 0, 0, 0x0001):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        self.app.root.after(50, self.poll)

    def destroy(self):
        if self.nid:
            shell32.Shell_NotifyIconW(0x02, ctypes.byref(self.nid))  # NIM_DELETE
            self.nid = None


# ---------------------------------------------------------------- 界面
class App:
    def __init__(self, hidden=False):
        self.hidden = hidden
        self.root = tk.Tk()
        self.root.title(APP_NAME)
        self.root.geometry("980x720")
        if os.path.exists(ICON_FILE):
            try:
                self.root.iconbitmap(ICON_FILE)
            except tk.TclError:
                pass
        self.cfg = load_config()
        self.displays = []
        self.laptop = None
        self.ext = None
        self.pending = None
        self.tray = None

        self._build()
        self.refresh()
        if hidden:
            self.root.withdraw()
        self.tray = Tray(self)
        if hidden and autostart_enabled():
            self.root.after(3000, self.startup_apply)
        self.root.protocol("WM_DELETE_WINDOW", self.hide_or_quit)

    # -------- 构建
    def _build(self):
        main = ttk.Frame(self.root, padding=12)
        main.pack(fill="both", expand=True)
        self.summary = tk.Label(main, text=APP_NAME, font=("Microsoft YaHei UI", 10))
        self.summary.pack(anchor="w", pady=(0, 8))

        cards = ttk.Frame(main)
        cards.pack(fill="x")
        self.card_laptop = self._card(cards, "🖥️ 笔记本内屏")
        self.card_ext = self._card(cards, "🖥️ 外接显示器")

        ttk.Label(main, text="⚡ 一键场景", font=("Microsoft YaHei UI", 11, "bold")).pack(
            anchor="w", pady=(12, 6))
        scenes = ttk.Frame(main)
        scenes.pack(fill="x")
        for i, (title, desc, mode, pct) in enumerate(SCENES):
            box = ttk.Frame(scenes, padding=6, relief="groove")
            box.grid(row=0, column=i, sticky="nsew", padx=3)
            scenes.columnconfigure(i, weight=1)
            ttk.Button(box, text=title, command=lambda m=mode, p=pct, t=title: self.scene(m, p, t)).pack(fill="x")
            ttk.Label(box, text=desc, foreground="#666").pack()

        settings = ttk.LabelFrame(main, text="🎛️ 显示与布局", padding=10)
        settings.pack(fill="x", pady=(12, 0))
        self.mode_var = tk.StringVar(value="mirror")
        ttk.Label(settings, text="🧩 显示布局").grid(row=0, column=0, sticky="w")
        self.mode_combo = ttk.Combobox(settings, textvariable=self.mode_var,
                                       values=[v for _k, v in MODE_LABELS], state="readonly")
        self.mode_combo.grid(row=0, column=1, sticky="ew", pady=3)

        self.res_var = tk.StringVar()
        ttk.Label(settings, text="📐 分辨率").grid(row=1, column=0, sticky="w")
        self.res_combo = ttk.Combobox(settings, textvariable=self.res_var, state="readonly")
        self.res_combo.grid(row=1, column=1, sticky="ew", pady=3)

        self.internal_var = tk.StringVar()
        ttk.Label(settings, text="💻 指定内屏").grid(row=2, column=0, sticky="w")
        self.internal_combo = ttk.Combobox(settings, textvariable=self.internal_var, state="readonly")
        self.internal_combo.bind("<<ComboboxSelected>>", self._on_internal_changed)
        self.internal_combo.grid(row=2, column=1, sticky="ew", pady=3)

        self.auto_var = tk.BooleanVar(value=autostart_enabled())
        ttk.Checkbutton(settings, text="🚀 开机自动应用", variable=self.auto_var,
                        command=self._on_autostart).grid(row=3, column=1, sticky="w", pady=3)
        settings.columnconfigure(1, weight=1)

        ttk.Button(main, text="立即应用", command=lambda: self.scene(
            dict((v, k) for k, v in MODE_LABELS).get(self.mode_var.get(), "mirror"),
            int(self.card_laptop["scale"].get()), "立即应用")).pack(anchor="e", pady=8)

        ttk.Label(main, text="📋 操作记录", font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w")
        self.log_text = tk.Text(main, height=8)
        self.log_text.pack(fill="both", expand=True)

    def _card(self, parent, title):
        frame = ttk.LabelFrame(parent, text=title, padding=8)
        frame.pack(side="left", fill="both", expand=True, padx=4)
        name = tk.Label(frame, text="—", font=("Microsoft YaHei UI", 10, "bold"))
        name.pack(anchor="w")
        meta = tk.Label(frame, text="—", foreground="#666")
        meta.pack(anchor="w")
        scale = tk.Scale(frame, from_=0, to=100, orient="horizontal", length=280,
                         showvalue=True)
        scale.pack(fill="x", pady=6)
        hint = tk.Label(frame, text="", foreground="#666")
        hint.pack(anchor="w")
        return {"frame": frame, "name": name, "meta": meta, "scale": scale, "hint": hint}

    # -------- 工具
    def log(self, msg):
        self.log_text.insert("end", "[%s] %s\n" % (time.strftime("%H:%M:%S"), msg))
        self.log_text.see("end")

    def show_window(self):
        self.root.deiconify()
        self.root.lift()

    def hide_or_quit(self):
        self.root.withdraw()

    def quit_app(self):
        if self.tray:
            self.tray.destroy()
        self.root.destroy()

    def _on_autostart(self):
        enabled = set_autostart(self.auto_var.get())
        self.log("开机自动应用：%s" % ("已开启" if enabled else "已关闭"))

    def _on_internal_changed(self, _event=None):
        cfg = load_config()
        cfg["internal_name"] = self.internal_var.get()
        save_config(cfg)
        self.cfg = cfg
        self.refresh()
        self.log("已指定内屏：%s" % self.internal_var.get())

    # -------- 刷新
    def refresh(self):
        self.displays = list_displays()
        self.laptop, self.ext = pick_displays(self.displays, load_config())
        self._render_card(self.card_laptop, self.laptop, True)
        self._render_card(self.card_ext, self.ext, False)

        names = [d.name for d in self.displays]
        self.internal_combo["values"] = names
        if self.laptop and self.laptop.name not in names:
            self.internal_var.set(self.laptop.name)
        elif self.laptop:
            self.internal_var.set(self.laptop.name)

        laptop, ext = self.laptop, self.ext
        modes = []
        if laptop and ext:
            common = set(list_modes(laptop.name)) & set(list_modes(ext.name))
            modes = sorted(common)
        elif laptop:
            modes = list_modes(laptop.name)
        self.res_combo["values"] = ["%dx%d" % s for s in modes]
        if modes:
            saved = tuple(load_config().get("size") or [])
            target = "%dx%d" % saved if saved in modes else "%dx%d" % modes[0]
            self.res_var.set(target)

        current = self._current_layout()
        self.mode_combo.set(dict((k, v) for k, v in MODE_LABELS).get(current, MODE_LABELS[0][1]))
        self.summary.config(text=" · ".join([d.name for d in self.displays] +
                                            [dict(MODE_LABELS).get(current, current)]))

    def _render_card(self, card, disp, is_laptop):
        if not disp:
            card["name"].config(text="未检测到")
            card["meta"].config(text="—")
            card["scale"].set(0)
            return
        card["name"].config(text=disp.desc or disp.name)
        card["meta"].config(text="%dx%d @ %dHz · (%d,%d)%s" % (
            disp.width, disp.height, disp.freq, disp.x, disp.y,
            " · 主屏" if disp.primary else ""))
        try:
            pct = get_internal_brightness() if is_laptop else get_external_brightness(disp.name)
            card["scale"].set(pct if pct is not None else 50)
        except Exception:  # noqa: BLE001
            card["scale"].set(50)
        card["hint"].config(text="WMI 硬件背光" if is_laptop else "DDC/CI 硬件调光（需显示器支持）")

    def _current_layout(self):
        laptop, ext = self.laptop, self.ext
        if not laptop:
            return "unknown"
        if ext and ext.width:
            if ext.x == laptop.x and ext.y == laptop.y:
                return "mirror"
            return "extend-v" if ext.y else "extend-h"
        return "laptop-only"

    def _snapshot(self):
        cfg = load_config()
        pct = get_internal_brightness()
        ext_pct = get_external_brightness(self.ext.name) if self.ext else None
        return {
            "mode": self._current_layout(),
            "size": [self.laptop.width, self.laptop.height] if self.laptop else None,
            "brightness": pct,
            "ext_brightness": ext_pct,
            "internal_name": cfg.get("internal_name"),
        }

    def _restore(self, state):
        apply_layout(state.get("mode", "mirror"),
                     tuple(state["size"]) if state.get("size") else None,
                     state.get("internal_name"))
        if state.get("brightness") is not None:
            set_internal_brightness(state["brightness"])
        if state.get("ext_brightness") is not None and self.ext:
            try:
                set_external_brightness(self.ext.name, state["ext_brightness"])
            except Exception:  # noqa: BLE001
                pass

    # -------- 操作
    def scene(self, mode, pct, title):
        before = self._snapshot()
        size = None
        if self.res_var.get():
            w, h = self.res_var.get().split("x")
            size = (int(w), int(h))
        self.log("%s：%s" % (title, dict(MODE_LABELS).get(mode, mode)))
        try:
            apply_layout(mode, size, self.internal_var.get() or None)
        except Exception as exc:  # noqa: BLE001
            self.log("✗ %s" % exc)
            return
        try:
            if mode != "ext-only":
                set_internal_brightness(pct)
            if self.ext and mode != "laptop-only":
                saved = load_config().get("ext_brightness")
                if saved:
                    try:
                        set_external_brightness(self.ext.name, saved)
                    except Exception as exc:  # noqa: BLE001
                        self.log("✗ 外接屏亮度：%s" % exc)
        except Exception as exc:  # noqa: BLE001
            self.log("✗ 亮度设置：%s" % exc)
        after = self._snapshot()
        after.update(mode=mode, size=list(size) if size else None, brightness=pct)
        self.log("已应用，请在 %d 秒内确认..." % CONFIRM_SECONDS)
        self._confirm(before, after, title)

    def _confirm(self, before, after, title):
        if self.pending:
            self.pending["win"].destroy()
            save_config({**load_config(), **self.pending["after"]})
        win = tk.Toplevel(self.root)
        win.title("确认显示设置")
        win.transient(self.root)
        win.resizable(False, False)
        tk.Label(win, text="已切换到「%s」，是否保留？" % title,
                 font=("Microsoft YaHei UI", 10)).pack(padx=20, pady=(18, 6))
        count = tk.Label(win, text="%d 秒后未确认将自动还原" % CONFIRM_SECONDS, foreground="#666")
        count.pack(pady=(0, 12))
        btns = ttk.Frame(win)
        btns.pack(pady=(0, 16))
        pending = {"win": win, "before": before, "after": after, "left": CONFIRM_SECONDS}
        self.pending = pending
        ttk.Button(btns, text="还原设置", command=lambda: self._finish(False)).pack(
            side="left", padx=8)
        ttk.Button(btns, text="确认保留", command=lambda: self._finish(True)).pack(
            side="right", padx=8)

        def tick():
            if self.pending is not pending:
                return
            pending["left"] -= 1
            if pending["left"] <= 0:
                self._finish(False)
            else:
                count.config(text="%d 秒后未确认将自动还原" % pending["left"])
                win.after(1000, tick)

        win.after(1000, tick)
        win.protocol("WM_DELETE_WINDOW", lambda: self._finish(False))

    def _finish(self, commit):
        pending = self.pending
        if not pending:
            return
        self.pending = None
        pending["win"].destroy()
        target = pending["after"] if commit else pending["before"]
        if not commit:
            try:
                self._restore(target)
                self.log("↩ 已还原到切换前的设置")
            except Exception as exc:  # noqa: BLE001
                self.log("✗ 还原失败：%s" % exc)
        save_config({**load_config(), **target})
        self.refresh()
        self.log("✓ 已保留设置" if commit else "已恢复原状态")

    def startup_apply(self):
        cfg = load_config()
        if not cfg.get("mode"):
            return
        try:
            apply_layout(cfg["mode"], tuple(cfg.get("size") or []), cfg.get("internal_name"))
            if cfg.get("brightness") is not None:
                set_internal_brightness(cfg["brightness"])
            self.log("已按保存配置自动恢复布局与亮度")
            self.refresh()
        except Exception as exc:  # noqa: BLE001
            self.log("自动恢复失败：%s" % exc)


def main():
    if "--version" in sys.argv[1:]:
        print("%s %s" % (APP_NAME, VERSION))
        return 0
    if not IS_WIN:
        print("此版本仅支持 Windows")
        return 1
    app = App(hidden="--tray" in sys.argv[1:])
    app.root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
