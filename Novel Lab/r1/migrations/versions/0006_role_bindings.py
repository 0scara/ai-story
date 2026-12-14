"""Local role bindings and approved release metadata linked to manuscript commits."""
from alembic import op

revision="0006_role_bindings"
down_revision="0005_creative"
branch_labels=None
depends_on=None


def upgrade():
    op.execute("""CREATE TABLE model_bindings (
        scope TEXT NOT NULL, project_id TEXT REFERENCES projects(id), role TEXT NOT NULL,
        config TEXT NOT NULL, PRIMARY KEY(scope,role),
        CHECK((scope='global' AND project_id IS NULL) OR scope=project_id)
    )""")
    op.execute("""CREATE TABLE release_versions (
        project_id TEXT NOT NULL REFERENCES projects(id), revision INTEGER NOT NULL,
        job_id TEXT NOT NULL UNIQUE REFERENCES creative_jobs(id), signature TEXT NOT NULL,
        content TEXT NOT NULL, created TEXT NOT NULL, PRIMARY KEY(project_id,revision)
    )""")


def downgrade():
    raise RuntimeError("Restore an independent data backup before downgrading.")
