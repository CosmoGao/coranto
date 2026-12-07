"""新增单点登录提供商与外部账号绑定。"""

from alembic import op

revision = "0012_phase4_oauth_oidc"
down_revision = "0011_phase4_api_keys"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE oauth_providers (
            id UUID PRIMARY KEY,
            slug VARCHAR(64) NOT NULL UNIQUE,
            provider_type VARCHAR(24) NOT NULL
                CONSTRAINT ck_oauth_provider_type CHECK (provider_type IN ('feishu', 'oidc')),
            display_name VARCHAR(128) NOT NULL,
            is_enabled BOOLEAN NOT NULL DEFAULT FALSE,
            client_id VARCHAR(255) NOT NULL,
            encrypted_client_secret TEXT NOT NULL,
            credential_updated_at TIMESTAMPTZ,
            issuer_url VARCHAR(512),
            authorize_url VARCHAR(512),
            token_url VARCHAR(512),
            userinfo_url VARCHAR(512),
            jwks_uri VARCHAR(512),
            scopes VARCHAR(512) NOT NULL DEFAULT '',
            auto_register BOOLEAN NOT NULL DEFAULT FALSE,
            default_role VARCHAR(16) NOT NULL DEFAULT 'member'
                CONSTRAINT ck_oauth_provider_role CHECK (default_role IN ('member', 'admin')),
            allowed_email_domains JSONB NOT NULL DEFAULT '[]'::jsonb
                CONSTRAINT ck_oauth_provider_domains
                CHECK (jsonb_typeof(allowed_email_domains) = 'array'),
            auto_link_by_verified_email BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE TABLE user_external_identities (
            id UUID PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            provider_slug VARCHAR(64) NOT NULL,
            provider_type VARCHAR(24) NOT NULL CONSTRAINT ck_external_identity_provider_type
                CHECK (provider_type IN ('feishu', 'oidc')),
            provider_namespace CHAR(64) NOT NULL,
            external_subject VARCHAR(255) NOT NULL,
            external_email VARCHAR(255),
            external_name VARCHAR(255),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            last_login_at TIMESTAMPTZ,
            CONSTRAINT uq_external_identity_subject UNIQUE (provider_slug, external_subject),
            CONSTRAINT uq_external_identity_user_provider UNIQUE (user_id, provider_slug)
        )
    """)
    op.execute(
        "CREATE INDEX idx_user_external_identities_user ON user_external_identities (user_id)"
    )


def downgrade() -> None:
    op.drop_table("user_external_identities")
    op.drop_table("oauth_providers")
