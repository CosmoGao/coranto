"""保存报告生成期限、结算状态及待清空的选材条目。"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY

from alembic import op

revision = "0003_reports"
down_revision = "0002_ai_reader"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("reports", sa.Column("error_code", sa.String(64)))
    op.add_column(
        "reports",
        sa.Column("invalid_citations_stripped", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "reports",
        sa.Column("clear_basket_item_ids", ARRAY(sa.Uuid()), server_default="{}", nullable=False),
    )
    op.add_column("reports", sa.Column("generation_deadline", sa.DateTime(timezone=True)))
    op.execute(
        "CREATE INDEX idx_llm_usage_report ON llm_usage_logs (report_id) "
        "WHERE report_id IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_index("idx_llm_usage_report", table_name="llm_usage_logs")
    for name in (
        "generation_deadline",
        "clear_basket_item_ids",
        "invalid_citations_stripped",
        "error_code",
    ):
        op.drop_column("reports", name)
