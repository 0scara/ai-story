"""Authorized manually captured market evidence and immutable snapshots."""
from alembic import op

revision="0004_market"
down_revision="0003_manuscript"
branch_labels=None
depends_on=None


def upgrade():
    for statement in (
        """CREATE TABLE market_sources (
            id TEXT PRIMARY KEY, platform TEXT NOT NULL, chart TEXT NOT NULL, methodology TEXT NOT NULL,
            url TEXT NOT NULL, license TEXT NOT NULL, enabled INTEGER NOT NULL CHECK(enabled IN(0,1)),
            UNIQUE(platform,chart,methodology,url)
        )""",
        """CREATE TABLE market_snapshots (
            id TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES market_sources(id),
            captured TEXT NOT NULL, imported TEXT NOT NULL, fingerprint TEXT NOT NULL,
            UNIQUE(source_id,captured)
        )""",
        """CREATE TABLE market_evidence (
            snapshot_id TEXT NOT NULL REFERENCES market_snapshots(id),
            rank INTEGER NOT NULL CHECK(rank>0), identity TEXT NOT NULL,
            title TEXT NOT NULL, author TEXT NOT NULL, url TEXT NOT NULL, genre TEXT NOT NULL,
            excerpt TEXT NOT NULL, PRIMARY KEY(snapshot_id,rank), UNIQUE(snapshot_id,identity)
        )""",
    ):
        op.execute(statement)


def downgrade():
    raise RuntimeError("Restore an independent data backup before downgrading.")
