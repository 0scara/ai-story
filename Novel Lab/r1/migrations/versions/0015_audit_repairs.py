"""Record causally linked, limited repair and re-audit rounds."""
from alembic import op

revision = "0015_audit_repairs"
down_revision = "0014_research"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE audit_repairs (
        task_id TEXT PRIMARY KEY REFERENCES tasks(id), request_key TEXT NOT NULL UNIQUE,
        audit_id TEXT NOT NULL REFERENCES chapter_audits(job_id), root_audit_id TEXT NOT NULL REFERENCES chapter_audits(job_id),
        issue_index INTEGER NOT NULL, round INTEGER NOT NULL CHECK(round IN (1,2)),
        post_audit_id TEXT UNIQUE REFERENCES creative_jobs(id)
    )""")


def downgrade():
    raise RuntimeError("Restore an independent data backup before downgrading.")
