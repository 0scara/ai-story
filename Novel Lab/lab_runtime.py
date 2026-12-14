"""Live timing and read-only macOS memory-pressure sampling."""
from contextlib import contextmanager
import os
import re
import subprocess
import sys
import time

DEFAULT_MODELS = ('qwen3.5:4b-mlx', 'qwen3.5:9b-mlx', 'gemma4:12b-mlx')
_memory = (0, {})


@contextmanager
def keep_awake():
    """Prevent idle display and system sleep while a worker is active on macOS."""
    process = None
    if sys.platform == 'darwin':
        try:
            process = subprocess.Popen(
                ['/usr/bin/caffeinate', '-di', '-w', str(os.getpid())],
                stdin=subprocess.DEVNULL, start_new_session=True)
        except OSError as exc:
            print(f'无法启用任务防休眠：{exc}', file=sys.stderr)
    try:
        yield
    finally:
        if process is not None:
            process.terminate()
            process.wait()


def memory():
    global _memory
    now = time.monotonic()
    if now - _memory[0] < 8 and _memory[1]:
        return _memory[1]
    result = {'level': None, 'available_percent': None}
    if sys.platform == 'darwin':
        try:
            level = subprocess.check_output(
                ['/usr/sbin/sysctl', '-n', 'kern.memorystatus_vm_pressure_level'],
                stderr=subprocess.DEVNULL, timeout=2, text=True).strip()
            result['level'] = {'1': 'normal', '2': 'warning', '4': 'critical'}.get(level)
        except (OSError, subprocess.SubprocessError):
            pass
        try:
            report = subprocess.check_output(['/usr/bin/memory_pressure'],
                                             stderr=subprocess.DEVNULL, timeout=2, text=True)
            match = re.search(r'System-wide memory free percentage:\s*(\d+)%', report)
            if match:
                result['available_percent'] = int(match[1])
        except (OSError, subprocess.SubprocessError):
            pass
    _memory = (now, result)
    return result


class Progress:
    def __init__(self):
        self.job = None
        self.started = self.finished = self.total = self.offset = 0

    def begin(self, job, total, offset):
        self.job, self.total, self.offset = job, total, offset
        self.started, self.finished = time.monotonic(), 0

    def snapshot(self, job):
        if job != self.job or not self.finished:
            return {}
        rate = self.finished / max(0.001, time.monotonic() - self.started)
        return {'per_minute': round(rate * 60, 1),
                'eta_seconds': round(max(0, self.total - self.offset - self.finished) / rate)}


progress = Progress()
