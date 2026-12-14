"""Bind model review and candidate facts to exact chapter and contract versions."""
from alembic import op

revision = "0007_chapter_audit"
down_revision = "0006_role_bindings"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE chapters ADD COLUMN planned_characters INTEGER CHECK(planned_characters BETWEEN 80 AND 2500)")
    op.execute("""CREATE TABLE chapter_audits (
        job_id TEXT PRIMARY KEY REFERENCES creative_jobs(id),
        chapter_id TEXT NOT NULL, version_id TEXT NOT NULL, contract_revision INTEGER NOT NULL,
        content TEXT NOT NULL, created TEXT NOT NULL,
        FOREIGN KEY(chapter_id,version_id) REFERENCES versions(chapter_id,id),
        FOREIGN KEY(chapter_id,contract_revision) REFERENCES chapter_contracts(chapter_id,revision)
    )""")
    op.execute("CREATE INDEX chapter_audits_scope ON chapter_audits(chapter_id,version_id,contract_revision,created)")


def downgrade():
    raise RuntimeError("Restore an independent data backup before downgrading.")
