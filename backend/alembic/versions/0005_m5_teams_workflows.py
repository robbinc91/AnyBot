"""Milestone 5 default bot, teams, workflows, and leader routing.

Revision ID: 0005_m5_teams_workflows
Revises: 0004_m4_multibot
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0005_m5_teams_workflows"
down_revision: str | None = "0004_m4_multibot"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _json_type() -> sa.types.TypeEngine:
    return postgresql.JSONB() if _is_postgres() else sa.JSON()


def upgrade() -> None:
    is_pg = _is_postgres()
    uuid_default = sa.text("gen_random_uuid()") if is_pg else None
    bool_false = sa.text("false") if is_pg else sa.text("0")
    steps_default = sa.literal_column("'[]'::jsonb") if is_pg else sa.literal_column("'[]'")

    # ---- workflows ----------------------------------------------------------
    op.create_table(
        "workflows",
        sa.Column(
            "id",
            sa.Uuid(as_uuid=True),
            primary_key=True,
            server_default=uuid_default,
        ),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_workflows_user_id_users"),
            nullable=False,
        ),
        sa.Column(
            "room_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "conversations.id", ondelete="CASCADE", name="fk_workflows_room_id_conversations"
            ),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("rules", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=bool_false),
        sa.Column("steps", _json_type(), nullable=False, server_default=steps_default),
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
    op.create_index("ix_workflows_user_id", "workflows", ["user_id"])
    op.create_index("ix_workflows_room_id", "workflows", ["room_id"])
    op.create_index(
        "uq_workflows_room_default",
        "workflows",
        ["room_id"],
        unique=True,
        postgresql_where=sa.text("is_default IS TRUE"),
        sqlite_where=sa.text("is_default = 1"),
    )

    # ---- management_audit ---------------------------------------------------
    op.create_table(
        "management_audit",
        sa.Column(
            "id",
            sa.Uuid(as_uuid=True),
            primary_key=True,
            server_default=uuid_default,
        ),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_management_audit_user_id_users"),
            nullable=False,
        ),
        sa.Column(
            "actor_bot_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "bots.id", ondelete="SET NULL", name="fk_management_audit_actor_bot_id_bots"
            ),
            nullable=True,
        ),
        sa.Column(
            "conversation_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "conversations.id",
                ondelete="SET NULL",
                name="fk_management_audit_conversation_id_conversations",
            ),
            nullable=True,
        ),
        sa.Column(
            "message_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "messages.id",
                ondelete="SET NULL",
                name="fk_management_audit_message_id_messages",
            ),
            nullable=True,
        ),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("target_type", sa.String(length=16), nullable=False),
        sa.Column("target_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("before", _json_type(), nullable=True),
        sa.Column("after", _json_type(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "target_type IN ('bot', 'room', 'workflow')",
            name="valid_target_type",
        ),
    )
    op.create_index(
        "ix_management_audit_user_created",
        "management_audit",
        ["user_id", "created_at"],
    )
    op.create_index(
        "ix_management_audit_user_action",
        "management_audit",
        ["user_id", "action"],
    )

    # ---- conversations: leader routing & workflow_max_turns -----------------
    op.add_column(
        "conversations",
        sa.Column(
            "workflow_max_turns",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("20"),
        ),
    )
    if is_pg:
        op.drop_constraint("valid_routing_mode", "conversations", type_="check")
        op.create_check_constraint(
            "valid_routing_mode",
            "conversations",
            "routing_mode IN ('round_robin', 'coordinator', 'leader')",
        )
        op.create_check_constraint(
            "valid_workflow_max_turns",
            "conversations",
            "workflow_max_turns >= 1 AND workflow_max_turns <= 50",
        )
    else:
        with op.batch_alter_table("conversations") as batch_op:
            batch_op.drop_constraint("valid_routing_mode", type_="check")
            batch_op.create_check_constraint(
                "valid_routing_mode",
                "routing_mode IN ('round_robin', 'coordinator', 'leader')",
            )
            batch_op.create_check_constraint(
                "valid_workflow_max_turns",
                "workflow_max_turns >= 1 AND workflow_max_turns <= 50",
            )

    # ---- messages: team_role & workflow attribution -------------------------
    op.add_column(
        "messages",
        sa.Column("team_role", sa.String(length=16), nullable=True),
    )
    op.add_column(
        "messages",
        sa.Column("workflow_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.add_column(
        "messages",
        sa.Column("workflow_step_index", sa.Integer(), nullable=True),
    )
    op.add_column(
        "messages",
        sa.Column("workflow_step_title", sa.String(length=120), nullable=True),
    )
    if is_pg:
        op.create_foreign_key(
            "fk_messages_workflow_id_workflows",
            "messages",
            "workflows",
            ["workflow_id"],
            ["id"],
            ondelete="SET NULL",
        )
        op.create_check_constraint(
            "valid_team_role",
            "messages",
            "team_role IS NULL OR team_role IN ('leader_plan', 'member', 'final_answer')",
        )
    else:
        with op.batch_alter_table("messages") as batch_op:
            batch_op.create_foreign_key(
                "fk_messages_workflow_id_workflows",
                "workflows",
                ["workflow_id"],
                ["id"],
                ondelete="SET NULL",
            )
            batch_op.create_check_constraint(
                "valid_team_role",
                "team_role IS NULL OR team_role IN ('leader_plan', 'member', 'final_answer')",
            )

    # ---- Data migration: leader routing for rooms & restore default bots ----
    op.execute(sa.text("UPDATE conversations SET routing_mode = 'leader' WHERE kind = 'room'"))
    op.execute(
        sa.text(
            """
            UPDATE conversations
            SET coordinator_bot_id = (
                SELECT cp.bot_id
                FROM conversation_participants cp
                WHERE cp.conversation_id = conversations.id
                ORDER BY cp.position ASC, cp.created_at ASC
                LIMIT 1
            )
            WHERE kind = 'room'
              AND (
                coordinator_bot_id IS NULL
                OR NOT EXISTS (
                    SELECT 1
                    FROM conversation_participants cp2
                    WHERE cp2.conversation_id = conversations.id
                      AND cp2.bot_id = conversations.coordinator_bot_id
                )
              )
            """
        )
    )
    if is_pg:
        op.execute(
            sa.text(
                """
                INSERT INTO bots (
                    id, user_id, name, description, avatar_icon, system_prompt,
                    temperature, enabled_tools, execution_policy, is_default,
                    created_at, updated_at
                )
                SELECT
                    gen_random_uuid(),
                    u.id,
                    'AnyBot',
                    'Your default general-purpose assistant.',
                    'sparkles',
                    'You are AnyBot, a helpful, concise, and accurate assistant.',
                    0.7,
                    ('{"memory": false, "shell": false, "web_search": false, '
                    || '"mcp_server_ids": [], "delegation": false, '
                    || '"delegation_allowed_bot_ids": []}')::jsonb,
                    'safe_reads_auto',
                    true,
                    now(),
                    now()
                FROM users u
                WHERE NOT EXISTS (
                    SELECT 1 FROM bots b WHERE b.user_id = u.id AND b.is_default IS TRUE
                )
                """
            )
        )
    else:
        op.execute(
            sa.text(
                """
                INSERT INTO bots (
                    id, user_id, name, description, avatar_icon, system_prompt,
                    temperature, enabled_tools, execution_policy, is_default,
                    created_at, updated_at
                )
                SELECT
                    lower(hex(randomblob(16))),
                    u.id,
                    'AnyBot',
                    'Your default general-purpose assistant.',
                    'sparkles',
                    'You are AnyBot, a helpful, concise, and accurate assistant.',
                    0.7,
                    '{"memory": false, "shell": false, "web_search": false, '
                    || '"mcp_server_ids": [], "delegation": false, '
                    || '"delegation_allowed_bot_ids": []}',
                    'safe_reads_auto',
                    1,
                    CURRENT_TIMESTAMP,
                    CURRENT_TIMESTAMP
                FROM users u
                WHERE NOT EXISTS (
                    SELECT 1 FROM bots b WHERE b.user_id = u.id AND b.is_default = 1
                )
                """
            )
        )


def downgrade() -> None:
    is_pg = _is_postgres()

    # Map 'leader' back to 'coordinator' before tightening check constraint.
    op.execute(
        sa.text(
            "UPDATE conversations SET routing_mode = 'coordinator' WHERE routing_mode = 'leader'"
        )
    )

    if is_pg:
        op.drop_constraint("valid_team_role", "messages", type_="check")
        op.drop_constraint("fk_messages_workflow_id_workflows", "messages", type_="foreignkey")
        op.drop_column("messages", "workflow_step_title")
        op.drop_column("messages", "workflow_step_index")
        op.drop_column("messages", "workflow_id")
        op.drop_column("messages", "team_role")

        op.drop_constraint("valid_workflow_max_turns", "conversations", type_="check")
        op.drop_constraint("valid_routing_mode", "conversations", type_="check")
        op.create_check_constraint(
            "valid_routing_mode",
            "conversations",
            "routing_mode IN ('round_robin', 'coordinator')",
        )
        op.drop_column("conversations", "workflow_max_turns")
    else:
        with op.batch_alter_table("messages") as batch_op:
            batch_op.drop_constraint("valid_team_role", type_="check")
            batch_op.drop_constraint("fk_messages_workflow_id_workflows", type_="foreignkey")
            batch_op.drop_column("workflow_step_title")
            batch_op.drop_column("workflow_step_index")
            batch_op.drop_column("workflow_id")
            batch_op.drop_column("team_role")

        with op.batch_alter_table("conversations") as batch_op:
            batch_op.drop_constraint("valid_workflow_max_turns", type_="check")
            batch_op.drop_constraint("valid_routing_mode", type_="check")
            batch_op.create_check_constraint(
                "valid_routing_mode",
                "routing_mode IN ('round_robin', 'coordinator')",
            )
            batch_op.drop_column("workflow_max_turns")

    op.drop_table("management_audit")
    op.drop_table("workflows")
