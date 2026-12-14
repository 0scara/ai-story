"""Check that a running local Studio serves this checkout's backend and frontend."""

import argparse
import hashlib
import json
from urllib.error import URLError
from urllib.request import urlopen

from studio import BASE, backend_fingerprint


def main():
    parser = argparse.ArgumentParser(description='检查本机 Novel Studio 是否已加载当前代码')
    parser.add_argument('--port', type=int, default=8766)
    args = parser.parse_args()
    address = f'http://127.0.0.1:{args.port}'
    try:
        with urlopen(address + '/health', timeout=4) as response:
            health = json.load(response)
        if not isinstance(health, dict) or health.get('app') != 'Novel Studio':
            parser.exit(1, '此端口返回的服务不是 Novel Studio。\n')
        with urlopen(address + '/', timeout=4) as response:
            served_frontend = response.headers.get('X-Studio-Frontend')
        local_frontend = hashlib.sha256((BASE / 'index.html').read_text().encode()).hexdigest()
        failures = []
        if health.get('backend_fingerprint') != backend_fingerprint():
            failures.append('运行中的后端与当前代码不一致，或该进程缺少版本标记。')
        if served_frontend != local_frontend:
            failures.append('运行中的首页与当前代码不一致，或该进程缺少版本标记。')
        if failures:
            parser.exit(1, '\n'.join(failures) + '\n')
    except (URLError, OSError, ValueError) as error:
        parser.exit(1, f'无法验证本机 Studio：{error}\n')
    print('Novel Studio 的运行后端和首页均与本地源码一致。')


if __name__ == '__main__':
    main()
