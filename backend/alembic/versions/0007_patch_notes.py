"""Official patch notes and the embeddings of their changes."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0007_patch_notes"
down_revision = "0006_preference_version"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "patch_posts",
        sa.Column("gid", sa.String(40), primary_key=True),
        sa.Column("app_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("title_zh", sa.String(300), nullable=True),
        sa.Column("url", sa.String(500), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_zh", sa.Text(), nullable=False, server_default=""),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revisions", postgresql.JSONB(), nullable=False, server_default="[]"),
    )
    op.create_index("ix_patch_posts_app_id", "patch_posts", ["app_id"])
    op.create_table(
        "patch_vectors",
        sa.Column("text_hash", sa.String(64), primary_key=True),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("vector", sa.LargeBinary(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("patch_vectors")
    op.drop_index("ix_patch_posts_app_id", table_name="patch_posts")
    op.drop_table("patch_posts")
