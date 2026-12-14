"""扩展向量取消状态并新增加工队列失败状态局部索引。"""

from alembic import op

revision = "0021_processing_queue_cancel_states"
down_revision = "0020_independent_embedding_providers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE articles
            DROP CONSTRAINT ck_articles_embedding_status,
            ADD CONSTRAINT ck_articles_embedding_status
                CHECK (embedding_status IN ('pending', 'processing', 'completed',
                                            'skipped', 'failed', 'cancelled'))
    """)
    op.execute("""
        CREATE INDEX idx_article_enrichments_failed
            ON article_enrichments (updated_at DESC, id DESC)
            WHERE status = 'failed'
    """)
    op.execute("""
        CREATE INDEX idx_article_translations_failed
            ON article_translations (updated_at DESC, id DESC)
            WHERE status = 'failed'
    """)
    op.execute("""
        CREATE INDEX idx_articles_embed_failed
            ON articles (fetched_at DESC, id DESC)
            WHERE embedding_status = 'failed'
    """)
    op.execute("""
        CREATE INDEX idx_job_runs_embed_failed
            ON job_runs (article_id, created_at DESC, id DESC)
            WHERE job_type = 'embed_article' AND status = 'failed'
    """)


def downgrade() -> None:
    op.execute("DROP INDEX idx_job_runs_embed_failed")
    op.execute("DROP INDEX idx_articles_embed_failed")
    op.execute("DROP INDEX idx_article_translations_failed")
    op.execute("DROP INDEX idx_article_enrichments_failed")
    op.execute("""
        UPDATE articles
           SET embedding_status = 'skipped',
               embedding_model = NULL
         WHERE embedding_status = 'cancelled'
    """)
    op.execute("""
        UPDATE enrichment_retry_batch_items
           SET outcome = 'skipped'
         WHERE outcome = 'cancelled'
    """)
    op.execute("""
        ALTER TABLE articles
            DROP CONSTRAINT ck_articles_embedding_status,
            ADD CONSTRAINT ck_articles_embedding_status
                CHECK (embedding_status IN ('pending', 'processing', 'completed',
                                            'skipped', 'failed'))
    """)
