# 双屏助手 Dual Display Assistant

> 在 **Deepin 23 / DDE（X11）** 下管理笔记本 + 外接屏：一键复制/扩展、两屏独立调亮度、查看面板规格、常驻托盘后台运行。
>
> Linux 版代码在 [`linux/`](linux/) 目录，Windows 版代码在 [`windows/`](windows/README.md) 目录。

![界面预览](linux/preview.png)

---

## 功能特性

| 类别 | 说明 |
|---|---|
| **5 种显示布局** | 复制（镜像）、扩展（左右/上下）、仅外接屏、仅笔记本屏 |
| **一键场景** | 复制+内屏息屏、双屏扩展、仅外接屏、仅笔记本屏（外屏断电）、恢复正常；切换后有 12 秒确认，超时自动还原 |
| **两屏独立亮度** | 内屏硬件背光 0–100%（0% = 息屏但仍在输出）；外接屏软件调光 10–100% |
| **多屏实时画面** | 同屏查看各显示器当前画面，支持 1/2/5 帧每秒刷新、暂停与手动截取；窗口隐藏到托盘时自动停止 |
| **面板规格** | 型号、厂商、序列号、生产年月、面板尺寸/英寸、PPI、EDID 版本、接口、当前模式 |
| **常驻托盘** | 关闭窗口后继续后台运行，托盘图标可唤起窗口 |
| **守护进程** | systemd 用户服务随登录自动启动，异常退出或休眠唤醒后自动拉起；用户主动退出后本次登录不再拉起 |
| **热插拔自愈** | 外接屏重新插入后自动恢复上次的布局与两屏亮度 |
| **开机自动应用** | 登录后自动恢复上次的布局与两块屏亮度；分辨率选择会记住，刷新后不再跳回第一项 |
| **零第三方依赖** | 单文件 Python 脚本，只用系统自带的 PyGObject |

---

## 环境要求

| 项目 | 要求 |
|---|---|
| 系统 | Deepin 23.x（DDE 桌面） |
| 会话 | **X11**（`echo $XDG_SESSION_TYPE` 应为 `x11`） |
| Python | 3.8+ |
| 依赖库 | `python3-gi`、`gir1.2-gtk-3.0`、`xrandr`、`busctl`（systemd 自带） |

缺少依赖时安装脚本会直接给出 `apt install` 命令。

---

## 安装

### 一键安装（推荐）

```bash
cd /home/zhangjie/CodeBuddy/20261126131249/dual-display/linux
chmod +x install.sh
./install.sh
```

安装到当前用户目录，**不需要 root**：

```
~/.local/bin/dual-display-assistant                       主程序
~/.local/share/applications/dual-display-assistant.desktop 开始菜单项
~/.local/share/icons/hicolor/*/apps/dual-display-assistant.* 图标
~/.config/systemd/user/dual-display-assistant.service      后台守护服务
```

脚本选项：

| 命令 | 作用 |
|---|---|
| `./install.sh` | 安装 |
| `./install.sh --autostart` | 安装并开启「登录后自动应用」 |
| `./install.sh --start` | 安装完立即启动 |
| `./install.sh --check` | 只检查依赖，不做修改 |
| `./install.sh --uninstall` | 卸载（保留配置） |
| `./install.sh --uninstall --purge` | 卸载并删除配置 |
| `./install.sh --help` / `-V` | 帮助 / 版本 |

### 手动安装

```bash
install -m 755 linux/dual-display-assistant.py ~/.local/bin/dual-display-assistant
~/.local/bin/dual-display-assistant --install   # 生成图标与菜单项
~/.local/bin/dual-display-assistant             # 启动界面
```

### 使用

开始菜单搜索「双屏助手」，或命令行 `~/.local/bin/dual-display-assistant`。

### 打包成单文件安装包（分发给他人）

Linux 下没有 `.exe`，等价物是**自解压安装包**（单文件、含全部代码、一条命令安装）：

