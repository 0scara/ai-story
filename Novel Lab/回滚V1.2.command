#!/bin/bash
script_dir="$(cd "$(dirname "$0")" && pwd)" || exit 1
export PATH="/opt/homebrew/opt/python@3.12/libexec/bin:/opt/homebrew/bin:$PATH"
python3 "$script_dir/upgrade_v12.py" rollback "$@"
status=$?
if [ -t 0 ]; then read -r -p "按回车关闭窗口 "; fi
exit "$status"
