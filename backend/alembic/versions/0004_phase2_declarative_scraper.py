"""Add declarative scraper studio and version metadata."""

from alembic import op

revision = "0004_phase2_declarative_scraper"
down_revision = "0003_reports"
branch_labels = None
depends_on = None

FETCH_TASKS = (
    "fetch_rss",
    "fetch_search",
    "enrich_article",
    "translate_article",
    "generate_report",
)
LLM_TASKS = (
    "enrich",
    "translate_full",
    "report_direct",
    "report_map",
    "report_reduce",
    "health_check",
)


def _replace_check(table: str, column: str, values: tuple[str, ...]) -> None:
    # 旧版为内联 CHECK。按列识别约束，并由 PostgreSQL 引用实际标识符。
    op.execute(f"""
        DO $$
        DECLARE constraint_name text;
        BEGIN
            FOR constraint_name IN
                SELECT c.conname FROM pg_constraint c
                JOIN pg_attribute a ON a.attrelid = c.conrelid
                WHERE c.conrelid = '{table}'::regclass AND c.contype = 'c'
                  AND a.attname = '{column}' AND c.conkey = ARRAY[a.attnum]
            LOOP
                EXECUTE format('ALTER TABLE {table} DROP CONSTRAINT %I', constraint_name);
            END LOOP;
        END $$;
    """)
    op.execute(f"""
        ALTER TABLE {table}
            ADD CONSTRAINT ck_{table}_{column} CHECK ({column} IN {values});
    """)


def upgrade() -> None:
    op.execute("""
        ALTER TABLE extractor_specs
            ADD COLUMN origin VARCHAR(24) NOT NULL DEFAULT 'ai_generated'
                CHECK (origin IN ('ai_generated', 'ai_repaired', 'manual_edited', 'rollback')),
            ADD COLUMN parent_version INT,
            ADD COLUMN change_summary VARCHAR(512),
            ADD COLUMN sample_preview_json JSONB NOT NULL DEFAULT '[]',
            ADD COLUMN diagnostics_json JSONB NOT NULL DEFAULT '{}';
    """)
    op.execute("""
        WITH active AS (
            SELECT id, row_number() OVER (PARTITION BY source_id ORDER BY version DESC) AS rank
            FROM extractor_specs WHERE is_active
        )
        UPDATE extractor_specs SET is_active = false FROM active
        WHERE extractor_specs.id = active.id AND active.rank > 1;
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_extractor_specs_active ON extractor_specs (source_id)
            WHERE is_active;
    """)
    op.execute(
        "CREATE INDEX idx_extractor_specs_source_ver ON extractor_specs (source_id, version DESC)"
    )
    op.execute("""
        CREATE TABLE scraper_studio_sessions (
            id UUID PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            target_url VARCHAR(2048),
            requirement TEXT NOT NULL DEFAULT '',
            visibility VARCHAR(16) NOT NULL DEFAULT 'shared'
                CHECK (visibility IN ('shared', 'private')),
            forced_private BOOLEAN NOT NULL DEFAULT false,
            encrypted_credentials TEXT,
            status VARCHAR(16) NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft', 'saved', 'expired')),
            probe_result_json JSONB NOT NULL DEFAULT '{}',
            current_spec_json JSONB,
            messages_json JSONB NOT NULL DEFAULT '[]',
            last_preview_json JSONB,
            saved_source_id UUID REFERENCES sources(id) ON DELETE SET NULL,
            expires_at TIMESTAMPTZ NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
    """)
    op.execute("""
        CREATE INDEX idx_studio_sessions_user_updated
            ON scraper_studio_sessions (user_id, updated_at DESC);
    """)
    op.execute("""
        CREATE INDEX idx_studio_sessions_expires ON scraper_studio_sessions (expires_at)
            WHERE status = 'draft';
    """)
    _replace_check("job_runs", "job_type", (*FETCH_TASKS, "fetch_ai_declarative"))
    _replace_check(
        "llm_usage_logs", "task_type", (*LLM_TASKS, "scraper_generate", "scraper_refine")
    )
    op.execute("ALTER TABLE llm_usage_logs ADD COLUMN source_id UUID")
    op.execute("""
        CREATE INDEX idx_llm_usage_source ON llm_usage_logs (source_id)
            WHERE source_id IS NOT NULL;
    """)


def downgrade() -> None:
    _replace_check("job_runs", "job_type", FETCH_TASKS)
    _replace_check("llm_usage_logs", "task_type", LLM_TASKS)
    op.execute("ALTER TABLE llm_usage_logs DROP COLUMN source_id")
    op.execute("DROP TABLE scraper_studio_sessions")
    op.execute("DROP INDEX uq_extractor_specs_active, idx_extractor_specs_source_ver")
    op.execute("""
        ALTER TABLE extractor_specs
            DROP COLUMN origin, DROP COLUMN parent_version, DROP COLUMN change_summary,
            DROP COLUMN sample_preview_json, DROP COLUMN diagnostics_json;
    """)
