"""Milestone 2 agentic schema: memories, tool_approvals, routines, routine_runs, mcp_servers.

Revision ID: 0002_m2_agentic_schema
Revises: 0001_m1_initial_schema
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op
from app.db.base import TSVectorType, VectorType

revision: str = "0002_m2_agentic_schema"
down_revision: str | None = "0001_m1_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    is_pg = _is_postgres()
    if is_pg:
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    json_type = postgresql.JSONB() if is_pg else sa.JSON()
    uuid_default = sa.text("gen_random_uuid()") if is_pg else None
    bool_true = sa.text("true") if is_pg else sa.text("1")
    bool_false = sa.text("false") if is_pg else sa.text("0")
    empty_array_default = sa.literal_column("'[]'::jsonb" if is_pg else "'[]'")
    empty_object_default = sa.literal_column("'{}'::jsonb" if is_pg else "'{}'")

    # ---- memories -----------------------------------------------------------
    content_tsv_col = (
        sa.Column(
            "content_tsv",
            TSVectorType(),
            sa.Computed("to_tsvector('english', coalesce(content, ''))", persisted=True),
            nullable=True,
        )
        if is_pg
        else sa.Column("content_tsv", sa.Text(), nullable=True)
    )

    op.create_table(
        "memories",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, server_default=uuid_default),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_memories_user_id_users"),
            nullable=False,
        ),
        sa.Column(
            "bot_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("bots.id", ondelete="CASCADE", name="fk_memories_bot_id_bots"),
            nullable=True,
        ),
        sa.Column("scope", sa.Text(), nullable=False, server_default=sa.text("'global'")),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("tags", json_type, nullable=False, server_default=empty_array_default),
        sa.Column("embedding", VectorType(), nullable=True),
        content_tsv_col,
        sa.Column("source", sa.Text(), nullable=False, server_default=sa.text("'manual'")),
        sa.Column(
            "source_conversation_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "conversations.id",
                ondelete="SET NULL",
                name="fk_memories_source_conversation_id_conversations",
            ),
            nullable=True,
        ),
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
        sa.CheckConstraint("scope IN ('global', 'bot')", name="valid_scope"),
        sa.CheckConstraint("source IN ('tool', 'manual')", name="valid_source"),
        sa.CheckConstraint(
            "(scope = 'global' AND bot_id IS NULL) OR (scope = 'bot' AND bot_id IS NOT NULL)",
            name="scope_bot_consistency",
        ),
    )
    op.create_index("ix_memories_user_id", "memories", ["user_id"])
    op.create_index("ix_memories_user_bot", "memories", ["user_id", "bot_id"])
    op.create_index("ix_memories_user_updated_at", "memories", ["user_id", "updated_at"])
    if is_pg:
        op.create_index(
            "ix_memories_content_tsv",
            "memories",
            ["content_tsv"],
            postgresql_using="gin",
        )

    # ---- tool_approvals -----------------------------------------------------
    op.create_table(
        "tool_approvals",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, server_default=uuid_default),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_tool_approvals_user_id_users"),
            nullable=False,
        ),
        sa.Column(
            "conversation_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "conversations.id",
                ondelete="CASCADE",
                name="fk_tool_approvals_conversation_id_conversations",
            ),
            nullable=False,
        ),
        sa.Column(
            "message_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "messages.id",
                ondelete="CASCADE",
                name="fk_tool_approvals_message_id_messages",
            ),
            nullable=False,
        ),
        sa.Column("tool_call_id", sa.Text(), nullable=False),
        sa.Column("tool_name", sa.Text(), nullable=False),
        sa.Column("arguments", json_type, nullable=False, server_default=empty_object_default),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'pending'")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'denied', 'expired')",
            name="valid_status",
        ),
    )
    op.create_index("ix_tool_approvals_user_id", "tool_approvals", ["user_id"])
    op.create_index("ix_tool_approvals_user_status", "tool_approvals", ["user_id", "status"])
    op.create_index("ix_tool_approvals_conversation_id", "tool_approvals", ["conversation_id"])
    op.create_index("ix_tool_approvals_message_id", "tool_approvals", ["message_id"])

    # ---- routines -----------------------------------------------------------
    op.create_table(
        "routines",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, server_default=uuid_default),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_routines_user_id_users"),
            nullable=False,
        ),
        sa.Column(
            "bot_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("bots.id", ondelete="CASCADE", name="fk_routines_bot_id_bots"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("schedule_type", sa.Text(), nullable=False),
        sa.Column("cron_expr", sa.Text(), nullable=True),
        sa.Column("interval_seconds", sa.Integer(), nullable=True),
        sa.Column("run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("timezone", sa.Text(), nullable=False, server_default=sa.text("'UTC'")),
        sa.Column(
            "target_conversation_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "conversations.id",
                ondelete="SET NULL",
                name="fk_routines_target_conversation_id_conversations",
            ),
            nullable=True,
        ),
        sa.Column("delivery", sa.Text(), nullable=False, server_default=sa.text("'dedicated'")),
        sa.Column("is_paused", sa.Boolean(), nullable=False, server_default=bool_false),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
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
            "schedule_type IN ('cron', 'interval', 'once')",
            name="valid_schedule_type",
        ),
        sa.CheckConstraint("delivery IN ('existing', 'dedicated')", name="valid_delivery"),
    )
    op.create_index("ix_routines_user_id", "routines", ["user_id"])
    op.create_index("ix_routines_user_updated_at", "routines", ["user_id", "updated_at"])
    op.create_index("ix_routines_due", "routines", ["is_paused", "next_run_at"])

    # ---- routine_runs -------------------------------------------------------
    op.create_table(
        "routine_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, server_default=uuid_default),
        sa.Column(
            "routine_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "routines.id",
                ondelete="CASCADE",
                name="fk_routine_runs_routine_id_routines",
            ),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_routine_runs_user_id_users"),
            nullable=False,
        ),
        sa.Column("trigger", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("output_summary", sa.Text(), nullable=True),
        sa.Column(
            "conversation_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "conversations.id",
                ondelete="SET NULL",
                name="fk_routine_runs_conversation_id_conversations",
            ),
            nullable=True,
        ),
        sa.Column(
            "message_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "messages.id",
                ondelete="SET NULL",
                name="fk_routine_runs_message_id_messages",
            ),
            nullable=True,
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.CheckConstraint("trigger IN ('schedule', 'manual')", name="valid_trigger"),
        sa.CheckConstraint(
            "status IN ('running', 'success', 'failed', 'skipped')",
            name="valid_status",
        ),
    )
    op.create_index("ix_routine_runs_routine_id", "routine_runs", ["routine_id"])
    op.create_index("ix_routine_runs_user_id", "routine_runs", ["user_id"])
    op.create_index(
        "ix_routine_runs_routine_started_at", "routine_runs", ["routine_id", "started_at"]
    )

    # ---- mcp_servers --------------------------------------------------------
    op.create_table(
        "mcp_servers",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, server_default=uuid_default),
        sa.Column(
            "owner_user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "users.id",
                ondelete="CASCADE",
                name="fk_mcp_servers_owner_user_id_users",
            ),
            nullable=True,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("transport", sa.Text(), nullable=False),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("command", sa.Text(), nullable=True),
        sa.Column("args", json_type, nullable=False, server_default=empty_array_default),
        sa.Column("secrets_ciphertext", sa.LargeBinary(), nullable=True),
        sa.Column("secrets_nonce", sa.LargeBinary(), nullable=True),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=bool_true),
        sa.Column("cached_tools", json_type, nullable=False, server_default=empty_array_default),
        sa.Column("tools_cached_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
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
            "transport IN ('streamable-http', 'sse', 'stdio')",
            name="valid_transport",
        ),
    )
    op.create_index("ix_mcp_servers_owner_user_id", "mcp_servers", ["owner_user_id"])
    op.create_index(
        "ix_mcp_servers_owner_updated_at", "mcp_servers", ["owner_user_id", "updated_at"]
    )

    # ---- seed M2 app_settings defaults idempotently -------------------------
    if is_pg:
        op.execute(
            """
            INSERT INTO app_settings (key, value) VALUES
              ('web_search_backend', '"searxng"'::jsonb),
              ('web_search_base_url', '""'::jsonb),
              ('web_search_api_key_encrypted', 'null'::jsonb),
              ('web_search_api_key_hint', 'null'::jsonb),
              ('sandbox_cpu_limit', '1.0'::jsonb),
              ('sandbox_memory_mb', '512'::jsonb),
              ('sandbox_timeout_seconds', '60'::jsonb),
              ('memory_injection_budget', '4000'::jsonb),
              ('approval_timeout_seconds', '300'::jsonb)
            ON CONFLICT (key) DO NOTHING
            """
        )
    else:
        op.execute(
            """
            INSERT OR IGNORE INTO app_settings (key, value) VALUES
              ('web_search_backend', '"searxng"'),
              ('web_search_base_url', '""'),
              ('web_search_api_key_encrypted', 'null'),
              ('web_search_api_key_hint', 'null'),
              ('sandbox_cpu_limit', '1.0'),
              ('sandbox_memory_mb', '512'),
              ('sandbox_timeout_seconds', '60'),
              ('memory_injection_budget', '4000'),
              ('approval_timeout_seconds', '300')
            """
        )


def downgrade() -> None:
    op.drop_table("mcp_servers")
    op.drop_table("routine_runs")
    op.drop_table("routines")
    op.drop_table("tool_approvals")
    op.drop_table("memories")
    if _is_postgres():
        op.execute(
            """
            DELETE FROM app_settings WHERE key IN (
              'web_search_backend',
              'web_search_base_url',
              'web_search_api_key_encrypted',
              'web_search_api_key_hint',
              'sandbox_cpu_limit',
              'sandbox_memory_mb',
              'sandbox_timeout_seconds',
              'memory_injection_budget',
              'approval_timeout_seconds'
            )
            """
        )
    else:
        op.execute(
            """
            DELETE FROM app_settings WHERE key IN (
              'web_search_backend',
              'web_search_base_url',
              'web_search_api_key_encrypted',
              'web_search_api_key_hint',
              'sandbox_cpu_limit',
              'sandbox_memory_mb',
              'sandbox_timeout_seconds',
              'memory_injection_budget',
              'approval_timeout_seconds'
            )
            """
        )
