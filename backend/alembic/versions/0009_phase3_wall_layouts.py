"""保存用户各自的情报大屏布局和投屏偏好。"""

from alembic import op

revision = "0009_phase3_wall_layouts"
down_revision = "0008_phase3_semantic_clusters"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE user_wall_layouts (
            user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            schema_version INT NOT NULL DEFAULT 1
                CONSTRAINT ck_user_wall_layouts_schema_version CHECK (schema_version >= 1),
            config_json JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)


def downgrade() -> None:
    op.drop_table("user_wall_layouts")
