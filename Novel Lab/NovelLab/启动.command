#!/bin/bash
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then echo '需要 Python 3.10 或更新版本。请安装 Python 后重试。'; read -r; exit 1; fi
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' || { echo '需要 Python 3.10 或更新版本'; read -r; exit 1; }
python3 novel_lab.py
