"""Record expression baselines separately from original sample text."""
from alembic import op

revision="0022_style_baseline"
down_revision="0021_quality_debt"
branch_labels=None
depends_on=None


def upgrade():
    op.execute("""CREATE TABLE style_baselines (
        project_id TEXT NOT NULL REFERENCES projects(id), revision INTEGER NOT NULL,
        content TEXT NOT NULL, created TEXT NOT NULL, PRIMARY KEY(project_id,revision)
    )""")
    op.execute("""CREATE TABLE style_bindings (
        project_id TEXT PRIMARY KEY REFERENCES projects(id), revision INTEGER NOT NULL,
        FOREIGN KEY(project_id,revision) REFERENCES style_baselines(project_id,revision)
    )""")


def downgrade():
    raise RuntimeError("Restore an independent data backup before downgrading.")
