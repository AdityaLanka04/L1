"""Grade / exam batch groups above subject classes."""
from alembic import op
import sqlalchemy as sa

revision = 'd4g20261226'
down_revision = 'c3b20260922'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('organization_groups',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('organization_id', sa.Integer(), sa.ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False),
        sa.Column('name', sa.String(80), nullable=False),
        sa.Column('status', sa.String(20), nullable=False, server_default='active'),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('organization_id', 'name', name='uq_organization_group_name'))
    op.create_index('ix_organization_groups_organization_id', 'organization_groups', ['organization_id'])
    with op.batch_alter_table('class_sections') as b:
        b.add_column(sa.Column('group_id', sa.Integer(), nullable=True))
        b.create_foreign_key('fk_class_sections_group_id', 'organization_groups', ['group_id'], ['id'], ondelete='SET NULL')
        b.create_index('ix_class_sections_group_id', ['group_id'])


def downgrade():
    with op.batch_alter_table('class_sections') as b:
        b.drop_index('ix_class_sections_group_id')
        b.drop_constraint('fk_class_sections_group_id', type_='foreignkey')
        b.drop_column('group_id')
    op.drop_index('ix_organization_groups_organization_id', table_name='organization_groups')
    op.drop_table('organization_groups')
