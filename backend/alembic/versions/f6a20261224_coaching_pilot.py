"""Add sourced checkpoint assignments, written responses, and retries."""

import sqlalchemy as sa
from alembic import op

revision = 'f6a20261224'
down_revision = 'e5f20261224'
branch_labels = None
depends_on = None


def upgrade():
    for column in (
        sa.Column('due_at', sa.DateTime), sa.Column('written_prompt', sa.Text),
        sa.Column('written_rubric', sa.Text), sa.Column('launch_key', sa.String(36)),
    ):
        op.add_column('learning_checkpoints', column)
    op.add_column('checkpoint_attempts', sa.Column('written_response', sa.Text))
    if op.get_context().dialect.name == 'sqlite':
        # Inline nullable references preserve existing rows and inbound foreign keys.
        op.execute('ALTER TABLE learning_checkpoints ADD COLUMN material_id INTEGER REFERENCES course_materials(id) ON DELETE SET NULL')
        op.execute('ALTER TABLE checkpoint_attempts ADD COLUMN estimate_job_id INTEGER REFERENCES ai_jobs(id) ON DELETE SET NULL')
    else:
        op.add_column('learning_checkpoints', sa.Column('material_id', sa.Integer, sa.ForeignKey('course_materials.id', ondelete='SET NULL')))
        op.add_column('checkpoint_attempts', sa.Column('estimate_job_id', sa.Integer, sa.ForeignKey('ai_jobs.id', ondelete='SET NULL')))
    op.create_index('uq_checkpoint_launch', 'learning_checkpoints', ['section_id', 'launch_key'], unique=True)
    op.create_table(
        'checkpoint_retries',
        sa.Column('attempt_id', sa.Integer, sa.ForeignKey('checkpoint_attempts.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('results', sa.JSON, nullable=False),
        sa.Column('submitted_at', sa.DateTime, nullable=False),
    )


def downgrade():
    op.drop_table('checkpoint_retries')
    op.drop_index('uq_checkpoint_launch', table_name='learning_checkpoints')
    for column in ('estimate_job_id', 'written_response'):
        op.drop_column('checkpoint_attempts', column)
    for column in ('launch_key', 'written_rubric', 'written_prompt', 'due_at', 'material_id'):
        op.drop_column('learning_checkpoints', column)
