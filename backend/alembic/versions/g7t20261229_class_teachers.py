"""Co-teachers on a class and teachers assigned to a whole group."""
from alembic import op
import sqlalchemy as sa

revision = 'g7t20261229'
down_revision = 'f6i20261228'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('section_teachers',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('section_id', sa.Integer(), sa.ForeignKey('class_sections.id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('section_id', 'user_id', name='uq_section_teacher'))
    op.create_index('ix_section_teachers_section_id', 'section_teachers', ['section_id'])
    op.create_index('ix_section_teachers_user_id', 'section_teachers', ['user_id'])
    op.create_table('group_teachers',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('group_id', sa.Integer(), sa.ForeignKey('organization_groups.id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('group_id', 'user_id', name='uq_group_teacher'))
    op.create_index('ix_group_teachers_group_id', 'group_teachers', ['group_id'])
    op.create_index('ix_group_teachers_user_id', 'group_teachers', ['user_id'])


def downgrade():
    op.drop_index('ix_group_teachers_user_id', 'group_teachers')
    op.drop_index('ix_group_teachers_group_id', 'group_teachers')
    op.drop_table('group_teachers')
    op.drop_index('ix_section_teachers_user_id', 'section_teachers')
    op.drop_index('ix_section_teachers_section_id', 'section_teachers')
    op.drop_table('section_teachers')
