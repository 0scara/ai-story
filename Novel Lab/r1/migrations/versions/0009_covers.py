"""Versioned, project-isolated cover assets."""
from alembic import op

revision = "0009_covers"
down_revision = "0008_library_actions"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE project_covers (
        project_id TEXT NOT NULL REFERENCES projects(id), revision INTEGER NOT NULL,
        media_type TEXT NOT NULL CHECK(media_type IN ('image/jpeg','image/png')),
        width INTEGER NOT NULL, height INTEGER NOT NULL, data BLOB NOT NULL,
        sha256 TEXT NOT NULL, created TEXT NOT NULL,
        PRIMARY KEY(project_id,revision), UNIQUE(project_id,sha256)
    )""")
    op.execute("""CREATE TABLE selected_covers (
        project_id TEXT PRIMARY KEY REFERENCES projects(id), revision INTEGER NOT NULL,
        FOREIGN KEY(project_id,revision) REFERENCES project_covers(project_id,revision)
    )""")


def downgrade():
    raise RuntimeError("Restore an independent data backup before downgrading.")
