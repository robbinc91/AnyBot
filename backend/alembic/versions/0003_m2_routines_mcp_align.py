"""Align mcp_servers with frontend contract: has_headers, has_env, health_status.

Revision ID: 0003_m2_routines_mcp_align
Revises: 0002_m2_agentic_schema
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003_m2_routines_mcp_align"
down_revision: str | None = "0002_m2_agentic_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    bool_false = sa.text("false") if _is_postgres() else sa.text("0")

    op.add_column(
        "mcp_servers",
        sa.Column("has_headers", sa.Boolean(), nullable=False, server_default=bool_false),
    )
    op.add_column(
        "mcp_servers",
        sa.Column("has_env", sa.Boolean(), nullable=False, server_default=bool_false),
    )
    op.add_column(
        "mcp_servers",
        sa.Column(
            "health_status",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'unknown'"),
        ),
    )
    if _is_postgres():
        op.create_check_constraint(
            "valid_health_status",
            "mcp_servers",
            "health_status IN ('unknown', 'healthy', 'unhealthy', 'degraded', 'error')",
        )
    else:
        with op.batch_alter_table("mcp_servers") as batch_op:
            batch_op.create_check_constraint(
                "valid_health_status",
                "health_status IN ('unknown', 'healthy', 'unhealthy', 'degraded', 'error')",
            )


def downgrade() -> None:
    if _is_postgres():
        op.drop_constraint("ck_mcp_servers_valid_health_status", "mcp_servers", type_="check")
        op.drop_column("mcp_servers", "health_status")
        op.drop_column("mcp_servers", "has_env")
        op.drop_column("mcp_servers", "has_headers")
    else:
        with op.batch_alter_table("mcp_servers") as batch_op:
            batch_op.drop_constraint("valid_health_status", type_="check")
            batch_op.drop_column("health_status")
            batch_op.drop_column("has_env")
            batch_op.drop_column("has_headers")
