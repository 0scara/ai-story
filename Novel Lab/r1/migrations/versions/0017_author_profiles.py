"""Version explicit author directions and the evidence available at confirmation."""
from alembic import op

revision = "0017_author_profiles"
down_revision = "0016_story_arcs"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE author_profiles (
        scope TEXT NOT NULL, project_id TEXT REFERENCES projects(id), revision INTEGER NOT NULL,
        mode TEXT NOT NULL CHECK(mode IN ('inherit','apply','off')), guidance TEXT NOT NULL,
        source TEXT NOT NULL, evidence TEXT NOT NULL, created TEXT NOT NULL,
        PRIMARY KEY(scope,revision),
        CHECK((scope='global' AND project_id IS NULL) OR (project_id IS NOT NULL AND scope=project_id))
    )""")


def downgrade():
    raise RuntimeError("Restore an independent data backup before downgrading.")
