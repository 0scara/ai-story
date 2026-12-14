"""Persist market reports, corpus permissions, and resumable evidence analysis."""
from alembic import op

revision = "0014_research"
down_revision = "0013_chapter_search"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE research_jobs (
        id TEXT PRIMARY KEY, request_key TEXT NOT NULL UNIQUE, fingerprint TEXT NOT NULL,
        kind TEXT NOT NULL CHECK(kind IN ('market','corpus')), title TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('plan','queued','running','pausing','paused','review','done','failed','cancelled')),
        snapshot TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL
    )""")
    op.execute("CREATE INDEX research_queue ON research_jobs(state,created)")
    op.execute("""CREATE TABLE research_steps (
        job_id TEXT NOT NULL REFERENCES research_jobs(id), position INTEGER NOT NULL,
        input TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('queued','running','done','failed')),
        attempts INTEGER NOT NULL DEFAULT 0, output TEXT, error TEXT,
        PRIMARY KEY(job_id,position)
    )""")
    op.execute("""CREATE TABLE research_methods (
        job_id TEXT NOT NULL, position INTEGER NOT NULL, choice INTEGER NOT NULL,
        asset_id TEXT NOT NULL UNIQUE REFERENCES writing_assets(id),
        PRIMARY KEY(job_id,position,choice), FOREIGN KEY(job_id,position) REFERENCES research_steps(job_id,position)
    )""")


def downgrade():
    raise RuntimeError("Restore an independent data backup before downgrading.")
