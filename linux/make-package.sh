#!/usr/bin/env bash
# =============================================================================
#  双屏助手 —— 打包成单文件自解压安装包（.run）
#
#  用法：  ./make-package.sh
#  产物：  dist/dual-display-assistant-<版本>.run
#
#  拿到 .run 文件的人只需：
#        chmod +x dual-display-assistant-1.3.0.run
#        ./dual-display-assistant-1.3.0.run
#  即可完成安装（内部就是调用 install.sh，参数原样透传）。
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

APP_ID="dual-display-assistant"
PKG_NAME="双屏助手"
VERSION="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$APP_ID.py" | head -1)"
[ -n "$VERSION" ] || { echo "无法读取版本号" >&2; exit 1; }

DIST="$SCRIPT_DIR/dist"
mkdir -p "$DIST"
OUT="$DIST/$APP_ID-$VERSION.run"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

echo "==> 打包 $PKG_NAME $VERSION"

for f in "$APP_ID.py" install.sh; do
    [ -f "$f" ] || { echo "缺少文件：$f" >&2; exit 1; }
    cp "$f" "$STAGE/"
done
cp "../README.md" "$STAGE/README.md"
chmod +x "$STAGE/install.sh" "$STAGE/$APP_ID.py"

# 生成自解压头
cat > "$STAGE/_header.sh" <<'HEADER'
#!/bin/sh
# ============================================================
#  双屏助手 —— 自解压安装包
#  用法： ./dual-display-assistant-<版本>.run [install.sh 的参数]
#  例：   ./dual-display-assistant-1.3.0.run --check
#         ./dual-display-assistant-1.3.0.run --autostart --start
#         ./dual-display-assistant-1.3.0.run --uninstall
# ============================================================
set -e
SELF="$0"
case "$SELF" in
    */*) ;;
    *) SELF="./$SELF" ;;
esac

PAYLOAD_LINE=$(awk '/^__PAYLOAD_BELOW__$/ { print NR + 1; exit 0 }' "$SELF")
[ -n "$PAYLOAD_LINE" ] || { echo "安装包已损坏（找不到数据段）" >&2; exit 1; }

TMPDIR_PKG=$(mktemp -d "${TMPDIR:-/tmp}/dda-install.XXXXXX")
cleanup() { cd / 2>/dev/null || true; rm -rf "$TMPDIR_PKG"; }
trap cleanup EXIT HUP INT TERM

tail -n +"$PAYLOAD_LINE" "$SELF" | tar xz -C "$TMPDIR_PKG"
cd "$TMPDIR_PKG"
chmod +x install.sh

echo "=============================================="
echo " 双屏助手 安装包（自解压）"
echo " 解压目录: $TMPDIR_PKG"
echo "=============================================="
echo

set +e
bash ./install.sh "$@"
STATUS=$?
set -e
exit "$STATUS"
HEADER

{
    cat "$STAGE/_header.sh"
    echo "__PAYLOAD_BELOW__"
} > "$OUT"

tar czf - -C "$STAGE" \
    "$APP_ID.py" install.sh README.md >> "$OUT"

chmod +x "$OUT"

SIZE="$(du -h "$OUT" | cut -f1)"
echo
echo "  ✓ 已生成: $OUT"
echo "  ✓ 体积:   $SIZE"
echo
echo "  分发给他人后的用法："
echo "    chmod +x $(basename "$OUT")"
echo "    ./$(basename "$OUT")"
