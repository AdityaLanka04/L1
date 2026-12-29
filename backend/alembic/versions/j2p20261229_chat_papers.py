"""Keep private paper reviews and prevent duplicate observations on retries."""
import sqlalchemy as sa
from alembic import op

revision = "j2p20261229"
down_revision = "j1c20261229"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "chat_papers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("questions", sa.JSON(), nullable=False),
        sa.Column("coverage_warning", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("user_id", "digest", name="uq_chat_papers_owner_digest"),
    )


def downgrade():
    op.drop_table("chat_papers")
