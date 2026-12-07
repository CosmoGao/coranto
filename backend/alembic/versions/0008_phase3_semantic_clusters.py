"""引入文章向量索引、用户事件簇及向量用量审计。"""

from alembic import op

revision = "0008_phase3_semantic_clusters"
down_revision = "0007_phase3_sandbox_scraper"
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
)
TASKS = (
    "enrich",
    "translate_full",
    "report_direct",
    "report_map",
    "report_reduce",
    "health_check",
    "scraper_generate",
    "scraper_refine",
    "scraper_repair",
)
TIERS = ("light", "reasoning")


def _replace_check(table: str, column: str, values: tuple[str, ...]) -> None:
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
    _replace_check("job_runs", "job_type", (*JOBS, "embed_article"))
    _replace_check("llm_usage_logs", "task_type", (*TASKS, "embed"))
    _replace_check("llm_usage_logs", "model_tier", (*TIERS, "embedding"))
    op.execute("""
        ALTER TABLE articles
            ADD COLUMN embedding_status VARCHAR(16) NOT NULL DEFAULT 'pending'
                CONSTRAINT ck_articles_embedding_status
                CHECK (embedding_status IN ('pending', 'processing', 'completed',
                                            'skipped', 'failed')),
            ADD COLUMN embedding_model VARCHAR(128),
            ADD COLUMN embedded_at TIMESTAMPTZ
    """)
    op.execute("""
        CREATE INDEX idx_articles_embedding_hnsw ON articles USING hnsw
            (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)
            WHERE embedding IS NOT NULL
    """)
    op.execute("""
        CREATE INDEX idx_articles_embed_window
            ON articles (visibility, owner_user_id, fetched_at DESC)
            WHERE embedding IS NOT NULL
    """)
    op.execute("""
        CREATE INDEX idx_articles_embed_pending ON articles (embedding_status, fetched_at)
            WHERE embedding_status IN ('pending', 'processing')
    """)
    op.execute("""
        CREATE INDEX idx_job_runs_embed_running ON job_runs (article_id, started_at)
            WHERE job_type = 'embed_article' AND status = 'running'
    """)
    op.execute("""
        CREATE TABLE event_clusters (
            id UUID PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            centroid VECTOR(1536) NOT NULL,
            title VARCHAR(1024) NOT NULL,
            summary TEXT,
            lead_article_id UUID REFERENCES articles(id) ON DELETE SET NULL,
            article_count INT NOT NULL DEFAULT 1 CHECK (article_count >= 1),
            source_count INT NOT NULL DEFAULT 1 CHECK (source_count >= 1),
            max_importance SMALLINT CHECK (max_importance BETWEEN 1 AND 5),
            first_seen_at TIMESTAMPTZ NOT NULL,
            last_seen_at TIMESTAMPTZ NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_event_clusters_owner UNIQUE (id, user_id)
        )
    """)
    op.execute("""
        CREATE INDEX idx_event_clusters_user_recent
            ON event_clusters (user_id, last_seen_at DESC, id DESC)
    """)
    op.execute("""
        CREATE INDEX idx_event_clusters_user_multi
            ON event_clusters (user_id, source_count DESC, last_seen_at DESC)
            WHERE article_count >= 2
    """)
    op.execute("""
        CREATE TABLE event_cluster_articles (
            cluster_id UUID NOT NULL,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            article_id UUID NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
            similarity REAL NOT NULL CHECK (similarity >= 0.0 AND similarity <= 1.0),
            is_near_duplicate BOOLEAN NOT NULL DEFAULT FALSE,
            is_primary BOOLEAN NOT NULL DEFAULT FALSE,
            added_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (cluster_id, article_id),
            CONSTRAINT fk_event_cluster_articles_owner FOREIGN KEY (cluster_id, user_id)
                REFERENCES event_clusters(id, user_id) ON DELETE CASCADE,
            CONSTRAINT uq_event_cluster_articles_user_article UNIQUE (user_id, article_id)
        )
    """)
    op.execute("""
        CREATE INDEX idx_event_cluster_articles_dedupe
            ON event_cluster_articles (user_id, article_id)
            WHERE is_near_duplicate AND NOT is_primary
    """)
    op.execute(
        "CREATE INDEX idx_event_cluster_articles_article ON event_cluster_articles (article_id)"
    )


def downgrade() -> None:
    # 旧版无法解读向量审计。约束收窄时保留审计记录，由 PostgreSQL 拒绝有数据的回退。
    _replace_check("llm_usage_logs", "model_tier", TIERS)
    _replace_check("llm_usage_logs", "task_type", TASKS)
    _replace_check("job_runs", "job_type", JOBS)
    op.drop_table("event_cluster_articles")
    op.drop_table("event_clusters")
    op.drop_index("idx_job_runs_embed_running", table_name="job_runs")
    op.drop_index("idx_articles_embed_pending", table_name="articles")
    op.drop_index("idx_articles_embed_window", table_name="articles")
    op.drop_index("idx_articles_embedding_hnsw", table_name="articles")
    op.drop_column("articles", "embedded_at")
    op.drop_column("articles", "embedding_model")
    op.drop_column("articles", "embedding_status")
