"""Versioned local writing assets and persisted blind experiments."""
from alembic import op

revision = "0002_experiments"
down_revision = "0001_workspace"
branch_labels = None
depends_on = None


def upgrade():
    for statement in (
        """CREATE TABLE writing_assets (
            id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('prompt','skill')),
            current_revision INTEGER NOT NULL, enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
            FOREIGN KEY(id,current_revision) REFERENCES writing_asset_versions(asset_id,revision)
                DEFERRABLE INITIALLY DEFERRED
        )""",
        """CREATE TABLE writing_asset_versions (
            asset_id TEXT NOT NULL REFERENCES writing_assets(id), revision INTEGER NOT NULL,
            name TEXT NOT NULL, description TEXT NOT NULL, role TEXT NOT NULL,
            source TEXT NOT NULL, license TEXT NOT NULL, scope TEXT NOT NULL, template TEXT NOT NULL,
            resources TEXT NOT NULL, created TEXT NOT NULL, PRIMARY KEY(asset_id,revision)
        )""",
        """CREATE TABLE experiments (
            id TEXT PRIMARY KEY, request_key TEXT NOT NULL UNIQUE, fingerprint TEXT NOT NULL,
            title TEXT NOT NULL, input TEXT NOT NULL, context TEXT NOT NULL,
            target INTEGER NOT NULL, rubric TEXT NOT NULL,
            state TEXT NOT NULL CHECK(state IN ('plan','queued','running','pausing','paused','review','revealed','cancelled')),
            created TEXT NOT NULL, updated TEXT NOT NULL
        )""",
        """CREATE TABLE experiment_samples (
            id TEXT PRIMARY KEY, experiment_id TEXT NOT NULL REFERENCES experiments(id),
            position INTEGER NOT NULL, arm TEXT NOT NULL, config TEXT NOT NULL, messages TEXT NOT NULL,
            assets TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('queued','running','completed','failed','cancelled')),
            attempts INTEGER NOT NULL DEFAULT 0, body TEXT, result TEXT, error TEXT,
            UNIQUE(experiment_id,position)
        )""",
        "CREATE INDEX experiment_samples_queue ON experiment_samples(experiment_id,state,position)",
        """CREATE TABLE experiment_scores (
            sample_id TEXT PRIMARY KEY REFERENCES experiment_samples(id),
            scores TEXT NOT NULL, notes TEXT NOT NULL, created TEXT NOT NULL
        )""",
    ):
        op.execute(statement)


def downgrade():
    raise RuntimeError("Restore an independent database snapshot to roll back R1 data.")
