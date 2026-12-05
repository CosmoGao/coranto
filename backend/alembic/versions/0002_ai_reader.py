"""记录自动标签来源、翻译队列进度和并行模型调用的临时配额占用。"""

import sqlalchemy as sa

from alembic import op

revision = "0002_ai_reader"
down_revision = "0001_phase1_core_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tags", sa.Column("auto_created", sa.Boolean, nullable=False, server_default=sa.false())
    )
    op.add_column(
        "article_translations",
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.add_column("user_article_states", sa.Column("tags_edited_at", sa.DateTime(timezone=True)))
    for table in ("article_enrichments", "article_translations"):
        op.create_index(
            f"idx_{table}_queue",
            table,
            ["updated_at", "id"],
            postgresql_where=sa.text("status IN ('pending', 'processing')"),
        )
    op.create_table(
        "llm_quota_reservations",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("budget_key", sa.String(48), nullable=False),
        sa.Column("tokens", sa.Integer, nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "idx_llm_reservations_budget", "llm_quota_reservations", ["budget_key", "expires_at"]
    )
    op.create_index("idx_llm_reservations_expiry", "llm_quota_reservations", ["expires_at"])


def downgrade() -> None:
    op.drop_table("llm_quota_reservations")
    for table in ("article_enrichments", "article_translations"):
        op.drop_index(f"idx_{table}_queue", table_name=table)
    op.drop_column("article_translations", "updated_at")
    op.drop_column("tags", "auto_created")
    op.drop_column("user_article_states", "tags_edited_at")
