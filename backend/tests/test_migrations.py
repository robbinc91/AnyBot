"""Schema and Alembic migration verification (SQLite live + PostgreSQL DDL render)."""

import json
import re
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect

from alembic import command

EXPECTED_M1_TABLES = {
    "users",
    "refresh_tokens",
    "app_settings",
    "llm_providers",
    "bots",
    "conversations",
    "messages",
    "files",
}
EXPECTED_M2_TABLES = {
    "memories",
    "tool_approvals",
    "routines",
    "routine_runs",
    "mcp_servers",
}
EXPECTED_M4_TABLES = {
    "conversation_participants",
    "bot_delegations",
}
EXPECTED_M5_TABLES = {
    "workflows",
    "management_audit",
}
EXPECTED_TABLES = EXPECTED_M1_TABLES | EXPECTED_M2_TABLES | EXPECTED_M4_TABLES | EXPECTED_M5_TABLES


def _alembic_config(db_url: str) -> Config:
    backend_dir = Path(__file__).resolve().parent.parent
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def test_alembic_upgrade_and_downgrade_sqlite(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "alembic_test.db"
    sync_url = f"sqlite:///{db_path}"
    async_url = f"sqlite+aiosqlite:///{db_path}"

    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "database_url", async_url)

    cfg = _alembic_config(async_url)
    command.upgrade(cfg, "head")

    engine = create_engine(sync_url)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    assert EXPECTED_TABLES.issubset(tables)

    # Verify default settings were seeded.
    with engine.connect() as conn:
        rows = dict(conn.exec_driver_sql("SELECT key, value FROM app_settings").fetchall())
    assert rows["allow_registration"] == "false"
    assert rows["allow_user_local_providers"] == "false"
    assert int(rows["max_upload_bytes"]) == 26214400
    assert json.loads(rows["web_search_backend"]) == "searxng"
    assert float(rows["sandbox_cpu_limit"]) == 1.0
    assert int(rows["sandbox_memory_mb"]) == 512
    assert int(rows["sandbox_timeout_seconds"]) == 60
    assert int(rows["memory_injection_budget"]) == 4000
    assert int(rows["approval_timeout_seconds"]) == 300

    # Verify partial unique index exists on bots.
    bot_indexes = {idx["name"] for idx in inspector.get_indexes("bots")}
    assert "uq_bots_user_default" in bot_indexes
    mcp_cols = {c["name"] for c in inspector.get_columns("mcp_servers")}
    assert {"has_headers", "has_env", "health_status"}.issubset(mcp_cols)
    conv_cols = {c["name"] for c in inspector.get_columns("conversations")}
    assert {
        "room_instructions",
        "routing_mode",
        "coordinator_bot_id",
        "max_bot_turns",
    }.issubset(conv_cols)
    assert "workflow_max_turns" in conv_cols
    msg_cols = {c["name"] for c in inspector.get_columns("messages")}
    assert {
        "sender_bot_id",
        "sender_bot_name",
        "team_role",
        "workflow_id",
        "workflow_step_index",
        "workflow_step_title",
    }.issubset(msg_cols)
    wf_indexes = {idx["name"] for idx in inspector.get_indexes("workflows")}
    assert "uq_workflows_room_default" in wf_indexes
    app_cols = {c["name"] for c in inspector.get_columns("tool_approvals")}
    assert {"bot_id", "bot_name"}.issubset(app_cols)

    # Verify downgrade removes all M1 tables cleanly.
    command.downgrade(cfg, "base")
    inspector = inspect(engine)
    remaining = set(inspector.get_table_names())
    assert EXPECTED_TABLES.isdisjoint(remaining)
    engine.dispose()


