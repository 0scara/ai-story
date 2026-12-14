"""Chapter contracts, confirmed manuscript versions and version-bound facts."""
from alembic import op

revision = "0003_manuscript"
down_revision = "0002_experiments"
branch_labels = None
depends_on = None


def upgrade():
    for statement in (
        """CREATE TABLE chapter_contracts (
            chapter_id TEXT NOT NULL REFERENCES chapters(id), revision INTEGER NOT NULL,
            content TEXT NOT NULL, created TEXT NOT NULL, PRIMARY KEY(chapter_id,revision)
        )""",
        """CREATE TABLE formal_commits (
            id TEXT PRIMARY KEY, chapter_id TEXT NOT NULL REFERENCES chapters(id), version_id TEXT NOT NULL,
            contract_revision INTEGER NOT NULL, parent_id TEXT, request_key TEXT NOT NULL UNIQUE,
            fingerprint TEXT NOT NULL, review TEXT NOT NULL, created TEXT NOT NULL,
            UNIQUE(chapter_id,id), FOREIGN KEY(chapter_id,version_id) REFERENCES versions(chapter_id,id),
            FOREIGN KEY(chapter_id,parent_id) REFERENCES formal_commits(chapter_id,id),
            FOREIGN KEY(chapter_id,contract_revision) REFERENCES chapter_contracts(chapter_id,revision)
        )""",
        """CREATE TABLE official_chapters (
            chapter_id TEXT PRIMARY KEY REFERENCES chapters(id), commit_id TEXT NOT NULL,
            needs_review INTEGER NOT NULL CHECK(needs_review IN(0,1)),
            FOREIGN KEY(chapter_id,commit_id) REFERENCES formal_commits(chapter_id,id)
        )""",
        """CREATE TABLE formal_facts (
            commit_id TEXT NOT NULL REFERENCES formal_commits(id), fact_key TEXT NOT NULL,
            value TEXT NOT NULL, evidence TEXT NOT NULL, PRIMARY KEY(commit_id,fact_key)
        )""",
    ):
        op.execute(statement)


def downgrade():
    raise RuntimeError("Restore an independent backup to roll back manuscript data.")
