"""持久化阅读器摘要补跑批次和逐篇结果。"""

import sqlalchemy as sa

from alembic import op

revision = "0017_enrichment_retry_batches"
down_revision = "0016_article_enrichment_retry"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "enrichment_retry_batches",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("target_lang", sa.String(16), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_enrichment_retry_batches_user_id", "enrichment_retry_batches", ["user_id"])
    op.create_table(
        "enrichment_retry_batch_items",
        sa.Column(
            "batch_id",
            sa.Uuid(),
            sa.ForeignKey("enrichment_retry_batches.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("position", sa.SmallInteger(), primary_key=True),
        sa.Column("article_id", sa.Uuid()),
        sa.Column("retry_id", sa.Uuid(), unique=True),
        sa.Column("outcome", sa.String(16)),
        sa.Column("reason_code", sa.String(64)),
        sa.Column("reason_message", sa.String(512)),
    )


def downgrade() -> None:
    op.drop_table("enrichment_retry_batch_items")
    op.drop_table("enrichment_retry_batches")
