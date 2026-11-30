#!/bin/bash
# bookgate 安装入口（macOS）。真正的活在 bootstrap.py 里，Mac/Windows 共用同一份。
# 这个文件只做三件事：找到 python、找到 bootstrap.py、把它跑起来。
cd "$(dirname "$0")" || exit 1

BOOT=""
for p in "$PWD/bootstrap.py" "$PWD/installer/bootstrap.py" "$PWD/../installer/bootstrap.py"; do
  if [ -f "$p" ]; then BOOT="$p"; break; fi
done

PY=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1; then PY="$c"; break; fi
done

if [ -z "$PY" ]; then
  echo "这台电脑还没有 Python。"
  echo "马上打开下载页，装完再双击本文件：https://www.python.org/downloads/"
  open "https://www.python.org/downloads/" 2>/dev/null || true
  read -r -p "按回车关闭…" _ || true
  exit 1
fi

if [ -z "$BOOT" ]; then
  echo "没找到 bootstrap.py。请先把整个压缩包解压，再双击里面的安装文件。"
  read -r -p "按回车关闭…" _ || true
  exit 1
fi

"$PY" "$BOOT"
code=$?
echo
read -r -p "按回车关闭…" _ || true
exit $code
