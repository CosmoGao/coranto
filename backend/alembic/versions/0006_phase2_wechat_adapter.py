"""Add managed WeChat bridges and individual article imports."""

from alembic import op

revision = "0006_phase2_wechat_adapter"
down_revision = "0005_phase2_drift_healing"
branch_labels = None
depends_on = None

PREVIOUS_JOBS = (
    "fetch_rss",
    "fetch_search",
    "enrich_article",
    "translate_article",
    "generate_report",
    "fetch_ai_declarative",
)


def _replace_job_type_check(values: tuple[str, ...]) -> None:
    op.execute("""
        DO $$
        DECLARE constraint_name text;
        BEGIN
            FOR constraint_name IN
                SELECT c.conname FROM pg_constraint c
                JOIN pg_attribute a ON a.attrelid = c.conrelid
                WHERE c.conrelid = 'job_runs'::regclass AND c.contype = 'c'
                  AND a.attname = 'job_type' AND c.conkey = ARRAY[a.attnum]
            LOOP
                EXECUTE format('ALTER TABLE job_runs DROP CONSTRAINT %I', constraint_name);
            END LOOP;
        END $$;
    """)
    op.execute(f"""
        ALTER TABLE job_runs
            ADD CONSTRAINT ck_job_runs_job_type CHECK (job_type IN {values});
    """)


def upgrade() -> None:
    op.execute("""
        CREATE TABLE wechat_bridge_providers (
            id UUID PRIMARY KEY,
            name VARCHAR(128) NOT NULL UNIQUE,
            provider_type VARCHAR(32) NOT NULL
                CHECK (provider_type IN ('wewe_rss','rsshub','mock')),
            base_url VARCHAR(512) NOT NULL,
            auth_mode VARCHAR(24) NOT NULL DEFAULT 'none'
                CHECK (auth_mode IN ('none','bearer','header_key','query_key')),
            auth_header_name VARCHAR(128),
            encrypted_auth_token TEXT,
            credential_updated_at TIMESTAMPTZ,
            config_json JSONB NOT NULL DEFAULT '{}',
            is_default BOOLEAN NOT NULL DEFAULT false,
            is_enabled BOOLEAN NOT NULL DEFAULT true,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_wechat_bridge_providers_default
            ON wechat_bridge_providers (is_default) WHERE is_default;
    """)
    _replace_job_type_check((*PREVIOUS_JOBS, "fetch_wechat_bridge", "import_wechat_article"))


def downgrade() -> None:
    _replace_job_type_check(PREVIOUS_JOBS)
    op.execute("DROP TABLE wechat_bridge_providers")
