#!/bin/bash
set -eu
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:$PATH"
port="${NOVEL_R1_PORT:-8780}"
python=".venv/bin/python"
if [[ ! -x "$python" || ! -f web/dist/index.html ]]; then
  echo "Novel Lab R1 缺少运行环境或前端构建，请查看 README.md。"
  exit 1
fi

"$python" -m novel_r1 migrate
"$python" -m novel_r1 worker &
worker_pid=$!
trap 'kill "$worker_pid" 2>/dev/null || true; wait "$worker_pid" 2>/dev/null || true' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
echo "Novel Lab R1： http://127.0.0.1:$port"
"$python" -m novel_r1 serve --port "$port"
