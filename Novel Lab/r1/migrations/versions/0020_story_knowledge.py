"""Version author-approved knowledge timelines."""
from alembic import op

revision = "0020_story_knowledge"
down_revision = "0019_promotion_plans"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE story_knowledge (
        project_id TEXT NOT NULL REFERENCES projects(id),
        revision INTEGER NOT NULL,
        content TEXT NOT NULL,
        created TEXT NOT NULL,
        PRIMARY KEY(project_id,revision)
    )""")


def downgrade():
    raise RuntimeError("Restore an independent data backup before downgrading.")
