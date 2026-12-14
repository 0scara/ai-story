"""Persist locally generated ideas, outlines and chapter draft candidates."""
from alembic import op

revision="0005_creative"
down_revision="0004_market"
branch_labels=None
depends_on=None


def upgrade():
    op.execute("""CREATE TABLE creative_jobs (
        id TEXT PRIMARY KEY, request_key TEXT NOT NULL UNIQUE, fingerprint TEXT NOT NULL,
        kind TEXT NOT NULL CHECK(kind IN ('ideas','outline','draft','package','audit')),
        title TEXT NOT NULL, project_id TEXT REFERENCES projects(id), chapter_id TEXT REFERENCES chapters(id),
        state TEXT NOT NULL CHECK(state IN ('plan','queued','running','pausing','paused','review','done','failed','cancelled')),
        snapshot TEXT NOT NULL, output TEXT, accepted TEXT, error TEXT,
        attempts INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL, updated TEXT NOT NULL
    )""")
    op.execute("CREATE INDEX creative_jobs_queue ON creative_jobs(state,created)")


def downgrade():
    raise RuntimeError("Restore an independent data backup before downgrading.")
