"""Reviewed study assignments and private class-grounded conversations."""
from alembic import op
import sqlalchemy as sa

revision = 'a7b20261225'
down_revision = 'f6a20261224'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'class_studies',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('section_id', sa.Integer, sa.ForeignKey('class_sections.id', ondelete='CASCADE'), nullable=False),
        sa.Column('created_by', sa.Integer, sa.ForeignKey('users.id'), nullable=False),
        sa.Column('material_id', sa.Integer, sa.ForeignKey('course_materials.id', ondelete='SET NULL')),
        sa.Column('checkpoint_id', sa.Integer, sa.ForeignKey('learning_checkpoints.id'), unique=True),
        sa.Column('kind', sa.String(20), nullable=False),
        sa.Column('title', sa.String(180), nullable=False),
        sa.Column('chapter', sa.String(120), nullable=False),
        sa.Column('content', sa.JSON, nullable=False),
        sa.Column('due_at', sa.DateTime),
        sa.Column('revision', sa.Integer, nullable=False),
        sa.Column('status', sa.String(20), nullable=False),
        sa.Column('published_at', sa.DateTime),
        sa.Column('created_at', sa.DateTime, nullable=False),
    )
    op.create_index('ix_class_studies_section_id', 'class_studies', ['section_id'])
    op.create_table(
        'class_study_progress',
        sa.Column('study_id', sa.Integer, sa.ForeignKey('class_studies.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('student_id', sa.Integer, sa.ForeignKey('users.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('steps', sa.Integer, nullable=False),
        sa.Column('completed_at', sa.DateTime),
    )
    op.create_table(
        'course_chats',
        sa.Column('chat_id', sa.Integer, sa.ForeignKey('chat_sessions.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('section_id', sa.Integer, sa.ForeignKey('class_sections.id', ondelete='CASCADE'), nullable=False),
        sa.Column('material_ids', sa.JSON, nullable=False),
        sa.Column('study_id', sa.Integer, sa.ForeignKey('class_studies.id', ondelete='CASCADE')),
    )
    op.create_table(
        'course_material_text',
        sa.Column('material_id', sa.Integer, sa.ForeignKey('course_materials.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('source_key', sa.String(64), nullable=False),
        sa.Column('content', sa.Text, nullable=False),
    )


def downgrade():
    for name in ('course_material_text', 'course_chats', 'class_study_progress', 'class_studies'):
        op.drop_table(name)
