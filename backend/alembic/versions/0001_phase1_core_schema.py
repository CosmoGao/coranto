"""建立 Phase 1 数据基线及四套预置报告模板。"""

from uuid import UUID

import sqlalchemy as sa

from alembic import op

revision = "0001_phase1_core_schema"
down_revision = None
branch_labels = None
depends_on = None

# 保留独立的初始 DDL 快照，后续 ORM 变动不会改变历史迁移。
TABLES = {
    "users": """
        id UUID PRIMARY KEY,
        email VARCHAR(255) NOT NULL UNIQUE CHECK (email = lower(email)),
        username VARCHAR(64) NOT NULL UNIQUE,
        display_name VARCHAR(128) NOT NULL,
        password_hash TEXT NOT NULL,
        role VARCHAR(16) NOT NULL CHECK (role IN ('admin', 'member')),
        is_active BOOLEAN NOT NULL DEFAULT TRUE,
        daily_token_quota BIGINT NOT NULL DEFAULT 200000 CHECK (daily_token_quota >= 0),
        preferred_lang VARCHAR(16) NOT NULL DEFAULT 'zh-CN',
        theme_preference VARCHAR(16) NOT NULL DEFAULT 'system'
            CHECK (theme_preference IN ('system', 'light', 'dark')),
        tag_auto_create_mode VARCHAR(16) NOT NULL DEFAULT 'auto_flat'
            CHECK (tag_auto_create_mode IN ('auto_flat', 'match_only')),
        external_auth_provider VARCHAR(32),
        external_auth_subject VARCHAR(255),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        last_login_at TIMESTAMPTZ
    """,
    "user_sessions": """
        id UUID PRIMARY KEY,
        user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        token_hash CHAR(64) NOT NULL UNIQUE,
        user_agent VARCHAR(512),
        ip_address VARCHAR(64),
        expires_at TIMESTAMPTZ NOT NULL,
        revoked_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    """,
    "llm_providers": """
        id UUID PRIMARY KEY,
        name VARCHAR(128) NOT NULL UNIQUE,
        provider_type VARCHAR(32) NOT NULL DEFAULT 'openai_compatible'
            CHECK (provider_type = 'openai_compatible'),
        base_url VARCHAR(512) NOT NULL,
        encrypted_api_key TEXT,
        credential_updated_at TIMESTAMPTZ,
        light_model VARCHAR(128) NOT NULL,
        reasoning_model VARCHAR(128) NOT NULL,
        embedding_model VARCHAR(128),
        max_context_tokens INT NOT NULL DEFAULT 128000 CHECK (max_context_tokens >= 4096),
        is_default BOOLEAN NOT NULL DEFAULT FALSE,
        is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    """,
    "search_providers": """
        id UUID PRIMARY KEY,
        name VARCHAR(128) NOT NULL UNIQUE,
        provider_type VARCHAR(32) NOT NULL
            CHECK (provider_type IN ('searxng', 'tavily', 'brave', 'mock')),
        base_url VARCHAR(512) NOT NULL,
        encrypted_api_key TEXT,
        credential_updated_at TIMESTAMPTZ,
        config_json JSONB NOT NULL DEFAULT '{}',
        is_default BOOLEAN NOT NULL DEFAULT FALSE,
        is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    """,
    "sources": """
        id UUID PRIMARY KEY,
        source_type VARCHAR(32) NOT NULL
            CHECK (source_type IN (
                'rss', 'search', 'wechat_bridge', 'ai_declarative', 'ai_sandbox'
            )),
        visibility VARCHAR(16) NOT NULL CHECK (visibility IN ('shared', 'private')),
        owner_user_id UUID REFERENCES users(id) ON DELETE CASCADE,
        created_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
        title VARCHAR(255) NOT NULL,
        site_url VARCHAR(2048),
        feed_url VARCHAR(2048),
        canonical_locator VARCHAR(2048) NOT NULL,
        config_json JSONB NOT NULL DEFAULT '{}',
        encrypted_credentials TEXT,
        credential_updated_at TIMESTAMPTZ,
        fetch_interval_minutes INT NOT NULL DEFAULT 30 CHECK (fetch_interval_minutes >= 10),
        etag VARCHAR(512),
        last_modified VARCHAR(512),
        last_fetched_at TIMESTAMPTZ,
        last_success_at TIMESTAMPTZ,
        next_fetch_at TIMESTAMPTZ,
        consecutive_failures INT NOT NULL DEFAULT 0,
        health_status VARCHAR(16) NOT NULL DEFAULT 'healthy'
            CHECK (health_status IN ('healthy', 'degraded', 'failing', 'paused')),
        last_error_summary VARCHAR(512),
        is_pinned_by_admin BOOLEAN NOT NULL DEFAULT FALSE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        deleted_at TIMESTAMPTZ,
        CONSTRAINT ck_sources_scope CHECK (
            (visibility = 'private' AND owner_user_id IS NOT NULL) OR
            (visibility = 'shared' AND owner_user_id IS NULL AND encrypted_credentials IS NULL)
        )
    """,
    "extractor_specs": """
        id UUID PRIMARY KEY,
        source_id UUID NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
        version INT NOT NULL DEFAULT 1,
        tier VARCHAR(32) NOT NULL
            CHECK (tier IN ('rss', 'search', 'declarative_t1', 'sandbox_t2', 'wechat_bridge')),
        spec_json JSONB NOT NULL DEFAULT '{}',
        is_active BOOLEAN NOT NULL DEFAULT TRUE,
        created_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (source_id, version)
    """,
    "subscription_groups": """
        id UUID PRIMARY KEY,
        user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name VARCHAR(128) NOT NULL,
        sort_order INT NOT NULL DEFAULT 0,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (user_id, name)
    """,
    "subscriptions": """
        id UUID PRIMARY KEY,
        user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        source_id UUID NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
        group_id UUID REFERENCES subscription_groups(id) ON DELETE SET NULL,
        custom_title VARCHAR(255),
        auto_translate_full BOOLEAN NOT NULL DEFAULT FALSE,
        is_muted BOOLEAN NOT NULL DEFAULT FALSE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        deleted_at TIMESTAMPTZ
    """,
    "articles": """
        id UUID PRIMARY KEY,
        source_id UUID NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
        visibility VARCHAR(16) NOT NULL CHECK (visibility IN ('shared', 'private')),
        owner_user_id UUID REFERENCES users(id) ON DELETE CASCADE,
        external_guid VARCHAR(1024),
        original_url VARCHAR(2048) NOT NULL,
        canonical_url VARCHAR(2048) NOT NULL,
        canonical_url_hash CHAR(64) NOT NULL,
        title VARCHAR(1024) NOT NULL,
        author VARCHAR(255),
        published_at TIMESTAMPTZ,
        fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        language VARCHAR(16),
        content_markdown TEXT NOT NULL DEFAULT '',
        content_text TEXT NOT NULL DEFAULT '',
        content_hash CHAR(64) NOT NULL,
        word_count INT NOT NULL DEFAULT 0,
        lead_image_url VARCHAR(2048),
        raw_metadata JSONB NOT NULL DEFAULT '{}',
        embedding VECTOR(1536),
        search_tsv TSVECTOR GENERATED ALWAYS AS (
            to_tsvector('simple',
                        coalesce(title, '') || ' ' || left(coalesce(content_text, ''), 32768))
        ) STORED,
        CONSTRAINT ck_articles_scope CHECK (
            (visibility = 'private' AND owner_user_id IS NOT NULL) OR
            (visibility = 'shared' AND owner_user_id IS NULL)
        ),
        UNIQUE (source_id, canonical_url_hash)
    """,
    "article_enrichments": """
        id UUID PRIMARY KEY,
        article_id UUID NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
        target_lang VARCHAR(16) NOT NULL DEFAULT 'zh-CN',
        status VARCHAR(16) NOT NULL DEFAULT 'pending'
            CHECK (status IN ('pending', 'processing', 'completed', 'failed')),
        title_translated VARCHAR(1024),
        one_liner TEXT,
        key_points JSONB NOT NULL DEFAULT '[]',
        suggested_tags JSONB NOT NULL DEFAULT '[]',
        importance_score SMALLINT CHECK (importance_score BETWEEN 1 AND 5),
        model_used VARCHAR(128),
        prompt_version VARCHAR(32) NOT NULL DEFAULT 'v1',
        error_code VARCHAR(64),
        error_message VARCHAR(512),
        enriched_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (article_id, target_lang)
    """,
    "article_translations": """
        id UUID PRIMARY KEY,
        article_id UUID NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
        target_lang VARCHAR(16) NOT NULL DEFAULT 'zh-CN',
        status VARCHAR(16) NOT NULL DEFAULT 'pending'
            CHECK (status IN ('pending', 'processing', 'completed', 'failed')),
        trigger_mode VARCHAR(24) NOT NULL CHECK (trigger_mode IN ('on_demand', 'whitelist_auto')),
        requested_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
        segments_json JSONB NOT NULL DEFAULT '[]',
        translated_markdown TEXT,
        model_used VARCHAR(128),
        error_code VARCHAR(64),
        error_message VARCHAR(512),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        completed_at TIMESTAMPTZ,
        UNIQUE (article_id, target_lang)
    """,
    "tags": """
        id UUID PRIMARY KEY,
        user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        parent_id UUID REFERENCES tags(id) ON DELETE SET NULL,
        name VARCHAR(64) NOT NULL,
        slug VARCHAR(96) NOT NULL,
        color_token VARCHAR(16)
            CHECK (color_token IN (
                'chart-1', 'chart-2', 'chart-3', 'chart-4', 'chart-5', 'chart-6'
            )),
        sort_order INT NOT NULL DEFAULT 0,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    """,
    "article_tags": """
        user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        article_id UUID NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
        tag_id UUID NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
        origin VARCHAR(16) NOT NULL CHECK (origin IN ('ai', 'manual')),
        confidence REAL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (user_id, article_id, tag_id)
    """,
    "user_article_states": """
        user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        article_id UUID NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
        is_read BOOLEAN NOT NULL DEFAULT FALSE,
        read_at TIMESTAMPTZ,
        is_starred BOOLEAN NOT NULL DEFAULT FALSE,
        starred_at TIMESTAMPTZ,
        note TEXT,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (user_id, article_id)
    """,
    "basket_items": """
        id UUID PRIMARY KEY,
        user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        article_id UUID NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
        sort_order INT NOT NULL DEFAULT 0,
        added_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (user_id, article_id)
    """,
    "report_templates": """
        id UUID PRIMARY KEY,
        user_id UUID REFERENCES users(id) ON DELETE CASCADE,
        is_system BOOLEAN NOT NULL DEFAULT FALSE,
        slug VARCHAR(64) UNIQUE,
        name VARCHAR(128) NOT NULL,
        description VARCHAR(512) NOT NULL DEFAULT '',
        system_prompt TEXT NOT NULL,
        user_prompt_template TEXT NOT NULL,
        output_structure_hint TEXT,
        default_language VARCHAR(16) NOT NULL DEFAULT 'zh-CN',
        model_tier VARCHAR(16) NOT NULL DEFAULT 'reasoning'
            CHECK (model_tier IN ('light', 'reasoning')),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT ck_report_templates_scope CHECK (is_system = (user_id IS NULL))
    """,
    "reports": """
        id UUID PRIMARY KEY,
        user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        template_id UUID REFERENCES report_templates(id) ON DELETE SET NULL,
        template_snapshot JSONB NOT NULL,
        title VARCHAR(255) NOT NULL,
        status VARCHAR(16) NOT NULL
            CHECK (status IN ('pending', 'streaming', 'completed', 'failed', 'cancelled')),
        extra_instructions TEXT,
        filter_snapshot JSONB NOT NULL DEFAULT '{}',
        synthesis_strategy VARCHAR(16) NOT NULL
            CHECK (synthesis_strategy IN ('direct', 'map_reduce')),
        content_markdown TEXT NOT NULL DEFAULT '',
        citations_json JSONB NOT NULL DEFAULT '{}',
        model_used VARCHAR(128),
        prompt_tokens INT NOT NULL DEFAULT 0,
        completion_tokens INT NOT NULL DEFAULT 0,
        error_message VARCHAR(512),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        completed_at TIMESTAMPTZ
    """,
    "report_articles": """
        report_id UUID NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
        citation_index INT NOT NULL CHECK (citation_index >= 1),
        article_id UUID REFERENCES articles(id) ON DELETE SET NULL,
        article_snapshot JSONB NOT NULL,
        PRIMARY KEY (report_id, citation_index)
    """,
    "job_runs": """
        id UUID PRIMARY KEY,
        job_type VARCHAR(32) NOT NULL CHECK (
            job_type IN (
                'fetch_rss', 'fetch_search', 'enrich_article', 'translate_article',
                'generate_report'
            )
        ),
        idempotency_key VARCHAR(255),
        source_id UUID,
        article_id UUID,
        user_id UUID,
        status VARCHAR(16) NOT NULL
            CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'skipped')),
        attempt INT NOT NULL DEFAULT 1,
        items_fetched INT NOT NULL DEFAULT 0,
        items_new INT NOT NULL DEFAULT 0,
        duration_ms INT,
        error_code VARCHAR(64),
        error_summary VARCHAR(512),
        started_at TIMESTAMPTZ,
        finished_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    """,
    "llm_usage_logs": """
        id UUID PRIMARY KEY,
        user_id UUID REFERENCES users(id) ON DELETE SET NULL,
        billed_scope VARCHAR(16) NOT NULL CHECK (billed_scope IN ('user', 'system_shared')),
        provider_id UUID REFERENCES llm_providers(id) ON DELETE SET NULL,
        task_type VARCHAR(32) NOT NULL CHECK (
            task_type IN (
                'enrich', 'translate_full', 'report_direct', 'report_map', 'report_reduce',
                'health_check'
            )
        ),
        model_tier VARCHAR(16) NOT NULL CHECK (model_tier IN ('light', 'reasoning')),
        model_name VARCHAR(128) NOT NULL,
        article_id UUID,
        report_id UUID,
        prompt_tokens INT NOT NULL DEFAULT 0,
        completion_tokens INT NOT NULL DEFAULT 0,
        total_tokens INT NOT NULL DEFAULT 0,
        latency_ms INT,
        status VARCHAR(16) NOT NULL CHECK (status IN ('ok', 'error', 'quota_blocked')),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    """,
}

