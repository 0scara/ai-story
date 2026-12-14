"""Store reader feedback as source-attributed local snapshots."""
from alembic import op

revision="0018_reader_feedback"
down_revision="0017_author_profiles"
branch_labels=None
depends_on=None


def upgrade():
    op.execute("""CREATE TABLE reader_feedback (
        id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
        source TEXT NOT NULL, period_start TEXT NOT NULL, period_end TEXT NOT NULL,
        content TEXT NOT NULL, created TEXT NOT NULL,
        UNIQUE(project_id,source,period_start,period_end)
    )""")


def downgrade():
    raise RuntimeError("Restore an independent data backup before downgrading.")
