"""Milestone 1 initial schema: auth, providers, bots, conversations, messages, files.

Revision ID: 0001_m1_initial_schema
Revises:
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0001_m1_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    is_pg = _is_postgres()
    if is_pg:
        op.execute("CREATE EXTENSION IF NOT EXISTS citext")
        op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")

    citext_type = postgresql.CITEXT() if is_pg else sa.String(320, collation="NOCASE")
    json_type = postgresql.JSONB() if is_pg else sa.JSON()
    uuid_default = sa.text("gen_random_uuid()") if is_pg else None
    bool_true = sa.text("true") if is_pg else sa.text("1")
    bool_false = sa.text("false") if is_pg else sa.text("0")
    enabled_tools_default = sa.literal_column(
        '\'{"memory": false, "shell": false, "web_search": false, "mcp_server_ids": []}\'::jsonb'
        if is_pg
        else '\'{"memory": false, "shell": false, "web_search": false, "mcp_server_ids": []}\''
    )

    # ---- users --------------------------------------------------------------
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, server_default=uuid_default),
        sa.Column("email", citext_type, nullable=False),
        sa.Column("username", citext_type, nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=bool_true),
        sa.Column("must_change_password", sa.Boolean(), nullable=False, server_default=bool_false),
        sa.Column("timezone", sa.Text(), nullable=False, server_default=sa.text("'UTC'")),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("role IN ('admin', 'user')", name="valid_role"),
        sa.UniqueConstraint("email", name="uq_users_email"),
        sa.UniqueConstraint("username", name="uq_users_username"),
    )

    # ---- refresh_tokens -----------------------------------------------------
    op.create_table(
        "refresh_tokens",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, server_default=uuid_default),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_refresh_tokens_user_id_users"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.Text(), nullable=False),
        sa.Column("family_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("replaced_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("token_hash", name="uq_refresh_tokens_token_hash"),
    )
    op.create_index("ix_refresh_tokens_user_id", "refresh_tokens", ["user_id"])
    op.create_index("ix_refresh_tokens_family_id", "refresh_tokens", ["family_id"])

    # ---- app_settings -------------------------------------------------------
    op.create_table(
        "app_settings",
        sa.Column("key", sa.Text(), primary_key=True),
        sa.Column("value", json_type, nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_by",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL", name="fk_app_settings_updated_by_users"),
            nullable=True,
        ),
    )

    # Seed default settings idempotently.
    if is_pg:
        op.execute(
            """
            INSERT INTO app_settings (key, value) VALUES
              ('allow_registration', 'false'::jsonb),
              ('max_upload_bytes', '26214400'::jsonb),
              ('allow_user_local_providers', 'false'::jsonb)
            ON CONFLICT (key) DO NOTHING
            """
        )
    else:
        op.execute(
            """
            INSERT OR IGNORE INTO app_settings (key, value) VALUES
              ('allow_registration', 'false'),
              ('max_upload_bytes', '26214400'),
              ('allow_user_local_providers', 'false')
            """
        )

    # ---- llm_providers ------------------------------------------------------
    op.create_table(
        "llm_providers",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, server_default=uuid_default),
        sa.Column(
            "owner_user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "users.id", ondelete="CASCADE", name="fk_llm_providers_owner_user_id_users"
            ),
            nullable=True,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("base_url", sa.Text(), nullable=True),
        sa.Column("api_key_ciphertext", sa.LargeBinary(), nullable=True),
        sa.Column("api_key_nonce", sa.LargeBinary(), nullable=True),
        sa.Column("api_key_hint", sa.Text(), nullable=True),
        sa.Column("extra_config", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=bool_true),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "type IN ('openai', 'anthropic', 'xai', 'ollama', 'openai-compatible')",
            name="valid_type",
        ),
    )
    op.create_index("ix_llm_providers_owner_user_id", "llm_providers", ["owner_user_id"])
    op.create_index(
        "ix_llm_providers_owner_updated_at", "llm_providers", ["owner_user_id", "updated_at"]
    )

    # ---- bots ---------------------------------------------------------------
    op.create_table(
        "bots",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, server_default=uuid_default),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_bots_user_id_users"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("avatar_icon", sa.Text(), nullable=True),
        sa.Column("system_prompt", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column(
            "provider_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "llm_providers.id",
                ondelete="SET NULL",
                name="fk_bots_provider_id_llm_providers",
            ),
            nullable=True,
        ),
        sa.Column("model_id", sa.Text(), nullable=True),
        sa.Column("temperature", sa.Float(), nullable=False, server_default=sa.text("0.7")),
        sa.Column(
            "enabled_tools",
            json_type,
            nullable=False,
            server_default=enabled_tools_default,
        ),
        sa.Column(
            "execution_policy",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'safe_reads_auto'"),
        ),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=bool_false),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "execution_policy IN ('safe_reads_auto', 'approve_every', 'auto_all')",
            name="valid_execution_policy",
        ),
    )
    op.create_index("ix_bots_user_id", "bots", ["user_id"])
    op.create_index("ix_bots_user_updated_at", "bots", ["user_id", "updated_at"])
    op.create_index(
        "uq_bots_user_default",
        "bots",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("is_default IS TRUE"),
        sqlite_where=sa.text("is_default = 1"),
    )

    # ---- conversations ------------------------------------------------------
    op.create_table(
        "conversations",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, server_default=uuid_default),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_conversations_user_id_users"),
            nullable=False,
        ),
        sa.Column(
            "bot_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("bots.id", ondelete="SET NULL", name="fk_conversations_bot_id_bots"),
            nullable=True,
        ),
        sa.Column(
            "title",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'New conversation'"),
        ),
        sa.Column(
            "provider_id_override",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "llm_providers.id",
                ondelete="SET NULL",
                name="fk_conversations_provider_id_override_llm_providers",
            ),
            nullable=True,
        ),
        sa.Column("model_id_override", sa.Text(), nullable=True),
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=bool_false),
        sa.Column("kind", sa.Text(), nullable=False, server_default=sa.text("'chat'")),
        sa.Column("last_message_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_conversations_user_id", "conversations", ["user_id"])
    op.create_index("ix_conversations_user_updated_at", "conversations", ["user_id", "updated_at"])
    op.create_index(
        "ix_conversations_user_last_message_at",
        "conversations",
        ["user_id", "last_message_at"],
    )

    # ---- messages -----------------------------------------------------------
    op.create_table(
        "messages",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, server_default=uuid_default),
        sa.Column(
            "conversation_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "conversations.id",
                ondelete="CASCADE",
                name="fk_messages_conversation_id_conversations",
            ),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_messages_user_id_users"),
            nullable=False,
        ),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'complete'")),
        sa.Column("tool_calls", json_type, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("provider_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("model_id", sa.Text(), nullable=True),
        sa.Column("usage", json_type, nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("conversation_id", "seq", name="uq_messages_conversation_seq"),
        sa.CheckConstraint(
            "role IN ('user', 'assistant', 'system', 'tool')",
            name="valid_role",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'streaming', 'complete', "
            "'stopped', 'error', 'awaiting_approval')",
            name="valid_status",
        ),
    )
    op.create_index("ix_messages_user_id", "messages", ["user_id"])
    op.create_index("ix_messages_conversation_id", "messages", ["conversation_id"])

    # ---- files --------------------------------------------------------------
    op.create_table(
        "files",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, server_default=uuid_default),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_files_user_id_users"),
            nullable=False,
        ),
        sa.Column(
            "conversation_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "conversations.id",
                ondelete="SET NULL",
                name="fk_files_conversation_id_conversations",
            ),
            nullable=True,
        ),
        sa.Column(
            "message_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("messages.id", ondelete="SET NULL", name="fk_files_message_id_messages"),
            nullable=True,
        ),
        sa.Column(
            "bot_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("bots.id", ondelete="SET NULL", name="fk_files_bot_id_bots"),
            nullable=True,
        ),
        sa.Column("original_name", sa.Text(), nullable=False),
        sa.Column("sanitized_name", sa.Text(), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column("mime_type", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False, server_default=sa.text("'upload'")),
        sa.Column("extracted_text", sa.Text(), nullable=True),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("kind IN ('image', 'document', 'generated')", name="valid_kind"),
        sa.CheckConstraint("source IN ('upload', 'tool')", name="valid_source"),
    )
    op.create_index("ix_files_user_id", "files", ["user_id"])
    op.create_index("ix_files_user_created_at", "files", ["user_id", "created_at"])
    op.create_index("ix_files_conversation_id", "files", ["conversation_id"])
    op.create_index("ix_files_message_id", "files", ["message_id"])


def downgrade() -> None:
    op.drop_table("files")
    op.drop_table("messages")
    op.drop_table("conversations")
    op.drop_table("bots")
    op.drop_table("llm_providers")
    op.drop_table("app_settings")
    op.drop_table("refresh_tokens")
    op.drop_table("users")
