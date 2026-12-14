"""Track external source adapters and their last actual collection status."""
from alembic import op

revision = "0011_public_chart"
down_revision = "0010_draft_segments"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE market_snapshots ADD COLUMN source_url TEXT")
    op.execute("ALTER TABLE market_sources ADD COLUMN connector TEXT")
    op.execute("ALTER TABLE market_sources ADD COLUMN last_attempt TEXT")
    op.execute("ALTER TABLE market_sources ADD COLUMN last_status TEXT")
    op.execute("ALTER TABLE market_sources ADD COLUMN last_error TEXT")
    op.execute("CREATE UNIQUE INDEX market_source_connector ON market_sources(connector) WHERE connector IS NOT NULL")


def downgrade():
    raise RuntimeError("Restore an independent data backup before downgrading.")
