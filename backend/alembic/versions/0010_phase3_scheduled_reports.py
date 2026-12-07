"""增加定时简报、加密推送通道和推送记录。"""

from alembic import op

revision = "0010_phase3_scheduled_reports"
down_revision = "0009_phase3_wall_layouts"
branch_labels = None
depends_on = None

JOBS = (
    "fetch_rss",
    "fetch_search",
    "enrich_article",
    "translate_article",
    "generate_report",
    "fetch_ai_declarative",
    "fetch_wechat_bridge",
    "import_wechat_article",
    "fetch_ai_sandbox",
    "embed_article",
)
CHANNEL_TYPES = "('feishu_webhook', 'email_smtp', 'generic_webhook')"


def _job_types(values: tuple[str, ...]) -> None:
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
    op.execute(
        f"ALTER TABLE job_runs ADD CONSTRAINT ck_job_runs_job_type CHECK (job_type IN {values})"
    )


def upgrade() -> None:
    _job_types((*JOBS, "run_scheduled_report", "deliver_report"))
    op.execute(f"""
        CREATE TABLE notification_channels (
            id UUID PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name VARCHAR(128) NOT NULL,
            channel_type VARCHAR(24) NOT NULL CHECK (channel_type IN {CHANNEL_TYPES}),
            target_hint VARCHAR(255) NOT NULL DEFAULT '',
            config_json JSONB NOT NULL DEFAULT '{{}}',
            encrypted_credentials TEXT,
            credential_updated_at TIMESTAMPTZ,
            is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_notification_channels_user_name UNIQUE (user_id, name)
        )
    """)
    op.execute("""
        CREATE TABLE report_schedules (
            id UUID PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name VARCHAR(128) NOT NULL,
            is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
            schedule_type VARCHAR(16) NOT NULL CHECK (schedule_type IN ('daily','weekly','cron')),
            schedule_config_json JSONB NOT NULL,
            timezone VARCHAR(64) NOT NULL DEFAULT 'Asia/Shanghai',
            lookback_hours INT NOT NULL DEFAULT 24 CHECK (lookback_hours BETWEEN 1 AND 720),
            filter_config_json JSONB NOT NULL DEFAULT '{}',
            max_articles INT NOT NULL DEFAULT 30 CHECK (max_articles BETWEEN 1 AND 200),
            skip_if_empty BOOLEAN NOT NULL DEFAULT TRUE,
            template_id UUID REFERENCES report_templates(id) ON DELETE SET NULL,
            extra_instructions TEXT,
            last_run_at TIMESTAMPTZ,
            next_run_at TIMESTAMPTZ,
            last_run_status VARCHAR(24),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE TABLE report_schedule_channels (
            schedule_id UUID NOT NULL REFERENCES report_schedules(id) ON DELETE CASCADE,
            channel_id UUID NOT NULL REFERENCES notification_channels(id) ON DELETE CASCADE,
            PRIMARY KEY (schedule_id, channel_id)
        )
    """)
    op.execute("""
        ALTER TABLE reports
            ADD COLUMN schedule_id UUID REFERENCES report_schedules(id) ON DELETE SET NULL,
            ADD COLUMN trigger_mode VARCHAR(16) NOT NULL DEFAULT 'manual'
                CHECK (trigger_mode IN ('manual','scheduled','schedule_manual'))
    """)
    op.execute("""
        CREATE TABLE report_schedule_runs (
            id UUID PRIMARY KEY,
            schedule_id UUID NOT NULL REFERENCES report_schedules(id) ON DELETE CASCADE,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            trigger_mode VARCHAR(16) NOT NULL CHECK (trigger_mode IN ('scheduled','manual')),
            scheduled_for TIMESTAMPTZ NOT NULL,
            status VARCHAR(24) NOT NULL
                CHECK (status IN ('queued','running','succeeded','skipped_empty','failed')),
            report_id UUID REFERENCES reports(id) ON DELETE SET NULL,
            matched_articles INT NOT NULL DEFAULT 0,
            error_code VARCHAR(64),
            error_summary VARCHAR(512),
            started_at TIMESTAMPTZ,
            finished_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute(f"""
        CREATE TABLE report_deliveries (
            id UUID PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            schedule_run_id UUID REFERENCES report_schedule_runs(id) ON DELETE SET NULL,
            report_id UUID NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
            channel_id UUID REFERENCES notification_channels(id) ON DELETE SET NULL,
            channel_name_snapshot VARCHAR(128) NOT NULL,
            channel_type VARCHAR(24) NOT NULL CHECK (channel_type IN {CHANNEL_TYPES}),
            status VARCHAR(16) NOT NULL
                CHECK (status IN ('pending','sending','succeeded','failed')),
            attempt INT NOT NULL DEFAULT 0 CHECK (attempt >= 0),
            max_attempts INT NOT NULL DEFAULT 4 CHECK (max_attempts > 0),
            next_retry_at TIMESTAMPTZ,
            http_status INT,
            error_code VARCHAR(64),
            error_summary VARCHAR(512),
            sent_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE INDEX idx_report_schedules_due ON report_schedules (next_run_at)
            WHERE is_enabled AND next_run_at IS NOT NULL
    """)
    op.execute(
        "CREATE INDEX idx_report_schedules_user ON report_schedules (user_id, created_at DESC)"
    )
    op.execute("""
        CREATE UNIQUE INDEX uq_report_schedule_runs_slot
            ON report_schedule_runs (schedule_id, scheduled_for) WHERE trigger_mode = 'scheduled'
    """)
    op.execute("""
        CREATE INDEX idx_report_schedule_runs_recent
            ON report_schedule_runs (schedule_id, scheduled_for DESC)
    """)
    op.execute("""
        CREATE INDEX idx_report_schedule_runs_unfinished
            ON report_schedule_runs (created_at) WHERE status IN ('queued','running')
    """)
    op.execute("""
        CREATE INDEX idx_report_deliveries_report ON report_deliveries (report_id, created_at DESC)
    """)
    op.execute("""
        CREATE INDEX idx_report_deliveries_user ON report_deliveries (user_id, created_at DESC)
    """)
    op.execute("CREATE INDEX idx_report_deliveries_run ON report_deliveries (schedule_run_id)")
    op.execute("""
        CREATE INDEX idx_report_deliveries_retry ON report_deliveries (next_retry_at)
            WHERE status = 'pending'
    """)


def downgrade() -> None:
    op.execute("DELETE FROM job_runs WHERE job_type IN ('run_scheduled_report', 'deliver_report')")
    _job_types(JOBS)
    op.drop_table("report_deliveries")
    op.drop_table("report_schedule_runs")
    op.drop_column("reports", "schedule_id")
    op.drop_column("reports", "trigger_mode")
    op.drop_table("report_schedule_channels")
    op.drop_table("report_schedules")
    op.drop_table("notification_channels")