INDEXES = (
    """CREATE UNIQUE INDEX uq_users_external_auth
       ON users (external_auth_provider, external_auth_subject)
       WHERE external_auth_provider IS NOT NULL""",
    "CREATE INDEX idx_user_sessions_expiry ON user_sessions (user_id, expires_at DESC)",
    "CREATE UNIQUE INDEX uq_llm_providers_default ON llm_providers (is_default) WHERE is_default",
    """CREATE UNIQUE INDEX uq_search_providers_default
       ON search_providers (is_default) WHERE is_default""",
    """CREATE UNIQUE INDEX uq_sources_shared ON sources (source_type, canonical_locator)
       WHERE visibility = 'shared' AND deleted_at IS NULL""",
    """CREATE UNIQUE INDEX uq_sources_private
       ON sources (owner_user_id, source_type, canonical_locator)
       WHERE visibility = 'private' AND deleted_at IS NULL""",
    """CREATE INDEX idx_sources_due ON sources (next_fetch_at)
       WHERE deleted_at IS NULL AND health_status <> 'paused'""",
    "CREATE INDEX idx_sources_owner ON sources (owner_user_id) WHERE owner_user_id IS NOT NULL",
    """CREATE UNIQUE INDEX uq_subscriptions_active ON subscriptions (user_id, source_id)
       WHERE deleted_at IS NULL""",
    """CREATE INDEX idx_sub_source_whitelist ON subscriptions (source_id)
       WHERE auto_translate_full AND deleted_at IS NULL""",
    "CREATE INDEX idx_articles_source_content_hash ON articles (source_id, content_hash)",
    """CREATE INDEX idx_articles_published_desc
       ON articles (COALESCE(published_at, fetched_at) DESC, id DESC)""",
    "CREATE INDEX idx_articles_title_trgm ON articles USING GIN (title gin_trgm_ops)",
    "CREATE INDEX idx_articles_tsv ON articles USING GIN (search_tsv)",
    """CREATE INDEX idx_enrichments_title_trgm
       ON article_enrichments USING GIN (title_translated gin_trgm_ops)""",
    """CREATE INDEX idx_enrichments_summary_trgm
       ON article_enrichments USING GIN (one_liner gin_trgm_ops)""",
    """CREATE UNIQUE INDEX uq_tags_sibling_slug
       ON tags (user_id, COALESCE(parent_id, '00000000-0000-0000-0000-000000000000'::uuid),
                slug)""",
    "CREATE INDEX idx_article_tags_trending ON article_tags (user_id, tag_id, created_at DESC)",
    """CREATE INDEX idx_user_article_states_starred
       ON user_article_states (user_id, is_starred, starred_at DESC) WHERE is_starred""",
    "CREATE INDEX idx_basket_items_order ON basket_items (user_id, sort_order, added_at)",
    "CREATE INDEX idx_reports_user_created ON reports (user_id, created_at DESC)",
    "CREATE INDEX idx_job_runs_source_created ON job_runs (source_id, created_at DESC)",
    "CREATE INDEX idx_job_runs_type_status ON job_runs (job_type, status, created_at DESC)",
    "CREATE INDEX idx_llm_usage_user_created ON llm_usage_logs (user_id, created_at DESC)",
    "CREATE INDEX idx_llm_usage_scope_created ON llm_usage_logs (billed_scope, created_at DESC)",
)

