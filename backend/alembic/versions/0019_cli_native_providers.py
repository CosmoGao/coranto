"""原生 CLI 服务与独立向量绑定。"""

from alembic import op

revision = "0019_cli_native_providers"
down_revision = "0018_ai_enrichment_controls"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE llm_providers
        DROP CONSTRAINT llm_providers_provider_type_check,
        ALTER COLUMN base_url SET DEFAULT '',
        ADD COLUMN cli_engine varchar(32)
            CHECK (cli_engine IN ('codex','agy','codebuddy','grok_build')),
        ADD COLUMN cli_config_json jsonb NOT NULL DEFAULT '{}',
        ADD COLUMN embedding_provider_id uuid REFERENCES llm_providers(id) ON DELETE SET NULL,
        ADD CONSTRAINT llm_provider_transport CHECK (
          (provider_type='cli_native' AND cli_engine IS NOT NULL AND embedding_model IS NULL)
          OR (provider_type='openai_compatible' AND cli_engine IS NULL
              AND embedding_provider_id IS NULL)
        )
    """)

    op.execute("""
        ALTER TABLE llm_usage_logs DROP CONSTRAINT llm_usage_logs_status_check,
        ADD CONSTRAINT llm_usage_logs_status_check
            CHECK (status IN ('ok','error','quota_blocked','running'))
    """)
    op.execute("CREATE INDEX ix_cli_usage_day ON llm_usage_logs (provider_id, created_at)")
    op.execute("ALTER TABLE job_runs ADD COLUMN cli_deadline timestamptz")


def downgrade():
    op.execute("DROP INDEX ix_cli_usage_day")
    op.execute("UPDATE llm_usage_logs SET status='error' WHERE status='running'")
    op.execute("""
        ALTER TABLE llm_usage_logs DROP CONSTRAINT llm_usage_logs_status_check,
        ADD CONSTRAINT llm_usage_logs_status_check CHECK (status IN ('ok','error','quota_blocked'))
    """)
    op.execute("ALTER TABLE job_runs DROP COLUMN cli_deadline")
    # 旧模式无法表示 CLI 配置。有此类记录时事务回滚，避免静默丢失订阅配置。
    op.execute("""
        ALTER TABLE llm_providers
        ADD CONSTRAINT llm_providers_provider_type_check CHECK (provider_type='openai_compatible'),
        DROP CONSTRAINT llm_provider_transport,
        DROP COLUMN embedding_provider_id, DROP COLUMN cli_config_json, DROP COLUMN cli_engine,
        ALTER COLUMN base_url DROP DEFAULT
    """)
