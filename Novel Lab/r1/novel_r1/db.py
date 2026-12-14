"""Database location, transaction boundaries and Alembic bootstrap."""
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, create_engine, event

ROOT = Path(__file__).resolve().parents[1]


class Problem(Exception):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def one(connection, sql, args=(), message="记录不存在"):
    row = connection.exec_driver_sql(sql, args).mappings().first()
    if row is None:
        raise Problem(404, message)
    return dict(row)


def many(connection, sql, args=()):
    return [dict(row) for row in connection.exec_driver_sql(sql, args).mappings()]


class Database:
    def __init__(self, path=None):
        self.path = Path(path or os.getenv("NOVEL_R1_DB", ROOT / "data" / "novel_r1.sqlite")).resolve()
        self.engine = create_engine(URL.create("sqlite", database=str(self.path)))
        event.listen(self.engine, "connect", self.configure)

    @staticmethod
    def configure(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=5000")

    def upgrade(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA journal_mode=WAL")
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            config = Config()
            config.set_main_option("script_location", str(ROOT / "migrations"))
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
            connection.commit()
        self.path.chmod(0o600)

    @contextmanager
    def write(self):
        with self.engine.begin() as connection:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            yield connection
