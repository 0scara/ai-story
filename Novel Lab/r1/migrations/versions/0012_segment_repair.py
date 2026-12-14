"""Keep oversized segment candidates available for bounded local revision."""
from alembic import op

revision = "0012_segment_repair"
down_revision = "0011_public_chart"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE draft_segments ADD COLUMN overflow TEXT")


def downgrade():
    raise RuntimeError("Restore an independent data backup before downgrading.")
