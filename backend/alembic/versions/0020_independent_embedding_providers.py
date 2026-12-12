"""将原有 HTTP 向量配置迁入独立服务，保留实际生效的默认项。"""

import sqlalchemy as sa
from uuid6 import uuid7

from alembic import context, op
from app.core.config import get_settings
from app.core.crypto import CredentialCipher, credential_aad

revision = "0020_independent_embedding_providers"
down_revision = "0019_cli_native_providers"
branch_labels = None
depends_on = None


def _migrate_providers():
    connection = op.get_bind()
    # 从读取配置到删除旧列期间禁止并发改址、换密钥或切换默认项。
    connection.execute(sa.text("LOCK TABLE llm_providers IN ACCESS EXCLUSIVE MODE"))
    active_source_id = connection.scalar(
        sa.text("""
        SELECT CASE WHEN provider_type = 'openai_compatible' THEN id
                    WHEN provider_type = 'cli_native' AND embedding_provider_id <> id
                    THEN embedding_provider_id END
        FROM llm_providers WHERE is_default AND is_enabled
    """)
    )
    # 仅合格的 HTTP 行有机会成为默认项，CLI 指向停用、空模型等行时不另选。
    rows = connection.execute(
        sa.text("""
        SELECT id, name, base_url, btrim(embedding_model) AS embedding_model,
               encrypted_api_key, credential_updated_at, is_enabled, created_at, updated_at
          FROM llm_providers
         WHERE provider_type = 'openai_compatible'
           AND btrim(coalesce(embedding_model, '')) <> ''
           AND btrim(coalesce(base_url, '')) <> ''
    """)
    ).mappings()
    cipher = CredentialCipher.from_settings(get_settings())
    insert = sa.text("""
        INSERT INTO embedding_providers
            (id, name, base_url, embedding_model, encrypted_api_key, credential_updated_at,
             is_enabled, is_default, created_at, updated_at)
        VALUES (:id, :name, :base_url, :embedding_model, :encrypted_api_key,
                :credential_updated_at, :is_enabled, :is_default, :created_at, :updated_at)
    """)
    for row in rows:
        values = dict(row)
        new_id = uuid7()
        values["id"] = new_id
        values["is_default"] = row["is_enabled"] and row["id"] == active_source_id
        if row["encrypted_api_key"]:
            key = cipher.decrypt(
                row["encrypted_api_key"],
                aad=credential_aad("llm_providers", row["id"], "encrypted_api_key"),
            )
            values["encrypted_api_key"] = cipher.encrypt(
                key, aad=credential_aad("embedding_providers", new_id, "encrypted_api_key")
            )
        connection.execute(insert, values)


def upgrade():
    op.execute("""
        CREATE TABLE embedding_providers (
            id uuid PRIMARY KEY,
            name varchar(128) NOT NULL UNIQUE,
            base_url varchar(512) NOT NULL,
            encrypted_api_key text,
            credential_updated_at timestamptz,
            embedding_model varchar(128) NOT NULL,
            is_default boolean NOT NULL DEFAULT false,
            is_enabled boolean NOT NULL DEFAULT true,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT ck_embedding_providers_default_enabled CHECK (NOT is_default OR is_enabled)
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_embedding_providers_default
        ON embedding_providers (is_default) WHERE is_default
    """)
    if not context.is_offline_mode():
        _migrate_providers()
    op.execute("""
        ALTER TABLE llm_usage_logs ADD COLUMN embedding_provider_id uuid
            REFERENCES embedding_providers(id) ON DELETE SET NULL
    """)
    op.execute("""
        CREATE INDEX idx_llm_usage_embedding_provider ON llm_usage_logs (embedding_provider_id)
            WHERE embedding_provider_id IS NOT NULL
    """)
    op.execute("""
        ALTER TABLE llm_providers DROP CONSTRAINT llm_provider_transport,
            DROP COLUMN embedding_provider_id, DROP COLUMN embedding_model,
            ADD CONSTRAINT llm_provider_transport CHECK (
                (provider_type='cli_native' AND cli_engine IS NOT NULL)
                OR (provider_type='openai_compatible' AND cli_engine IS NULL)
            )
    """)


def downgrade():
    op.execute("LOCK TABLE embedding_providers, llm_usage_logs IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM embedding_providers)
               OR EXISTS (SELECT 1 FROM llm_usage_logs WHERE embedding_provider_id IS NOT NULL)
            THEN RAISE EXCEPTION '存在独立向量配置或用量关联，拒绝回退。';
            END IF;
        END $$
    """)
    op.execute("""
        ALTER TABLE llm_providers DROP CONSTRAINT llm_provider_transport,
            ADD COLUMN embedding_model varchar(128),
            ADD COLUMN embedding_provider_id uuid REFERENCES llm_providers(id) ON DELETE SET NULL,
            ADD CONSTRAINT llm_provider_transport CHECK (
                (provider_type='cli_native' AND cli_engine IS NOT NULL AND embedding_model IS NULL)
                OR (provider_type='openai_compatible' AND cli_engine IS NULL
                    AND embedding_provider_id IS NULL)
            )
    """)
    op.execute("ALTER TABLE llm_usage_logs DROP COLUMN embedding_provider_id")
    op.execute("DROP TABLE embedding_providers")
