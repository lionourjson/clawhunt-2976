"""add explicit settlement period for payment list filtering"""
from alembic import op
import sqlalchemy as sa

revision = "0002_settlement_period"
down_revision = "0002_pending_since_event_scope"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("statements", sa.Column("settlement_period", sa.String(100), nullable=True))


def downgrade():
    op.drop_column("statements", "settlement_period")
