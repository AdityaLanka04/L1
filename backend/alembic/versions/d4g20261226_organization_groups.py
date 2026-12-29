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
    if op.get_context().dialect.name == 'sqlite':
        # Rebuilding class_sections would cascade deletes to enrolments and class work.
        op.execute('ALTER TABLE class_sections ADD COLUMN group_id INTEGER REFERENCES organization_groups(id) ON DELETE SET NULL')
    else:
        op.add_column('class_sections', sa.Column('group_id', sa.Integer(), nullable=True))
        op.create_foreign_key('fk_class_sections_group_id', 'class_sections', 'organization_groups', ['group_id'], ['id'], ondelete='SET NULL')
    op.create_index('ix_class_sections_group_id', 'class_sections', ['group_id'])


def downgrade():
    op.drop_index('ix_class_sections_group_id', table_name='class_sections')
    if op.get_context().dialect.name != 'sqlite':
        op.drop_constraint('fk_class_sections_group_id', 'class_sections', type_='foreignkey')
    op.drop_column('class_sections', 'group_id')
    op.drop_index('ix_organization_groups_organization_id', table_name='organization_groups')
    op.drop_table('organization_groups')
