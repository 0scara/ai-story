"""Reversible project lifecycle and idempotent imports."""
from alembic import op

revision = "0008_library_actions"
down_revision = "0007_chapter_audit"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE projects ADD COLUMN state TEXT NOT NULL DEFAULT 'active'
        CHECK(state IN ('active','archived','trashed'))""")
    op.execute("""CREATE TABLE library_requests (
        request_key TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, project_id TEXT NOT NULL REFERENCES projects(id)
    )""")


def downgrade():
    raise RuntimeError("Restore an independent data backup before downgrading.")
