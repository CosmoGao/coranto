"""为原报告记录成稿轮次，并关联各轮用量。"""

import sqlalchemy as sa

from alembic import op

revision = "0015_report_generation_attempt"
down_revision = "0014_llm_provider_thinking_config"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "reports", sa.Column("generation_attempt", sa.Integer(), nullable=False, server_default="1")
    )
    op.add_column("llm_usage_logs", sa.Column("report_attempt", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("llm_usage_logs", "report_attempt")
    op.drop_column("reports", "generation_attempt")
