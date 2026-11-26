#!/usr/bin/env bash
# =============================================================================
#  双屏助手 (Dual Display Assistant) —— 一键安装 / 卸载脚本
#  适配：Deepin 23 / DDE 桌面 · X11 会话
#
#  用法：
#     ./install.sh                 安装（装到当前用户，无需 root）
#     ./install.sh --autostart     安装并开启"登录后自动应用"
#     ./install.sh --start         安装完立即启动
#     ./install.sh --uninstall     卸载（保留配置）
#     ./install.sh --uninstall --purge   卸载并清除配置
#     ./install.sh --check         只检查依赖，不做任何修改
# =============================================================================
set -euo pipefail

APP_NAME="双屏助手"
APP_ID="dual-display-assistant"
VERSION="1.2.0"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$SCRIPT_DIR/dual-display-assistant.py"

BIN_DIR="$HOME/.local/bin"
INSTALL_PATH="$BIN_DIR/$APP_ID"
APPS_DIR="$HOME/.local/share/applications"
DESKTOP_FILE="$APPS_DIR/$APP_ID.desktop"
AUTOSTART_FILE="$HOME/.config/autostart/$APP_ID.desktop"
SERVICE_FILE="$HOME/.config/systemd/user/$APP_ID.service"
ICON_ROOT="$HOME/.local/share/icons/hicolor"
CONFIG_DIR="$HOME/.config/$APP_ID"

DO_UNINSTALL=0
DO_PURGE=0
DO_AUTOSTART=0
DO_START=0
CHECK_ONLY=0

# ---------------------------------------------------------------- 输出helpers
if [ -t 1 ]; then
    C_TITLE=$'\033[1;36m'; C_OK=$'\033[1;32m'; C_WARN=$'\033[1;33m'
    C_ERR=$'\033[1;31m'; C_DIM=$'\033[2m'; C_OFF=$'\033[0m'
else
    C_TITLE=''; C_OK=''; C_WARN=''; C_ERR=''; C_DIM=''; C_OFF=''
fi

info()  { printf '%s==>%s %s\n' "$C_TITLE" "$C_OFF" "$*"; }
ok()    { printf '  %s✓%s %s\n' "$C_OK" "$C_OFF" "$*"; }
warn()  { printf '  %s!%s %s\n' "$C_WARN" "$C_OFF" "$*"; }
err()   { printf '  %s✗%s %s\n' "$C_ERR" "$C_OFF" "$*" >&2; }
dim()   { printf '  %s%s%s\n' "$C_DIM" "$*" "$C_OFF"; }
die()   { err "$*"; exit 1; }

usage() {
    sed -n '3,13p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

# ---------------------------------------------------------------- 参数解析
while [ $# -gt 0 ]; do
    case "$1" in
        --uninstall|-u) DO_UNINSTALL=1 ;;
        --purge|-p)     DO_PURGE=1; DO_UNINSTALL=1 ;;
        --autostart)    DO_AUTOSTART=1 ;;
        --start)        DO_START=1 ;;
        --check)        CHECK_ONLY=1 ;;
        -h|--help)      usage; exit 0 ;;
        -V|--version)   echo "$APP_NAME $VERSION"; exit 0 ;;
        *)              err "未知参数：$1"; echo; usage; exit 1 ;;
    esac
    shift
done

# ---------------------------------------------------------------- 依赖检查
PYTHON=""
MISSING=()

detect_python() {
    for cand in python3 /usr/bin/python3; do
        if command -v "$cand" >/dev/null 2>&1; then PYTHON="$(command -v "$cand")"; return 0; fi
    done
    return 1
}

check_deps() {
    info "检查运行依赖"

    if detect_python; then
        ok "Python: $("$PYTHON" -V 2>&1)"
    else
        err "未找到 python3"; MISSING+=("python3"); return
    fi

    if "$PYTHON" -c 'import gi; gi.require_version("Gtk", "3.0"); from gi.repository import Gtk' >/dev/null 2>&1; then
        ok "PyGObject + GTK 3"
    else
        err "缺少 python3-gi / GTK 3 绑定"; MISSING+=("python3-gi gir1.2-gtk-3.0")
    fi

    if command -v xrandr >/dev/null 2>&1; then
        ok "xrandr: $(command -v xrandr)"
    else
        err "缺少 xrandr"; MISSING+=("x11-xserver-utils")
    fi

    if command -v busctl >/dev/null 2>&1; then
        ok "busctl（DDE 显示服务调用）"
    else
        err "缺少 busctl"; MISSING+=("systemd")
    fi

    if [ -n "${XDG_SESSION_TYPE:-}" ]; then
        ok "会话类型: $XDG_SESSION_TYPE / ${XDG_CURRENT_DESKTOP:-未知桌面}"
        [ "${XDG_SESSION_TYPE}" = "wayland" ] && \
            warn "本程序基于 X11（xrandr）实现，Wayland 会话下部分功能不可用"
    else
        warn "未检测到图形会话环境变量（无 DISPLAY 时仅能安装，不能运行界面）"
    fi

    return 0
}

