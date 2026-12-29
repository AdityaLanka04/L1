"""Record whether each school invitation was emailed."""
from alembic import op
import sqlalchemy as sa

revision = 'f6i20261228'
down_revision = 'e5s20261228'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('organization_invites') as batch:
        batch.add_column(sa.Column('delivery', sa.String(20), nullable=False, server_default='link'))
        batch.add_column(sa.Column('delivered_at', sa.DateTime(), nullable=True))
        batch.add_column(sa.Column('delivery_error', sa.String(200), nullable=True))


def downgrade():
    with op.batch_alter_table('organization_invites') as batch:
        batch.drop_column('delivery_error')
        batch.drop_column('delivered_at')
        batch.drop_column('delivery')
