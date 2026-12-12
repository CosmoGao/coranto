import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

TABLES = {
    "users",
    "system_settings",
    "user_sessions",
    "user_api_keys",
    "oauth_providers",
    "user_external_identities",
    "llm_providers",
    "embedding_providers",
    "search_providers",
    "wechat_bridge_providers",
    "sources",
    "source_packs",
    "source_pack_items",
    "source_drift_alerts",
    "extractor_specs",
    "scraper_studio_sessions",
    "subscription_groups",
    "subscriptions",
    "articles",
    "event_clusters",
    "event_cluster_articles",
    "article_enrichments",
    "enrichment_retry_batches",
    "enrichment_retry_batch_items",
    "article_translations",
    "tags",
    "article_tags",
    "user_article_states",
    "user_wall_layouts",
    "basket_items",
    "report_templates",
    "reports",
    "report_articles",
    "notification_channels",
    "report_schedules",
    "report_schedule_channels",
    "report_schedule_runs",
    "report_deliveries",
    "job_runs",
    "llm_usage_logs",
    "llm_quota_reservations",
}


async def test_clean_schema_seed_and_scope_constraints(app):
    async with app.state.engine.connect() as connection:
        rows = await connection.scalars(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        )
        assert set(rows) - {"alembic_version"} == TABLES
        extensions = await connection.scalars(text("SELECT extname FROM pg_extension"))
        assert {"vector", "pg_trgm"} <= set(extensions)
        templates = await connection.scalars(
            text("""
                SELECT slug FROM report_templates
                WHERE is_system AND user_id IS NULL AND visibility = 'system'
            """)
        )
        assert set(templates) == {
            "daily-brief",
            "weekly-digest",
            "deep-synthesis",
            "viewpoint-matrix",
        }

    async with app.state.engine.begin() as connection:
        insert_source = text("""
            INSERT INTO sources
                (id, source_type, visibility, title, canonical_locator, encrypted_credentials)
            VALUES (gen_random_uuid(), 'rss', :visibility, '证据样本',
                    'https://fixture.example', :credential)
            RETURNING id
        """)
        with pytest.raises(IntegrityError):
            async with connection.begin_nested():
                await connection.execute(
                    insert_source, {"visibility": "private", "credential": None}
                )
        with pytest.raises(IntegrityError):
            async with connection.begin_nested():
                await connection.execute(
                    insert_source, {"visibility": "shared", "credential": "fixture"}
                )
        source_id = await connection.scalar(
            insert_source, {"visibility": "shared", "credential": None}
        )
        with pytest.raises(IntegrityError):
            async with connection.begin_nested():
                await connection.execute(
                    insert_source, {"visibility": "shared", "credential": None}
                )
        with pytest.raises(IntegrityError):
            async with connection.begin_nested():
                await connection.execute(
                    text("""
                    INSERT INTO articles (id, source_id, visibility, original_url, canonical_url,
                                          canonical_url_hash, content_hash, title)
                    VALUES (gen_random_uuid(), :source, 'private', 'https://fixture.example',
                            'https://fixture.example', repeat('a', 64), repeat('b', 64), '样本')
                """),
                    {"source": source_id},
                )
