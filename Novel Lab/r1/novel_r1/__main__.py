import argparse
import os
import signal
import threading

import uvicorn

from .api import create_app
from .db import Database
from .workflow import run


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("migrate", "serve", "worker"))
    parser.add_argument("--port", type=int, default=8780)
    args = parser.parse_args()
    database = Database()
    app = create_app(database)  # Also validates distinct legacy and R1 data locations.
    database.upgrade()
    if args.command == "serve":
        uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)
    elif args.command == "worker":
        stop = threading.Event()
        for signum in (signal.SIGTERM, signal.SIGINT):
            signal.signal(signum, lambda *_: stop.set())
        print("Novel Lab R1 Worker 已启动", flush=True)
        run(database, stop)


if __name__ == "__main__":
    main()
