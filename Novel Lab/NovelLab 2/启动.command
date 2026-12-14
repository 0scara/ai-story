#!/bin/bash
cd "$(dirname "$0")" || exit 1
export PATH="/opt/homebrew/opt/python@3.12/libexec/bin:/opt/homebrew/bin:$PATH"
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' || { echo '需要 Python 3.10 或更新版本'; read -r; exit 1; }
exec python3 novel_lab.py
