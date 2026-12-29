"""Online school licence payments through Stripe Checkout."""
from alembic import op
import sqlalchemy as sa

revision = 'h8p20261229'
down_revision = 'g7t20261229'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('organization_payments',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('organization_id', sa.Integer(), sa.ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('seats', sa.Integer(), nullable=False),
        sa.Column('months', sa.Integer(), nullable=False),
        sa.Column('amount_minor', sa.Integer(), nullable=False),
        sa.Column('currency', sa.String(3), nullable=False),
        sa.Column('status', sa.String(20), nullable=False, server_default='pending'),
        sa.Column('stripe_session_id', sa.String(255), nullable=True, unique=True),
        sa.Column('stripe_payment_intent', sa.String(255), nullable=True),
        sa.Column('license_expires_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('paid_at', sa.DateTime(), nullable=True))
    op.create_index('ix_organization_payments_organization_id', 'organization_payments', ['organization_id'])


def downgrade():
    op.drop_index('ix_organization_payments_organization_id', 'organization_payments')
    op.drop_table('organization_payments')
