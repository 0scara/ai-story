"""Store approved promotion plans independently from book metadata."""
from alembic import op

revision="0019_promotion_plans"
down_revision="0018_reader_feedback"
branch_labels=None
depends_on=None


def upgrade():
    op.execute("""CREATE TABLE promotion_plans (
        project_id TEXT NOT NULL REFERENCES projects(id), revision INTEGER NOT NULL,
        job_id TEXT NOT NULL UNIQUE REFERENCES creative_jobs(id),
        edition_signature TEXT NOT NULL, release_revision INTEGER NOT NULL, created TEXT NOT NULL,
        PRIMARY KEY(project_id,revision)
    )""")


def downgrade():
    raise RuntimeError("Restore an independent data backup before downgrading.")