TEMPLATES = (
    ("daily-brief", "每日情报早报", "优先事件速览、按主题提炼要点、列出行动关注项。"),
    ("weekly-digest", "行业动态周报", "梳理本周核心趋势、分类呈现进展、标记待跟进信号。"),
    ("deep-synthesis", "专题深度综述", "说明背景脉络、拆解关键事实、评估影响并列出未解问题。"),
    ("viewpoint-matrix", "多方观点对比矩阵", "按议题列出各方立场与论据，归纳共识与分歧。"),
)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    for name, columns in TABLES.items():
        op.execute(f"CREATE TABLE {name} ({columns})")
    for index in INDEXES:
        op.execute(index)

    templates = sa.table(
        "report_templates",
        sa.column("id", sa.Uuid()),
        sa.column("is_system", sa.Boolean()),
        sa.column("slug", sa.String()),
        sa.column("name", sa.String()),
        sa.column("description", sa.String()),
        sa.column("system_prompt", sa.Text()),
        sa.column("user_prompt_template", sa.Text()),
        sa.column("output_structure_hint", sa.Text()),
    )
    op.bulk_insert(
        templates,
        [
            {
                "id": UUID(f"019af000-0000-7000-8000-{i:012d}"),
                "is_system": True,
                "slug": slug,
                "name": name,
                "description": structure,
                "system_prompt": (
                    "你是邸报编辑。只基于提供的材料综合，每项事实或观点用 [n] 标注出处。"
                ),
                "user_prompt_template": (
                    f"撰写《{name}》。范围：{{{{date_range}}}}，素材：{{{{article_count}}}} 篇。"
                    "使用 {{language}}。追加要求：{{extra_requirements}}。"
                ),
                "output_structure_hint": structure,
            }
            for i, (slug, name, structure) in enumerate(TEMPLATES, start=1)
        ],
    )


def downgrade() -> None:
    for name in reversed(TABLES):
        op.drop_table(name)
    # 扩展可能由部署者预先安装并供其他对象使用，降级保留。
