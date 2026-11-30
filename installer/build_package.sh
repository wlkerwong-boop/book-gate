#!/bin/bash
# 打一个"发给朋友"的包：解压 → 双击安装 → 双击开始翻译，全程不需要命令行。
set -eu
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
STAMP="$(date +%Y%m%d)"
OUT="$ROOT/dist"
STAGE="$OUT/bookgate-朋友版-$STAMP"

rm -rf "$STAGE"
mkdir -p "$STAGE"

# 安装入口放最外层，朋友一眼就能看到
cp "installer/使用说明.txt" "$STAGE/"
cp "installer/安装（Mac）.command" "$STAGE/"
cp "installer/安装（Windows）.bat" "$STAGE/"
cp "installer/bootstrap.py" "$STAGE/"          # 两个平台共用的安装逻辑
chmod +x "$STAGE/安装（Mac）.command" "installer/bootstrap.py"

# 运行需要的源码（不含 .git、测试、bench）
cp -R "$ROOT/bookgate" "$STAGE/"
cp "$ROOT/pyproject.toml" "$ROOT/LICENSE" "$ROOT/README.md" "$STAGE/"
[ -d "$ROOT/samples" ] && cp -R "$ROOT/samples" "$STAGE/"
[ -d "$ROOT/docs" ] && cp -R "$ROOT/docs" "$STAGE/"
find "$STAGE" -name '__pycache__' -type d -prune -exec rm -rf {} +

cd "$OUT"
ZIP="bookgate-朋友版-$STAMP.zip"
rm -f "$ZIP"
zip -q -r -X "$ZIP" "bookgate-朋友版-$STAMP"
rm -rf "$STAGE"
echo "打好了：$OUT/$ZIP"
du -h "$OUT/$ZIP" | awk '{print "大小："$1}'
