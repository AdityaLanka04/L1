"""Check battle answers on the server and record when each participant starts."""
import sqlalchemy as sa
from alembic import op

revision = "k1b20270101"
down_revision = "j2p20261229"
branch_labels = depends_on = None


def upgrade():
    op.add_column("quiz_battles", sa.Column("challenger_started_at", sa.DateTime(), nullable=True))
    op.add_column("quiz_battles", sa.Column("opponent_started_at", sa.DateTime(), nullable=True))
    # battle_answers was unused before this revision. Remove any duplicates so the index can be built.
    op.execute(
        "DELETE FROM battle_answers WHERE id NOT IN ("
        "SELECT keep_id FROM (SELECT MIN(id) AS keep_id FROM battle_answers "
        "GROUP BY battle_id, user_id, question_id) AS kept)"
    )
    op.create_index(
        "uq_battle_answers_participant_question",
        "battle_answers",
        ["battle_id", "user_id", "question_id"],
        unique=True,
    )


def downgrade():
    op.drop_index("uq_battle_answers_participant_question", table_name="battle_answers")
    with op.batch_alter_table("quiz_battles") as batch:
        batch.drop_column("opponent_started_at")
        batch.drop_column("challenger_started_at")
