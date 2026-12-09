"""track pending age and apply common audit columns"""
from alembic import op
import sqlalchemy as sa

revision = "0002_pending_since_event_scope"
down_revision = "0001_statement_workflow"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("statements", sa.Column("pending_since", sa.DateTime(timezone=True), nullable=True))
    op.add_column("statement_events", sa.Column("org_id", sa.String(100), nullable=False, server_default="test-org"))
    op.add_column("statement_events", sa.Column("site_id", sa.String(100), nullable=False, server_default="test-site"))
    op.add_column("statement_events", sa.Column("created_by", sa.String(100), nullable=False, server_default="system"))
    op.add_column("statement_events", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")))
    op.add_column("statement_events", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column("statement_events", "deleted_at")
    op.drop_column("statement_events", "updated_at")
    op.drop_column("statement_events", "created_by")
    op.drop_column("statement_events", "site_id")
    op.drop_column("statement_events", "org_id")
    op.drop_column("statements", "pending_since")
