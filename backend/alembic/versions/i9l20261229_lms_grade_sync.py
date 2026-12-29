"""Canvas LMS connection and grade passback links."""
from alembic import op
import sqlalchemy as sa

revision = 'i9l20261229'
down_revision = 'h8p20261229'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('organization_lms',
        sa.Column('organization_id', sa.Integer(), sa.ForeignKey('organizations.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('provider', sa.String(20), nullable=False, server_default='canvas'),
        sa.Column('base_url', sa.String(300), nullable=False),
        sa.Column('token_encrypted', sa.Text(), nullable=False),
        sa.Column('account_name', sa.String(200), nullable=True),
        sa.Column('updated_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now()))
    op.create_table('section_lms_links',
        sa.Column('section_id', sa.Integer(), sa.ForeignKey('class_sections.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('external_course_id', sa.String(64), nullable=False),
        sa.Column('external_course_name', sa.String(255), nullable=True),
        sa.Column('last_synced_at', sa.DateTime(), nullable=True),
        sa.Column('last_result', sa.JSON(), nullable=True),
        sa.Column('updated_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True))
    op.create_table('assignment_lms_links',
        sa.Column('assignment_id', sa.Integer(), sa.ForeignKey('assignments.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('external_course_id', sa.String(64), nullable=False),
        sa.Column('external_assignment_id', sa.String(64), nullable=False))


def downgrade():
    op.drop_table('assignment_lms_links')
    op.drop_table('section_lms_links')
    op.drop_table('organization_lms')
