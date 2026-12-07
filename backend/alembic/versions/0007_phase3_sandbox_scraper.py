"""保存工作室抓取级别并允许定时沙箱采集任务。"""

from alembic import op

revision = "0007_phase3_sandbox_scraper"
down_revision = "0006_phase2_wechat_adapter"
branch_labels = None
depends_on = None

PREVIOUS_JOBS = (
    "fetch_rss",
    "fetch_search",
    "enrich_article",
    "translate_article",
    "generate_report",
    "fetch_ai_declarative",
    "fetch_wechat_bridge",
    "import_wechat_article",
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
        ALTER TABLE scraper_studio_sessions ADD COLUMN scraper_tier VARCHAR(24) NOT NULL
            DEFAULT 'declarative_t1' CONSTRAINT ck_scraper_studio_sessions_tier
            CHECK (scraper_tier IN ('declarative_t1', 'sandbox_t2'));
    """)
    _replace_job_type_check((*PREVIOUS_JOBS, "fetch_ai_sandbox"))


def downgrade() -> None:
    op.execute("ALTER TABLE scraper_studio_sessions DROP COLUMN scraper_tier")
    _replace_job_type_check(PREVIOUS_JOBS)
