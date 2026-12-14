#!/bin/bash
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"
DEST="$HOME/Desktop/个人/AI 工作空间/AI stroy_new/Novel Lab"
mkdir -p "$DEST"
for file in novel_lab.py index.html README.md 启动.command test_novel_lab.py; do
  if [ -e "$DEST/$file" ] && ! cmp -s "$SRC/$file" "$DEST/$file"; then
    echo "发现不同的已有文件，停止以避免覆盖：$DEST/$file"; read -r; exit 1
  fi
done
for file in novel_lab.py index.html README.md 启动.command test_novel_lab.py; do
  if [ "$SRC" != "$DEST" ]; then cp "$SRC/$file" "$DEST/$file"; fi
done
chmod +x "$DEST/启动.command"
echo "已安装到：$DEST"
exec "$DEST/启动.command"
