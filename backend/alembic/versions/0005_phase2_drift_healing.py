"""新增采集遥测、漂移告警与修复用量审计。"""

from alembic import op

revision = "0005_phase2_drift_healing"
down_revision = "0004_phase2_declarative_scraper"
branch_labels = None
depends_on = None

PREVIOUS_TASKS = (
    "enrich",
    "translate_full",
    "report_direct",
    "report_map",
    "report_reduce",
    "health_check",
    "scraper_generate",
    "scraper_refine",
)


def _replace_task_check(tasks: tuple[str, ...]) -> None:
    # 按列定位历史 CHECK，并交由 PostgreSQL 引用实际约束名。
    op.execute("""
        DO $$
        DECLARE constraint_name text;
        BEGIN
            FOR constraint_name IN
                SELECT c.conname FROM pg_constraint c
                JOIN pg_attribute a ON a.attrelid = c.conrelid
                WHERE c.conrelid = 'llm_usage_logs'::regclass AND c.contype = 'c'
                  AND a.attname = 'task_type' AND c.conkey = ARRAY[a.attnum]
            LOOP
                EXECUTE format('ALTER TABLE llm_usage_logs DROP CONSTRAINT %I', constraint_name);
            END LOOP;
        END $$;
    """)
    op.execute(f"""
        ALTER TABLE llm_usage_logs ADD CONSTRAINT ck_llm_usage_logs_task_type
            CHECK (task_type IN {tasks});
    """)


def upgrade() -> None:
    op.execute("""
        ALTER TABLE job_runs
            ADD COLUMN items_matched INT NOT NULL DEFAULT 0,
            ADD COLUMN items_parsed INT NOT NULL DEFAULT 0,
            ADD COLUMN parse_rate REAL CHECK (parse_rate BETWEEN 0.0 AND 1.0);
    """)
    op.execute("""
        ALTER TABLE sources
            ADD COLUMN consecutive_empty_runs INT NOT NULL DEFAULT 0
                CHECK (consecutive_empty_runs >= 0),
            ADD COLUMN baseline_parse_rate REAL CHECK (baseline_parse_rate BETWEEN 0.0 AND 1.0),
            ADD COLUMN last_parse_rate REAL CHECK (last_parse_rate BETWEEN 0.0 AND 1.0),
            ADD COLUMN drift_state VARCHAR(24) NOT NULL DEFAULT 'none'
                CHECK (drift_state IN ('none', 'alerting', 'repair_proposed'));
    """)
    op.execute("""
        CREATE TABLE source_drift_alerts (
            id UUID PRIMARY KEY,
            source_id UUID NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
            status VARCHAR(24) NOT NULL DEFAULT 'open'
                CHECK (status IN ('open', 'proposal_ready', 'resolved', 'dismissed')),
            signal_type VARCHAR(32) NOT NULL
                CHECK (signal_type IN (
                    'consecutive_failures', 'parse_rate_drop', 'consecutive_empty'
                )),
            severity VARCHAR(16) NOT NULL CHECK (severity IN ('warning', 'critical')),
            metrics_json JSONB NOT NULL DEFAULT '{}',
            diagnosis_summary TEXT,
            change_summary VARCHAR(512),
            warnings_json JSONB NOT NULL DEFAULT '[]',
            studio_url VARCHAR(2048),
            proposed_spec_json JSONB,
            spec_diff_json JSONB,
            preview_samples_json JSONB,
            proposed_from_version INT,
            applied_spec_version INT,
            triggered_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            resolved_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            diagnosed_at TIMESTAMPTZ,
            resolved_at TIMESTAMPTZ
        );
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_source_drift_alerts_active ON source_drift_alerts (source_id)
            WHERE status IN ('open', 'proposal_ready');
    """)
    op.execute("""
        CREATE INDEX idx_source_drift_alerts_source_created
            ON source_drift_alerts (source_id, created_at DESC);
    """)
    _replace_task_check((*PREVIOUS_TASKS, "scraper_repair"))


def downgrade() -> None:
    # 仍有修复用量审计记录时让旧约束拒绝降级，避免删除计费历史。
    _replace_task_check(PREVIOUS_TASKS)
    op.execute("DROP TABLE source_drift_alerts")
    op.execute("""
        ALTER TABLE sources
            DROP COLUMN consecutive_empty_runs, DROP COLUMN baseline_parse_rate,
            DROP COLUMN last_parse_rate, DROP COLUMN drift_state;
    """)
    op.execute("""
        ALTER TABLE job_runs
            DROP COLUMN items_matched, DROP COLUMN items_parsed, DROP COLUMN parse_rate;
    """)
