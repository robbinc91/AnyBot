"""Milestone 4 multi-bot collaboration: bot_delegations, room fields, participants, attribution.

Revision ID: 0004_m4_multibot
Revises: 0003_m2_routines_mcp_align
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004_m4_multibot"
down_revision: str | None = "0003_m2_routines_mcp_align"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    is_pg = _is_postgres()
    uuid_default = sa.text("gen_random_uuid()") if is_pg else None

    # ---- conversations: room columns ----------------------------------------
    op.add_column("conversations", sa.Column("room_instructions", sa.Text(), nullable=True))
    op.add_column(
        "conversations",
        sa.Column(
            "routing_mode",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'round_robin'"),
        ),
    )
    op.add_column(
        "conversations",
        sa.Column("coordinator_bot_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.add_column(
        "conversations",
        sa.Column(
            "max_bot_turns",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("5"),
        ),
    )
    if is_pg:
        op.create_foreign_key(
            "fk_conversations_coordinator_bot_id_bots",
            "conversations",
            "bots",
            ["coordinator_bot_id"],
            ["id"],
            ondelete="SET NULL",
        )
        op.create_check_constraint(
            "valid_routing_mode",
            "conversations",
            "routing_mode IN ('round_robin', 'coordinator')",
        )
        op.create_check_constraint(
            "valid_max_bot_turns",
            "conversations",
            "max_bot_turns >= 1 AND max_bot_turns <= 10",
        )
    else:
        with op.batch_alter_table("conversations") as batch_op:
            batch_op.create_foreign_key(
                "fk_conversations_coordinator_bot_id_bots",
                "bots",
                ["coordinator_bot_id"],
                ["id"],
                ondelete="SET NULL",
            )
            batch_op.create_check_constraint(
                "valid_routing_mode",
                "routing_mode IN ('round_robin', 'coordinator')",
            )
            batch_op.create_check_constraint(
                "valid_max_bot_turns",
                "max_bot_turns >= 1 AND max_bot_turns <= 10",
            )

    # ---- messages: sender bot attribution -----------------------------------
    op.add_column(
        "messages",
        sa.Column("sender_bot_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.add_column(
        "messages",
        sa.Column("sender_bot_name", sa.String(length=120), nullable=True),
    )
    if is_pg:
        op.create_foreign_key(
            "fk_messages_sender_bot_id_bots",
            "messages",
            "bots",
            ["sender_bot_id"],
            ["id"],
            ondelete="SET NULL",
        )
    else:
        with op.batch_alter_table("messages") as batch_op:
            batch_op.create_foreign_key(
                "fk_messages_sender_bot_id_bots",
                "bots",
                ["sender_bot_id"],
                ["id"],
                ondelete="SET NULL",
            )

    # ---- tool_approvals: bot attribution ------------------------------------
    op.add_column(
        "tool_approvals",
        sa.Column("bot_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.add_column(
        "tool_approvals",
        sa.Column("bot_name", sa.String(length=120), nullable=True),
    )
    if is_pg:
        op.create_foreign_key(
            "fk_tool_approvals_bot_id_bots",
            "tool_approvals",
            "bots",
            ["bot_id"],
            ["id"],
            ondelete="SET NULL",
        )
    else:
        with op.batch_alter_table("tool_approvals") as batch_op:
            batch_op.create_foreign_key(
                "fk_tool_approvals_bot_id_bots",
                "bots",
                ["bot_id"],
                ["id"],
                ondelete="SET NULL",
            )

    # ---- conversation_participants ------------------------------------------
    op.create_table(
        "conversation_participants",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, server_default=uuid_default),
        sa.Column(
            "conversation_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "conversations.id",
                ondelete="CASCADE",
                name="fk_conversation_participants_conversation_id_conversations",
            ),
            nullable=False,
        ),
        sa.Column(
            "bot_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "bots.id",
                ondelete="CASCADE",
                name="fk_conversation_participants_bot_id_bots",
            ),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "conversation_id",
            "bot_id",
            name="uq_conversation_participants_conv_bot",
        ),
    )
    op.create_index(
        "ix_conversation_participants_conversation_id",
        "conversation_participants",
        ["conversation_id"],
    )
    op.create_index(
        "ix_conversation_participants_bot_id",
        "conversation_participants",
        ["bot_id"],
    )

    # ---- bot_delegations ----------------------------------------------------
    op.create_table(
        "bot_delegations",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, server_default=uuid_default),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_bot_delegations_user_id_users"),
            nullable=False,
        ),
        sa.Column(
            "parent_conversation_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "conversations.id",
                ondelete="SET NULL",
                name="fk_bot_delegations_parent_conversation_id_conversations",
            ),
            nullable=True,
        ),
        sa.Column(
            "parent_message_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "messages.id",
                ondelete="SET NULL",
                name="fk_bot_delegations_parent_message_id_messages",
            ),
            nullable=True,
        ),
        sa.Column(
            "caller_bot_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "bots.id",
                ondelete="SET NULL",
                name="fk_bot_delegations_caller_bot_id_bots",
            ),
            nullable=True,
        ),
        sa.Column(
            "target_bot_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "bots.id",
                ondelete="SET NULL",
                name="fk_bot_delegations_target_bot_id_bots",
            ),
            nullable=True,
        ),
        sa.Column(
            "target_conversation_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "conversations.id",
                ondelete="SET NULL",
                name="fk_bot_delegations_target_conversation_id_conversations",
            ),
            nullable=True,
        ),
        sa.Column("depth", sa.Integer(), nullable=False),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("task", sa.Text(), nullable=False),
        sa.Column("context", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'running'"),
        ),
        sa.Column("response_text", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("depth >= 1", name="valid_depth"),
        sa.CheckConstraint("mode IN ('sync', 'async')", name="valid_mode"),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed', 'timed_out', 'cancelled')",
            name="valid_status",
        ),
    )
    op.create_index("ix_bot_delegations_user_id", "bot_delegations", ["user_id"])
    op.create_index(
        "ix_bot_delegations_parent_conversation_id",
        "bot_delegations",
        ["parent_conversation_id"],
    )
    op.create_index(
        "ix_bot_delegations_user_created_at",
        "bot_delegations",
        ["user_id", "created_at"],
    )


def downgrade() -> None:
    is_pg = _is_postgres()

    op.drop_table("bot_delegations")
    op.drop_table("conversation_participants")

    if is_pg:
        op.drop_constraint("fk_tool_approvals_bot_id_bots", "tool_approvals", type_="foreignkey")
        op.drop_column("tool_approvals", "bot_name")
        op.drop_column("tool_approvals", "bot_id")

        op.drop_constraint("fk_messages_sender_bot_id_bots", "messages", type_="foreignkey")
        op.drop_column("messages", "sender_bot_name")
        op.drop_column("messages", "sender_bot_id")

        op.drop_constraint("ck_conversations_valid_max_bot_turns", "conversations", type_="check")
        op.drop_constraint("ck_conversations_valid_routing_mode", "conversations", type_="check")
        op.drop_constraint(
            "fk_conversations_coordinator_bot_id_bots", "conversations", type_="foreignkey"
        )
        op.drop_column("conversations", "max_bot_turns")
        op.drop_column("conversations", "coordinator_bot_id")
        op.drop_column("conversations", "routing_mode")
        op.drop_column("conversations", "room_instructions")
    else:
        with op.batch_alter_table("tool_approvals") as batch_op:
            batch_op.drop_constraint("fk_tool_approvals_bot_id_bots", type_="foreignkey")
            batch_op.drop_column("bot_name")
            batch_op.drop_column("bot_id")

        with op.batch_alter_table("messages") as batch_op:
            batch_op.drop_constraint("fk_messages_sender_bot_id_bots", type_="foreignkey")
            batch_op.drop_column("sender_bot_name")
            batch_op.drop_column("sender_bot_id")

        with op.batch_alter_table("conversations") as batch_op:
            batch_op.drop_constraint("valid_max_bot_turns", type_="check")
            batch_op.drop_constraint("valid_routing_mode", type_="check")
            batch_op.drop_constraint(
                "fk_conversations_coordinator_bot_id_bots", type_="foreignkey"
            )
            batch_op.drop_column("max_bot_turns")
            batch_op.drop_column("coordinator_bot_id")
            batch_op.drop_column("routing_mode")
            batch_op.drop_column("room_instructions")
