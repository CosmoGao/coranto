"""记录用户发起的摘要重试。"""

import sqlalchemy as sa

from alembic import op

revision = "0016_article_enrichment_retry"
down_revision = "0015_report_generation_attempt"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("article_enrichments", sa.Column("retry_id", sa.Uuid()))


def downgrade() -> None:
    op.drop_column("article_enrichments", "retry_id")
