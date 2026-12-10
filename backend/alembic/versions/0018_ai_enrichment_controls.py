"""入库摘要策略和按需生成的计费归属。"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0018_ai_enrichment_controls"
down_revision = "0017_enrichment_retry_batches"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "system_settings",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value_json", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("updated_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.add_column(
        "sources",
        sa.Column("auto_enrich_mode", sa.String(16), nullable=False, server_default="inherit"),
    )
    op.create_check_constraint(
        "ck_sources_auto_enrich_mode",
        "sources",
        "auto_enrich_mode IN ('inherit','enabled','disabled')",
    )
    op.add_column(
        "article_enrichments",
        sa.Column("trigger_mode", sa.String(24), nullable=False, server_default="auto"),
    )
    op.create_check_constraint(
        "ck_enrichment_trigger_mode", "article_enrichments", "trigger_mode IN ('auto','manual')"
    )
    op.add_column(
        "article_enrichments",
        sa.Column(
            "requested_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
    )


def downgrade():
    op.drop_column("article_enrichments", "requested_by_user_id")
    op.drop_constraint("ck_enrichment_trigger_mode", "article_enrichments", type_="check")
    op.drop_column("article_enrichments", "trigger_mode")
    op.drop_constraint("ck_sources_auto_enrich_mode", "sources", type_="check")
    op.drop_column("sources", "auto_enrich_mode")
    op.drop_table("system_settings")
