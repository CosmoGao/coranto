"""分别保存轻量模型和推理模型的思考配置。"""

import sqlalchemy as sa

from alembic import op

revision = "0014_llm_provider_thinking_config"
down_revision = "0013_phase4_team_sharing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 本修订号有 33 个字符，先扩展 Alembic 的默认 32 字符版本列。
    op.alter_column("alembic_version", "version_num", type_=sa.String(64))
    for tier in ("light", "reasoning"):
        op.add_column(
            "llm_providers",
            sa.Column(
                f"{tier}_thinking_mode", sa.String(16), nullable=False, server_default="default"
            ),
        )
        op.add_column(
            "llm_providers", sa.Column(f"{tier}_reasoning_effort", sa.String(16), nullable=True)
        )


def downgrade() -> None:
    # Alembic 在 downgrade 完成后才更新版本号，所以保留扩展后的列宽。
    for tier in ("reasoning", "light"):
        op.drop_column("llm_providers", f"{tier}_reasoning_effort")
        op.drop_column("llm_providers", f"{tier}_thinking_mode")
