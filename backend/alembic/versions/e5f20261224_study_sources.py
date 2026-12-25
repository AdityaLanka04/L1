"""Attach ContextHub sources to study scopes."""

import sqlalchemy as sa
from alembic import op

revision = "e5f20261224"
down_revision = "d4e20261215"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "study_sources",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "syllabus_id",
            sa.Integer,
            sa.ForeignKey("study_syllabuses.id"),
            nullable=False,
        ),
        sa.Column("subject_id", sa.String(100), nullable=False),
        sa.Column("chapter_id", sa.String(100), nullable=False),
        sa.Column(
            "document_id",
            sa.Integer,
            sa.ForeignKey("context_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "user_id",
            "syllabus_id",
            "subject_id",
            "chapter_id",
            "document_id",
            name="uq_study_source_scope",
        ),
    )
    op.create_index("ix_study_sources_user_id", "study_sources", ["user_id"])


def downgrade():
    op.drop_table("study_sources")