```bash
cd linux
./make-package.sh
# 产物： linux/dist/dual-display-assistant-1.3.0.run
```

对方拿到这个 `.run` 文件后：

```bash
chmod +x dual-display-assistant-1.2.0.run
./dual-display-assistant-1.3.0.run                 # 直接安装
./dual-display-assistant-1.3.0.run --check         # 只检查依赖
./dual-display-assistant-1.3.0.run --autostart     # 安装并开启登录自启
./dual-display-assistant-1.3.0.run --uninstall     # 卸载
```

包内自带 `install.sh`，所有参数原样透传；解压目录在退出时自动清理。

### 关于 Windows / .exe

`linux/` 下的版本依赖 DDE 专有接口，不能直接在 Windows 运行：

| 依赖 | 用途 | Windows |
|---|---|---|
| `org.deepin.dde.Display1`（D-Bus） | 切换复制/扩展 | 无 |
| `xrandr` | 外接屏调光、读 EDID | 无 |
| `/sys/class/backlight` | 内屏背光 | 无（需 WMI） |
| `systemd-logind` | 免 root 调背光 | 无 |

因此已单独实现 **Windows 版**，代码在 [`windows/`](windows/README.md)：

- 用 Win32 `ChangeDisplaySettingsEx` 切换布局，WMI 调内屏亮度，DDC/CI 调外接屏亮度
- 纯标准库（`tkinter` + `ctypes`），`windows/run.bat` 直接运行
- `windows/build.bat` 可用 PyInstaller 打出真正可双击的 `.exe`

两个版本配置与界面互相独立，Windows 版说明见 `windows/README.md`。

---

## 界面说明

### 1. 显示器卡片
每块屏一张卡片，显示：输出名、角色（笔记本内屏/外接显示器）、当前分辨率、刷新率、启用状态、位置，以及**独立的亮度滑块**。

- 内屏：`硬件背光`，可拖到 **0%**（背光关闭 = 屏不发光，但仍在复制输出）
- 外屏：`软件调光（xrandr）`，下限 10%，避免拖到全黑

### 2. 一键场景

| 场景 | 布局 | 内屏亮度 | 典型用途 |
|---|---|---|---|
| 复制 + 内屏息屏 | 复制 | 0% | 演示/投屏，笔记本不发光 |
| 双屏扩展 | 左右扩展 | 50% | 双屏办公 |
| 仅外接屏 | 单屏 | 内屏断电 | 接大屏当主机用 |
| 仅笔记本屏 | 仅笔记本屏 | 50% | 外接屏断电不显示，只用内屏 |
| 恢复正常 | 复制 | 50% | 恢复日常状态 |

### 3. 显示与布局
显示布局、分辨率（自动取两屏**公共**分辨率）、开机自动应用开关、安装菜单、两屏亮度快捷档、「立即应用」。

### 4. 面板规格
左右切换查看笔记本屏 / 外接屏的 EDID 信息：

| 字段 | 来源 |
|---|---|
| 型号 / 厂商 / 序列号 | EDID 描述符 + DDE 属性 |
| 生产日期 | EDID 第 16/17 字节（年 + 周） |
| 面板尺寸 | EDID 物理尺寸，自动换算英寸 |
| 像素密度 | 对角线英寸 + 当前分辨率计算 PPI |
| 接口 / EDID 版本 | 输出名 + EDID 版本字节 |

### 5. 实时画面
每块已启用且已连接的屏幕显示一张实时缩略图，可直接看到各屏当前画面（复制模式下两屏画面相同，扩展模式下分别是各自区域的画面）。

- 「实时刷新」开关：默认开启，窗口隐藏到托盘后自动暂停，重新打开窗口继续
- 「刷新频率」：可选每秒 1 / 2 / 5 帧，默认每秒 2 帧
- 「立即截取」：暂停状态下也能手动抓一次当前画面
- 屏幕断电、未连接或捕获失败时显示提示，不会中断刷新