def test_alembic_postgres_sql_offline_render(capsys, monkeypatch):
    from app.core.config import get_settings

    pg_url = "postgresql+asyncpg://anybot:ci@localhost:5432/anybot"
    settings = get_settings()
    monkeypatch.setattr(settings, "database_url", pg_url)

    cfg = _alembic_config(pg_url)
    command.upgrade(cfg, "head", sql=True)
    sql = capsys.readouterr().out

    assert "CREATE EXTENSION IF NOT EXISTS citext" in sql
    assert "CREATE EXTENSION IF NOT EXISTS pgcrypto" in sql
    assert "CREATE EXTENSION IF NOT EXISTS vector" in sql
    assert (
        "TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', coalesce(content, ''))) STORED" in sql
    )
    assert "USING gin (content_tsv)" in sql
    for table in EXPECTED_TABLES:
        assert f"CREATE TABLE {table}" in sql
    assert "CITEXT" in sql
    assert "JSONB" in sql
    assert "gen_random_uuid()" in sql
    assert "CREATE UNIQUE INDEX uq_bots_user_default" in sql
    assert "WHERE is_default IS TRUE" in sql
    assert "ON CONFLICT (key) DO NOTHING" in sql

    # BUG-001 regression: JSONB server_default must not corrupt :false into NULL bind params.
    expected_tools_default = (
        "enabled_tools JSONB DEFAULT "
        '\'{"memory": false, "shell": false, "web_search": false, "mcp_server_ids": []}\''
        "::jsonb NOT NULL"
    )
    assert expected_tools_default in sql
    for line in sql.splitlines():
        if "DEFAULT" in line:
            assert '"NULL' not in line, f"Corrupt DEFAULT: {line}"
            for default_literal in re.findall(r"DEFAULT '([^']*)'", line):
                assert "NULL" not in default_literal, f"Corrupt DEFAULT literal: {line}"
    json_defaults = re.findall(r"JSONB DEFAULT '([^']*)'", sql)
    assert len(json_defaults) >= 3
    for raw_json in json_defaults:
        json.loads(raw_json)

    # CheckConstraint naming convention regression: no double-prefixed ck_<table>_ck_<table>_ names.
    assert not re.search(r"ck_[a-z_]+_ck_", sql)
    for expected_ck in (
        "ck_users_valid_role",
        "ck_llm_providers_valid_type",
        "ck_bots_valid_execution_policy",
        "ck_messages_valid_role",
        "ck_messages_valid_status",
        "ck_files_valid_kind",
        "ck_files_valid_source",
        "ck_memories_valid_scope",
        "ck_memories_valid_source",
        "ck_memories_scope_bot_consistency",
        "ck_tool_approvals_valid_status",
        "ck_routines_valid_schedule_type",
        "ck_routines_valid_delivery",
        "ck_routine_runs_valid_trigger",
        "ck_routine_runs_valid_status",
        "ck_mcp_servers_valid_transport",
        "ck_mcp_servers_valid_health_status",
        "ck_conversations_valid_routing_mode",
        "ck_conversations_valid_max_bot_turns",
        "ck_bot_delegations_valid_depth",
        "ck_bot_delegations_valid_mode",
        "ck_bot_delegations_valid_status",
        "ck_conversations_valid_workflow_max_turns",
        "ck_messages_valid_team_role",
        "ck_management_audit_valid_target_type",
    ):
        assert expected_ck in sql

    # Verify ORM metadata compiles clean PostgreSQL CREATE TABLE DDL for bots too.
    from sqlalchemy.dialects import postgresql
    from sqlalchemy.schema import CreateTable

    from app.db.models import Bot

    bot_ddl = str(CreateTable(Bot.__table__).compile(dialect=postgresql.dialect()))
    assert (
        "fk_memories_bot_id_bots FOREIGN KEY(bot_id) REFERENCES bots (id) ON DELETE CASCADE" in sql
    )
    assert '"memory": false' in bot_ddl
    assert '"NULL' not in bot_ddl
    for default_literal in re.findall(r"DEFAULT '([^']*)'", bot_ddl):
        assert "NULL" not in default_literal


def test_alembic_postgres_0004_downgrade_constraint_names_match_upgrade(capsys, monkeypatch):
    """BUG-M4-01 regression: PG downgrade of 0004 drops the constraints 0004 created."""
    from app.core.config import get_settings

    pg_url = "postgresql+asyncpg://anybot:ci@localhost:5432/anybot"
    settings = get_settings()
    monkeypatch.setattr(settings, "database_url", pg_url)
    cfg = _alembic_config(pg_url)

    command.upgrade(cfg, "0003_m2_routines_mcp_align:0004_m4_multibot", sql=True)
    up_sql = capsys.readouterr().out
    command.downgrade(cfg, "0004_m4_multibot:0003_m2_routines_mcp_align", sql=True)
    down_sql = capsys.readouterr().out

    added = set(re.findall(r"ALTER TABLE (\w+) ADD CONSTRAINT (\w+)", up_sql))
    dropped = set(re.findall(r"ALTER TABLE (\w+) DROP CONSTRAINT (\w+)", down_sql))
    assert ("conversations", "ck_conversations_valid_max_bot_turns") in added
    assert ("conversations", "ck_conversations_valid_routing_mode") in added
    assert dropped == added, f"dropped={sorted(dropped)} added={sorted(added)}"
    assert "ck_conversations_ck_" not in down_sql
    assert not re.search(r"ck_[a-z_]+_ck_", down_sql)


