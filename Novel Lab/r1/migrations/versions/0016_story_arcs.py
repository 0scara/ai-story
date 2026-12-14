"""Version new story arcs against the preceding official manuscript."""
from alembic import op

revision = "0016_story_arcs"
down_revision = "0015_audit_repairs"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE story_arcs (
        project_id TEXT NOT NULL REFERENCES projects(id), arc INTEGER NOT NULL,
        job_id TEXT NOT NULL UNIQUE REFERENCES creative_jobs(id), start_position INTEGER NOT NULL,
        end_position INTEGER NOT NULL, title TEXT NOT NULL, summary TEXT NOT NULL,
        baseline_signature TEXT NOT NULL, created TEXT NOT NULL,
        PRIMARY KEY(project_id,arc)
    )""")


def downgrade():
    raise RuntimeError("Restore an independent data backup before downgrading.")