### 6. 操作记录
底部实时日志，所有操作与错误都会写在这里。

---

## 托盘与后台运行

- 关闭窗口（`Alt+F4` 或标题栏 ×）→ **隐藏到托盘继续后台运行**，不退出
- 托盘图标**左键** → 打开主窗口
- 托盘图标**右键** → DDE 托盘菜单（驻留 / 强制退出 / 关闭所有）
- 彻底退出：托盘菜单「退出」（会同时停止守护服务），或命令行 `systemctl --user stop dual-display-assistant`
- 后台服务：安装后生成并启用 `~/.config/systemd/user/dual-display-assistant.service`，登录时自动启动，无需手动操作；进程异常退出、被 DDE 托盘重置或休眠唤醒后会自动拉起，并重新注册托盘图标、恢复保存的布局与亮度
- 用户从托盘菜单「退出」会主动停止守护服务，本次登录内不会再被拉起；下次登录仍会自动启动
- 查看服务状态：`systemctl --user status dual-display-assistant`

> **找不到托盘图标？** DDE 23 会把新出现的托盘图标放进**折叠区**，点击任务栏右端的 `˅` 箭头即可看到；展开后可拖到常显区域。

---

## 命令行

| 参数 | 作用 |
|---|---|
| 无参数 | 打开图形界面 |
| `--tray` | 只驻留托盘不弹窗（由 systemd 服务调用；再点开始菜单图标可唤起窗口） |
| `--apply` | 按上次保存的配置静默应用（兼容旧版自启项） |
| `--install` | 重新生成图标与开始菜单项（**改完源码后用它覆盖安装**） |
| `--version` | 显示版本 |

配置保存在 `~/.config/dual-display-assistant/config.json`，记录布局、分辨率、两屏亮度。

---

## 工作原理

**1. 布局切换走 DDE 官方 D-Bus 接口**

调用 `org.deepin.dde.Display1` 的 `SetModeBySize` / `SetPosition` / `Enable` / `ApplyChanges` / `Save`，而不是裸 `xrandr`。好处是 `dde-daemon` 不会把配置抢回去，重启后依然有效。

**2. 内屏亮度三级降级**

```
DDE SetAndSaveBrightness → 失败则 logind SetBrightness（免 root）→ 最后读 /sys/class/backlight 校验真实值
```

界面回显以**内核背光值**为准，避免 DDE 属性同步滞后导致的显示错乱。

**3. 外接屏亮度用 xrandr 软件调光**

HDMI/DP 外接屏的硬件亮度需要 DDC/CI（`ddcutil` + i2c 权限），本程序未集成，改用 `xrandr --output <名> --brightness`，对任意输出都有效，下限 10%。

**4. 为什么「复制 + 内屏息屏」能同时成立**

真·复制模式要求两个输出都在工作。若用 `xrandr --output eDP-1 --off` 关掉内屏，输出没了就不是复制了。所以这里的做法是：**保留输出、只关背光**，视觉上内屏全黑，外接屏照常显示同样画面。

**5. 托盘用 SNI（StatusNotifierItem）**

DDE 23 的托盘只支持 SNI，**不读取 dbusmenu**，所以右键菜单是 DDE 提供的固定几项（驻留/强制退出），应用无法注入自定义菜单项。程序的快速切换入口放在主界面与开机自启里。

---

## 常见问题

**Q: 按 Fn 亮度键后内屏又被点亮了？**
硬件行为。重新点「息屏」或把滑块拖回 0% 即可。

**Q: 外接屏拖到最左边还是很亮？**
外屏是软件调光，下限 10%。想要真正熄屏请用「仅外接屏 / 仅笔记本屏」的场景。

