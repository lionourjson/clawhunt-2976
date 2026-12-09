"""create settlement statement and event tables"""
from alembic import op
import sqlalchemy as sa

revision = "0001_statement_workflow"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("statements",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(100), nullable=False), sa.Column("site_id", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.Column("created_by", sa.String(100), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False), sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("state", sa.String(32), nullable=False), sa.Column("payable_fen", sa.Integer(), nullable=False),
        sa.Column("withheld_tax_fen", sa.Integer(), nullable=False), sa.Column("net_fen", sa.Integer(), nullable=False),
        sa.Column("recipient", sa.String(200), nullable=False), sa.Column("bank_account", sa.String(200), nullable=False),
        sa.Column("invoice_required", sa.Boolean(), nullable=False), sa.Column("details", sa.String(4000), nullable=False),
        sa.Column("dispute_note", sa.String(2000)), sa.Column("void_reason", sa.String(2000)),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)), sa.Column("paid_at", sa.DateTime(timezone=True)),
        sa.Column("payment_reference", sa.String(200)), sa.Column("invoice_path", sa.String(500)), sa.Column("payment_proof_path", sa.String(500)))
    op.create_table("statement_events",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("statement_id", sa.String(36), nullable=False),
        sa.Column("action", sa.String(100), nullable=False), sa.Column("actor", sa.String(100), nullable=False),
        sa.Column("note", sa.String(2000)), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_statement_events_statement_id", "statement_events", ["statement_id"])


def downgrade():
    op.drop_index("ix_statement_events_statement_id", table_name="statement_events")
    op.drop_table("statement_events")
    op.drop_table("statements")
