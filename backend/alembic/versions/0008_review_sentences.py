"""Review sentences with their embeddings, searched with pgvector."""
from alembic import op
from pgvector.sqlalchemy import HALFVEC
import sqlalchemy as sa

revision = "0008_review_sentences"
down_revision = "0007_patch_notes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # In public, so that a test can use its own schema and drop it without dropping the extension.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
    op.create_table(
        "review_imports",
        sa.Column("app_id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("reviews", sa.Integer(), nullable=False),
        sa.Column("sentences", sa.Integer(), nullable=False),
        sa.Column("fetched_on", sa.Date(), nullable=False),
    )
    op.create_table(
        "review_sentences",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("review_id", sa.BigInteger(), nullable=False),
        sa.Column("app_id", sa.Integer(), sa.ForeignKey("review_imports.app_id", ondelete="CASCADE"), nullable=False),
        sa.Column("positive", sa.Boolean(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("embedding", HALFVEC(384), nullable=False),
    )
    op.create_index("ix_review_sentences_app_id", "review_sentences", ["app_id"])


def downgrade() -> None:
    # The extension stays: other tables or databases users may rely on it.
    op.drop_table("review_sentences")
    op.drop_table("review_imports")
