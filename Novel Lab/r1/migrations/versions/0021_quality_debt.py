"""Persist deferred nonblocking issues and their review history."""
from alembic import op

revision = "0021_quality_debt"
down_revision = "0020_story_knowledge"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE quality_debt (
        id TEXT PRIMARY KEY, chapter_id TEXT NOT NULL REFERENCES chapters(id),
        audit_id TEXT NOT NULL REFERENCES chapter_audits(job_id), issue_index INTEGER NOT NULL,
        severity TEXT NOT NULL CHECK(severity IN ('一般','建议')), issue TEXT NOT NULL,
        evidence TEXT NOT NULL, due_chapter_id TEXT NOT NULL REFERENCES chapters(id),
        UNIQUE(audit_id,issue_index)
    )""")
    op.execute("""CREATE TABLE quality_debt_events (
        debt_id TEXT NOT NULL REFERENCES quality_debt(id), revision INTEGER NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('待处理','处理中','已修复','已接受','已撤销')),
        note TEXT NOT NULL, version_id TEXT NOT NULL REFERENCES versions(id), created TEXT NOT NULL,
        PRIMARY KEY(debt_id,revision)
    )""")


def downgrade():
    raise RuntimeError("Restore an independent data backup before downgrading.")
