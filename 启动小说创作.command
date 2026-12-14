#!/bin/zsh
set -eu

root="${0:A:h}"
url='http://127.0.0.1:8766/'
if curl -fsS --max-time 2 "${url}health" 2>/dev/null | /usr/bin/grep -q '"app":"Novel Studio"'; then
  exec /usr/bin/open "$url"
fi

export PATH="/opt/homebrew/opt/python@3.12/libexec/bin:/opt/homebrew/bin:$PATH"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || {
  print -u2 'Novel Studio 需要 Python 3.10 或更新版本。'
  exit 1
}
exec python3 -B "$root/Novel Studio/studio.py"
