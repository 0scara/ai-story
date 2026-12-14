#!/bin/bash
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"
DEST="$HOME/Desktop/个人/AI 工作空间/AI stroy_new/Novel Lab"
export PATH="/opt/homebrew/opt/python@3.12/libexec/bin:/opt/homebrew/bin:$PATH"
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' || { echo '需要 Python 3.10 或更新版本'; read -r; exit 1; }
if python3 -c 'import socket; s=socket.socket(); s.settimeout(1); raise SystemExit(0 if s.connect_ex(("127.0.0.1",8765))==0 else 1)'; then echo '请先回旧版运行的终端按 Control+C 关闭程序，再重新运行升级。'; read -r; exit 1; fi
mkdir -p "$DEST"
BACKUP="$DEST/upgrade_backups/$(date +%Y%m%d_%H%M%S)"
mkdir -p "$BACKUP"
if [ -f "$DEST/data/novel_lab.sqlite" ]; then
  python3 - "$DEST/data/novel_lab.sqlite" "$BACKUP/novel_lab.sqlite" <<'PY2'
import sqlite3,sys
from pathlib import Path
src=sqlite3.connect(Path(sys.argv[1]).as_uri()+'?mode=ro',uri=True);dst=sqlite3.connect(sys.argv[2]);src.backup(dst);dst.close();src.close()
PY2
fi
for file in novel_lab.py lab_pipeline.py index.html README.md 启动.command test_novel_lab.py test_pipeline.py; do
  if [ "$SRC" != "$DEST" ]; then
    if [ -f "$DEST/$file" ]; then cp -p "$DEST/$file" "$BACKUP/$file"; fi
    cp "$SRC/$file" "$DEST/$file"
  fi
done
chmod +x "$DEST/启动.command"
echo "升级完成，旧版程序与数据库备份：$BACKUP"
exec "$DEST/启动.command"
