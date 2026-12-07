"""增加团队源包及报告模板共享、复制派生。"""

from alembic import op

revision = "0013_phase4_team_sharing"
down_revision = "0012_phase4_oauth_oidc"
branch_labels = None
depends_on = None


def _drop_template_scope() -> None:
    op.execute("""
        DO $$
        DECLARE constraint_name text;
        BEGIN
            FOR constraint_name IN
                SELECT c.conname FROM pg_constraint c
                JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey)
                WHERE c.conrelid = 'report_templates'::regclass AND c.contype = 'c'
                  AND a.attname = 'is_system'
            LOOP
                EXECUTE format('ALTER TABLE report_templates DROP CONSTRAINT %I', constraint_name);
            END LOOP;
        END $$;
    """)


def upgrade() -> None:
    op.execute("""
        CREATE TABLE source_packs (
            id UUID PRIMARY KEY,
            name VARCHAR(128) NOT NULL,
            slug VARCHAR(96) NOT NULL UNIQUE,
            description VARCHAR(512) NOT NULL DEFAULT '',
            category VARCHAR(64) NOT NULL DEFAULT '',
            created_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            is_official BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE INDEX idx_source_packs_updated ON source_packs (is_official DESC, updated_at DESC)
    """)
    op.execute("""
        CREATE TABLE source_pack_items (
            pack_id UUID NOT NULL REFERENCES source_packs(id) ON DELETE CASCADE,
            source_id UUID NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
            sort_order INTEGER NOT NULL DEFAULT 0,
            note VARCHAR(255) NOT NULL DEFAULT '',
            added_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (pack_id, source_id)
        )
    """)
    op.create_index("idx_source_pack_items_source", "source_pack_items", ["source_id"])
    op.execute("""
        ALTER TABLE report_templates
          ADD COLUMN visibility VARCHAR(16) NOT NULL DEFAULT 'private',
          ADD COLUMN forked_from_id UUID REFERENCES report_templates(id) ON DELETE SET NULL
    """)
    op.execute("UPDATE report_templates SET visibility = 'system' WHERE is_system")
    _drop_template_scope()
    op.execute("""
        ALTER TABLE report_templates
          ADD CONSTRAINT ck_report_templates_visibility
            CHECK (visibility IN ('private', 'shared', 'system')),
          ADD CONSTRAINT ck_report_templates_scope
            CHECK ((visibility = 'system' AND is_system AND user_id IS NULL)
              OR (visibility IN ('private', 'shared') AND NOT is_system AND user_id IS NOT NULL))
    """)
    op.execute("""
        CREATE INDEX idx_report_templates_shared ON report_templates (updated_at DESC)
        WHERE visibility = 'shared'
    """)


def downgrade() -> None:
    _drop_template_scope()
    op.drop_index("idx_report_templates_shared", table_name="report_templates")
    op.drop_constraint("ck_report_templates_visibility", "report_templates", type_="check")
    op.drop_column("report_templates", "forked_from_id")
    op.drop_column("report_templates", "visibility")
    op.execute("""
        ALTER TABLE report_templates ADD CONSTRAINT ck_report_templates_scope
          CHECK (is_system = (user_id IS NULL))
    """)
    op.drop_table("source_pack_items")
    op.drop_table("source_packs")