**Q: 两块屏分辨率不一致，复制模式报错？**
复制要求两屏同样的分辨率，分辨率下拉框只列出两屏**公共**的选项。若没有公共模式，请改用扩展布局。

**Q: 重启后亮度没保持？**
在界面里打开「开机自动应用」，程序会写入 `~/.config/autostart`，登录后按上次配置自动应用布局与亮度。后台守护服务本身随登录自动启动，不需要手动开启。

**Q: 待机唤醒后程序退出 / 托盘图标消失？**
新版本由 systemd 用户服务托管：进程意外退出会在 5 秒后自动拉起；唤醒后还会重新向 DDE 注册托盘图标并恢复布局与亮度。确认服务在正常状态：`systemctl --user status dual-display-assistant`。如果之前安装过旧版本，重新执行一次 `linux/install.sh` 即可生成服务文件。

**Q: 托盘里出现两个双屏助手图标？**
旧版曾分别用「固定 bus name」和「对象路径」两种方式向 DDE 注册托盘，进程重启后前一个注册项残留，就会出现两个图标。现已统一按 SNI 规范只注册一次；更新后重启程序即可。极早期残留的图标可能要注销重新登录才会被 DDE 清掉。

**Q: 切换模式时为什么会弹确认框？**
切换布局后会先临时应用新设置，并弹出 12 秒倒计时确认框。点击「确认保留」才会写入配置；点击「还原设置」或超时未确认，程序会自动恢复切换前的布局、分辨率和两屏亮度，避免外接屏断电/分辨率不兼容后无法恢复。连续切换时，上一步会被视为保留。

**Q: 外接屏拔掉再插上，布局/亮度没恢复？**
程序会监听 DDE 显示服务的显示器变化，检测到外接屏重新接入后自动应用保存的布局与亮度（当前配置为「仅笔记本屏」时不会自动切换）。

**Q: 用了「仅笔记本屏（外屏断电）」后切不回复制/扩展？**
DDE 断电后会把外接屏的 `Connected` 置为 `false`，旧版会误判为显示器不存在。现已修复：断电后仍保留显示器对象，并在切换时先通电再设置分辨率；外接屏卡片也会显示「已断电」而不是「未连接」。更新后重启程序即可。

**Q: 界面文字发灰看不清？（1.2.0 已修复）**
早期版本使用了 `.panel` 作为样式类名，与 Deepin GTK 主题内置类名冲突，导致文字被渲染成白色。现改为 `.surface`。

**Q: 支持 Wayland 吗？**
暂不支持。布局依赖 xrandr，Wayland 会话下部分功能不可用。

---

## 文件清单

```
dual-display/
├── README.md                   本文档
├── linux/                      Linux / Deepin 版
│   ├── dual-display-assistant.py   主程序（GTK3 + D-Bus）
│   ├── install.sh                  一键安装/卸载脚本
│   ├── make-package.sh             生成单文件自解压安装包
│   ├── preview.png                 界面截图
│   └── dist/
│       └── dual-display-assistant-1.3.0.run
└── windows/                    Windows 版（独立实现）
    ├── dual-display-assistant-windows.py
    ├── icon.svg / icon.ico     与 Linux 版一致的图标
    ├── make_icon.py
    ├── run.bat
    ├── build.bat
    └── README.md
```

## 卸载

```bash
./linux/install.sh --uninstall           # 保留配置
./linux/install.sh --uninstall --purge   # 连配置一起删
```

## 版本记录

| 版本 | 说明 |
|---|---|
| 1.0 | 复制/扩展/仅外接 + 内屏背光调节 |
| 1.1 | 增加 SNI 托盘图标与后台运行 |
| 1.2 | 界面重构美化；两屏独立亮度；面板规格（EDID）；一键安装脚本；修复面板文字对比度 |
| 1.3 | 新增多屏实时画面模块（实时刷新 / 频率切换 / 手动截取，托盘隐藏时自动暂停） |

---

个人自用工具，可自由修改分发。
