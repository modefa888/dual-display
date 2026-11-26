# 双屏助手 Windows 版

独立于 Deepin/DDE 版的 Windows 实现，**纯标准库**（`tkinter` + `ctypes`），不需要第三方包即可运行。

## 功能

| 功能 | 说明 |
|---|---|
| 显示器识别 | 枚举当前连接的显示器，可手动指定哪一块是笔记本内屏 |
| 显示布局 | 复制、左右扩展、上下扩展、仅外接屏、仅笔记本屏 |
| 分辨率 | 自动列出两屏公共分辨率 |
| 亮度 | 内屏走 WMI（`WmiMonitorBrightnessMethods`）；外接屏走 DDC/CI（`dxva2`） |
| 安全切换 | 切换后 12 秒确认，超时自动还原布局、分辨率和亮度 |
| 托盘驻留 | 关闭窗口隐藏到系统托盘，点击托盘图标恢复窗口 |
| 开机自启 | 写入当前用户的「启动」文件夹，无需管理员权限 |
| 配置保存 | `%APPDATA%\dual-display-assistant\config.json` |
| 应用图标 | 与 Linux 版视觉一致的蓝色面板 + 月亮图标，用于窗口、托盘、快捷方式和 exe |

## 运行

需要 Python 3.8+（安装时勾选 `tcl/tk` 和 `pywin32` 不需要，本程序不用 pywin32）。

```bat
run.bat
```

命令行参数：

| 参数 | 作用 |
|---|---|
| 无 | 打开主窗口 |
| `--tray` | 仅驻留托盘，不显示窗口（自启动使用） |
| `--version` | 显示版本 |

## 打包 exe（可选）

```bat
pip install pyinstaller
build.bat
```

产物：`dist\dual-display-assistant.exe`。`--noconsole` 打包后没有黑窗口，适合直接双击。

## 重要说明与限制

1. **复制模式**：Windows 没有统一的“强制克隆”接口。本程序把两块屏设为同分辨率、同位置，多数 Intel/AMD/NVIDIA 驱动会进入克隆；少数驱动可能只做到“重叠显示”。如果复制失败，请改用「双屏扩展」。
2. **外接屏亮度**：只有支持 DDC/CI 的显示器才能调整；不支持时界面会记录失败原因，不影响其他功能。
3. **内屏亮度**：依赖 WMI 的 `WmiMonitorBrightnessMethods`。部分机型/驱动不提供该类，此时内屏亮度滑块可能无效。
4. **指定内屏**：笔记本如果接了多个显示器且识别不准，请在「指定内屏」下拉框里手动选择并保存。
5. **权限**：本程序不需要管理员权限；修改显示模式使用当前会话的 Win32 API。

## 常见问题

**Q: 托盘里出现两个图标？**
程序使用固定 GUID 注册托盘图标，启动时先清理上一次异常退出可能残留的图标再添加当前图标。正常退出也会主动删除图标，不会重复。

## 文件

```
windows/
├── dual-display-assistant-windows.py   主程序
├── icon.svg                            图标源（矢量）
├── icon.ico                            应用图标（窗口/托盘/exe）
├── make_icon.py                        重新生成 svg + ico 的脚本
├── run.bat                             启动脚本
├── build.bat                           PyInstaller 打包脚本（已带 --icon）
└── README.md                           本文档
```

图标由 `icon.ico` 提供，已随项目附带。若想修改后重新生成：

```bat
pip install pycairo
python make_icon.py
```