def test_alembic_postgres_0005_downgrade_constraint_names_match_upgrade(capsys, monkeypatch):
    """M5 regression: PG downgrade of 0005 drops the exact constraint names 0005 created."""
    from app.core.config import get_settings

    pg_url = "postgresql+asyncpg://anybot:ci@localhost:5432/anybot"
    settings = get_settings()
    monkeypatch.setattr(settings, "database_url", pg_url)
    cfg = _alembic_config(pg_url)

    command.upgrade(cfg, "0004_m4_multibot:0005_m5_teams_workflows", sql=True)
    up_sql = capsys.readouterr().out
    command.downgrade(cfg, "0005_m5_teams_workflows:0004_m4_multibot", sql=True)
    down_sql = capsys.readouterr().out

    assert not re.search(r"ck_[a-z_]+_ck_", up_sql)
    assert not re.search(r"ck_[a-z_]+_ck_", down_sql)
    assert "ck_conversations_valid_workflow_max_turns" in up_sql
    assert "ck_messages_valid_team_role" in up_sql
    assert "ck_management_audit_valid_target_type" in up_sql
    assert "DROP CONSTRAINT ck_conversations_valid_workflow_max_turns" in down_sql
    assert "DROP CONSTRAINT ck_messages_valid_team_role" in down_sql
    assert "DROP CONSTRAINT ck_conversations_valid_routing_mode" in down_sql
    assert (
        "UPDATE conversations SET routing_mode = 'coordinator' WHERE routing_mode = 'leader'"
        in down_sql
    )


def test_alembic_0005_data_migration_restores_default_bot_and_leader(tmp_path: Path, monkeypatch):
    """0005 restores missing default bot, migrates rooms to leader, and downgrades cleanly."""
    import uuid

    db_path = tmp_path / "m5_data_mig.db"
    sync_url = f"sqlite:///{db_path}"
    async_url = f"sqlite+aiosqlite:///{db_path}"

    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "database_url", async_url)
    cfg = _alembic_config(async_url)

    command.upgrade(cfg, "0004_m4_multibot")
    engine = create_engine(sync_url)
    ua = uuid.uuid4().hex
    ub = uuid.uuid4().hex
    bot_a_def = uuid.uuid4().hex
    bot_b_1 = uuid.uuid4().hex
    bot_b_2 = uuid.uuid4().hex
    room_b = uuid.uuid4().hex

    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO users (id, email, username, password_hash, role) "
            "VALUES (?, 'ua@t.com', 'ua', 'h', 'user')",
            (ua,),
        )
        conn.exec_driver_sql(
            "INSERT INTO users (id, email, username, password_hash, role) "
            "VALUES (?, 'ub@t.com', 'ub', 'h', 'user')",
            (ub,),
        )
        conn.exec_driver_sql(
            "INSERT INTO bots (id, user_id, name, is_default) VALUES (?, ?, 'MyDefault', 1)",
            (bot_a_def, ua),
        )
        conn.exec_driver_sql(
            "INSERT INTO bots (id, user_id, name, is_default) VALUES (?, ?, 'FirstBot', 0)",
            (bot_b_1, ub),
        )
        conn.exec_driver_sql(
            "INSERT INTO bots (id, user_id, name, is_default) VALUES (?, ?, 'SecondBot', 0)",
            (bot_b_2, ub),
        )
        conn.exec_driver_sql(
            "INSERT INTO conversations (id, user_id, title, kind, routing_mode, "
            "coordinator_bot_id) "
            "VALUES (?, ?, 'Legacy Room', 'room', 'round_robin', NULL)",
            (room_b, ub),
        )
        conn.exec_driver_sql(
            "INSERT INTO conversation_participants (id, conversation_id, bot_id, position) "
            "VALUES (?, ?, ?, 0)",
            (uuid.uuid4().hex, room_b, bot_b_1),
        )
        conn.exec_driver_sql(
            "INSERT INTO conversation_participants (id, conversation_id, bot_id, position) "
            "VALUES (?, ?, ?, 1)",
            (uuid.uuid4().hex, room_b, bot_b_2),
        )

    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        ua_defs = conn.exec_driver_sql(
            "SELECT name FROM bots WHERE user_id = ? AND is_default = 1", (ua,)
        ).fetchall()
        ub_defs = conn.exec_driver_sql(
            "SELECT name FROM bots WHERE user_id = ? AND is_default = 1", (ub,)
        ).fetchall()
        assert ua_defs == [("MyDefault",)]
        assert ub_defs == [("AnyBot",)]
        room_row = conn.exec_driver_sql(
            "SELECT routing_mode, coordinator_bot_id, workflow_max_turns "
            "FROM conversations WHERE id = ?",
            (room_b,),
        ).fetchone()
        assert room_row == ("leader", bot_b_1, 20)

    command.downgrade(cfg, "0004_m4_multibot")
    with engine.connect() as conn:
        mode = conn.exec_driver_sql(
            "SELECT routing_mode FROM conversations WHERE id = ?", (room_b,)
        ).scalar_one()
        assert mode == "coordinator"

    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        mode2 = conn.exec_driver_sql(
            "SELECT routing_mode FROM conversations WHERE id = ?", (room_b,)
        ).scalar_one()
        assert mode2 == "leader"
    engine.dispose()
