"""增加用户级 API Key 与外部报告触发方式。"""

from alembic import op

revision = "0011_phase4_api_keys"
down_revision = "0010_phase3_scheduled_reports"
branch_labels = None
depends_on = None

REPORT_TRIGGERS = ("manual", "scheduled", "schedule_manual")


def _report_triggers(values: tuple[str, ...]) -> None:
    op.execute("""
        DO $$
        DECLARE constraint_name text;
        BEGIN
            FOR constraint_name IN
                SELECT c.conname FROM pg_constraint c
                JOIN pg_attribute a ON a.attrelid = c.conrelid
                WHERE c.conrelid = 'reports'::regclass AND c.contype = 'c'
                  AND a.attname = 'trigger_mode' AND c.conkey = ARRAY[a.attnum]
            LOOP
                EXECUTE format('ALTER TABLE reports DROP CONSTRAINT %I', constraint_name);
            END LOOP;
        END $$;
    """)
    op.execute(
        f"ALTER TABLE reports ADD CONSTRAINT ck_reports_trigger_mode "
        f"CHECK (trigger_mode IN {values})"
    )


def upgrade() -> None:
    op.execute("""
        CREATE TABLE user_api_keys (
            id UUID PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name VARCHAR(128) NOT NULL,
            key_prefix VARCHAR(24) NOT NULL,
            key_hash CHAR(64) NOT NULL UNIQUE,
            scopes JSONB NOT NULL DEFAULT '[]'::jsonb
                CONSTRAINT ck_user_api_keys_scopes CHECK (jsonb_typeof(scopes) = 'array'),
            expires_at TIMESTAMPTZ,
            last_used_at TIMESTAMPTZ,
            last_used_ip VARCHAR(64),
            revoked_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX idx_user_api_keys_user ON user_api_keys (user_id, created_at DESC)")
    op.execute(
        "CREATE INDEX idx_user_api_keys_active ON user_api_keys (user_id) WHERE revoked_at IS NULL"
    )
    _report_triggers((*REPORT_TRIGGERS, "api", "mcp"))


def downgrade() -> None:
    # 保留已生成报告、原文引用和未完成的选材，旧版可继续读取。
    op.execute("UPDATE reports SET trigger_mode = 'manual' WHERE trigger_mode IN ('api', 'mcp')")
    _report_triggers(REPORT_TRIGGERS)
    op.drop_table("user_api_keys")
