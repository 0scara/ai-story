"""Persist chapter sections at resumable generation checkpoints."""
from alembic import op

revision = "0010_draft_segments"
down_revision = "0009_covers"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE draft_segments (
        job_id TEXT NOT NULL REFERENCES creative_jobs(id), position INTEGER NOT NULL, attempts INTEGER NOT NULL,
        target INTEGER NOT NULL, body TEXT, result TEXT, error TEXT,
        PRIMARY KEY(job_id,position)
    )""")


def downgrade():
    raise RuntimeError("Restore an independent data backup before downgrading.")
