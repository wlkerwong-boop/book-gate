#!/bin/bash
# bookgate 安装脚本（Mac）
# 用法：双击。装完会在 ~/Bookgate 里生成「开始翻译」，以后双击那个就行。

set -u
cd "$(dirname "$0")" || exit 1
DIR="$(pwd)"
PKG=""
if [ -f "$DIR/pyproject.toml" ]; then
  PKG="$DIR"
elif [ -f "$DIR/../pyproject.toml" ]; then
  PKG="$(cd "$DIR/.." && pwd)"
fi

pause() { echo; read -r -p "按回车关闭这个窗口…" _ || true; }

echo "=============================================="
echo "  bookgate 安装（Mac）"
echo "=============================================="
echo

# 1. 找 python
if ! command -v python3 >/dev/null 2>&1; then
  echo "✗ 这台电脑还没有 Python。"
  echo "  打开这个网址，点黄色的大按钮下载安装："
  echo "  https://www.python.org/downloads/"
  echo "  装完再双击本文件。"
  pause
  exit 1
fi
PY=python3
if ! $PY -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)'; then
  echo "✗ Python 版本太旧（$($PY -V 2>&1)），需要 3.9 以上。"
  echo "  去 https://www.python.org/downloads/ 装新版。"
  pause
  exit 1
fi
echo "✓ Python 可用：$($PY -V 2>&1)"

# 2. 建独立环境（不弄脏系统 python）
BOOKGATE_HOME="${BOOKGATE_HOME:-$HOME/Bookgate}"
VENV="$BOOKGATE_HOME/.venv"
mkdir -p "$BOOKGATE_HOME"
if [ ! -x "$VENV/bin/python" ]; then
  echo "· 正在准备运行环境（第一次要下载几十兆，慢点正常）…"
  if ! $PY -m venv "$VENV"; then
    echo "✗ 建环境失败。多半是这台 Mac 的 Python 装得不全，"
    echo "  去 python.org 重装一次（安装时勾上 pip）。"
    pause
    exit 1
  fi
fi

# 3. 装包
echo "· 正在安装/更新 bookgate…"
"$VENV/bin/python" -m pip install --quiet --upgrade pip setuptools wheel || true
if [ -n "$PKG" ]; then
  INSTALL_TARGET="$PKG"
else
  INSTALL_TARGET="bookgate @ https://github.com/wlkerwong-boop/book-gate/archive/refs/heads/main.zip"
fi
if ! "$VENV/bin/python" -m pip install --quiet --upgrade "$INSTALL_TARGET"; then
  echo "✗ 安装失败。多半是网络问题（连不上 PyPI）。"
  echo "  换个网络，或者把代理关掉再试一次。"
  pause
  exit 1
fi
# PDF 那个库有点大，单独装：它挂了也不该把整件事拖垮（epub/txt 照常用）
if ! "$VENV/bin/python" -m pip install --quiet --upgrade pymupdf; then
  echo "· PDF 支持没装上（网络问题）。epub 和 txt 照样能用，回头再双击本文件补装。"
fi
if ! "$VENV/bin/python" -m bookgate --help >/dev/null 2>&1; then
  echo "✗ 装上了但跑不起来，请把上面的信息截图发给帮你装的人。"
  pause
  exit 1
fi
echo "✓ bookgate 已就绪"

# 4. 生成双击入口
LAUNCH="$BOOKGATE_HOME/开始翻译.command"
cat > "$LAUNCH" <<'LAUNCHER'
#!/bin/bash
cd "$(dirname "$0")" || exit 1
export BOOKGATE_HOME="$(cd "$(dirname "$0")" && pwd)"
"$BOOKGATE_HOME/.venv/bin/python" -m bookgate wizard "$@"
echo
read -r -p "按回车关闭这个窗口…" _ || true
LAUNCHER
chmod +x "$LAUNCH"

echo
echo "=============================================="
echo "  装好了 ✓"
echo "=============================================="
echo
echo "  以后要翻译：双击「${LAUNCH}」"
echo "  第一次可能会被系统拦一下——右键点它，选「打开」。"
echo
echo "  做出来的书在：${BOOKGATE_HOME}/输出"
echo

if [ "${BOOKGATE_NO_OPEN:-}" != "1" ]; then
  open "$BOOKGATE_HOME" 2>/dev/null || true
fi
pause