report_missing() {
    [ ${#MISSING[@]} -eq 0 ] && return 0
    echo
    err "缺少以下依赖，请先安装："
    if command -v apt >/dev/null 2>&1; then
        printf '    sudo apt install -y %s\n' "${MISSING[*]}"
    else
        printf '    请用系统包管理器安装：%s\n' "${MISSING[*]}"
    fi
    echo
    return 1
}

# ---------------------------------------------------------------- 卸载
do_uninstall() {
    info "卸载 $APP_NAME"

    if command -v systemctl >/dev/null 2>&1; then
        systemctl --user stop "$APP_ID.service" >/dev/null 2>&1 || true
        systemctl --user disable "$APP_ID.service" >/dev/null 2>&1 || true
        rm -f "$SERVICE_FILE" && ok "已删除后台服务"
        systemctl --user daemon-reload >/dev/null 2>&1 || true
    fi

    if pgrep -f "$INSTALL_PATH" >/dev/null 2>&1; then
        pkill -f "$INSTALL_PATH" 2>/dev/null || true
        ok "已停止正在运行的进程"
    fi

    rm -f "$INSTALL_PATH" && ok "已删除 $INSTALL_PATH"
    rm -f "$DESKTOP_FILE" && ok "已删除开始菜单项"
    rm -f "$AUTOSTART_FILE" && ok "已删除开机自启项"

    local removed=0
    while IFS= read -r -d '' f; do
        rm -f "$f"; removed=$((removed + 1))
    done < <(find "$ICON_ROOT" -name "$APP_ID.*" -print0 2>/dev/null || true)
    [ "$removed" -gt 0 ] && ok "已删除 $removed 个图标文件"

    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database "$APPS_DIR" >/dev/null 2>&1 || true
    fi
    if command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -f -t "$ICON_ROOT" >/dev/null 2>&1 || true
    fi

    if [ "$DO_PURGE" -eq 1 ]; then
        rm -rf "$CONFIG_DIR"
        ok "已删除配置 $CONFIG_DIR"
    else
        dim "配置保留在 $CONFIG_DIR（加 --purge 可一并删除）"
    fi

    echo
    ok "卸载完成"
}

# ---------------------------------------------------------------- 安装
do_install() {
    info "安装 $APP_NAME $VERSION"

    [ -f "$SRC" ] || die "找不到主程序：$SRC（请确认 install.sh 与 dual-display-assistant.py 在同一目录）"
    ok "源文件: $SRC"

    if pgrep -f "$INSTALL_PATH" >/dev/null 2>&1; then
        pkill -f "$INSTALL_PATH" 2>/dev/null || true
        sleep 0.5
        ok "已关闭旧版本进程"
    fi

    mkdir -p "$BIN_DIR" "$APPS_DIR"
    install -m 0755 "$SRC" "$INSTALL_PATH"
    ok "主程序 → $INSTALL_PATH"

    # 由程序自身生成图标（多尺寸 PNG/SVG）和开始菜单项
    if "$PYTHON" "$INSTALL_PATH" --install >/dev/null 2>&1; then
        ok "图标 → $ICON_ROOT"
        ok "开始菜单项 → $DESKTOP_FILE"
        ok "后台服务 → $SERVICE_FILE"
    else
        warn "图标/菜单项生成失败，可稍后在界面中点『安装到应用菜单』重试"
    fi

    if [ "$DO_AUTOSTART" -eq 1 ]; then
        mkdir -p "$(dirname "$AUTOSTART_FILE")"
        cat > "$AUTOSTART_FILE" <<EOF
[Desktop Entry]
Type=Application
Name=$APP_NAME
Comment=开机自动应用上次的屏幕布局与亮度
Exec="$PYTHON" "$INSTALL_PATH" --apply
X-GNOME-Autostart-Delay=6
Terminal=false
NoDisplay=true
EOF
        ok "已开启登录自启（守护服务随登录自动启动）"
    fi

    echo
    info "安装完成"
    printf '  %s启动方式%s\n' "$C_TITLE" "$C_OFF"
    dim "· 开始菜单搜索「$APP_NAME」"
    dim "· 命令行: $INSTALL_PATH"
    dim "· 静默应用上次配置: $INSTALL_PATH --apply"

    case ":$PATH:" in
        *":$BIN_DIR:"*) ;;
        *)
            echo
            warn "$BIN_DIR 不在 PATH 中，命令行直接敲 $APP_ID 会找不到"
            dim "可执行一次：echo 'export PATH=\"\$HOME/.local/bin:\$PATH\"' >> ~/.bashrc"
            ;;
    esac

    if [ "$DO_START" -eq 1 ]; then
        if [ -f "$SERVICE_FILE" ] && command -v systemctl >/dev/null 2>&1; then
            systemctl --user start "$APP_ID.service" && ok "已启动 $APP_NAME（后台服务）"
        elif [ -n "${DISPLAY:-}" ]; then
            setsid "$INSTALL_PATH" >/dev/null 2>&1 &
            ok "已启动 $APP_NAME"
        else
            warn "当前无图形会话（DISPLAY 为空），已跳过启动"
        fi
    fi
}

# ---------------------------------------------------------------- 主流程
main() {
    if [ "$DO_UNINSTALL" -eq 1 ]; then
        do_uninstall
        exit 0
    fi

    check_deps || { report_missing; exit 1; }

    if [ "$CHECK_ONLY" -eq 1 ]; then
        echo
        ok "依赖检查通过，未做任何修改"
        exit 0
    fi

    echo
    do_install
}

main
