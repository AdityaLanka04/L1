"""Separate teacher Canvas access and roster matches. Bind dashboard tutors to a class."""
import sqlalchemy as sa
from alembic import op

revision = 'j1c20261229'
down_revision = 'j0m20261229'
branch_labels = depends_on = None


def upgrade():
    op.add_column('course_chats', sa.Column('use_context_hub', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table('teacher_lms_grants',
        sa.Column('organization_id', sa.Integer(), sa.ForeignKey('organization_lms.organization_id', ondelete='CASCADE'), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('credentials', sa.Text()), sa.Column('expires_at', sa.DateTime()),
        sa.Column('account_name', sa.String(200)), sa.Column('state_hash', sa.String(64), unique=True),
        sa.Column('state_expires_at', sa.DateTime()),
        sa.Column('state_section_id', sa.Integer(), sa.ForeignKey('class_sections.id', ondelete='SET NULL')))
    op.create_table('section_lms_students',
        sa.Column('section_id', sa.Integer(), sa.ForeignKey('section_lms_links.section_id', ondelete='CASCADE'), primary_key=True),
        sa.Column('student_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('external_user_id', sa.String(30), nullable=False),
        sa.UniqueConstraint('section_id', 'external_user_id', name='uq_section_canvas_student'))


def downgrade():
    op.drop_table('section_lms_students')
    op.drop_table('teacher_lms_grants')
    op.drop_column('course_chats', 'use_context_hub')
