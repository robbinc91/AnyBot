"""Schema and Alembic migration verification (SQLite live + PostgreSQL DDL render)."""

import json
import re
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect

from alembic import command

EXPECTED_TABLES = {
    "users",
    "refresh_tokens",
    "app_settings",
    "llm_providers",
    "bots",
    "conversations",
    "messages",
    "files",
}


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

    # Verify partial unique index exists on bots.
    bot_indexes = {idx["name"] for idx in inspector.get_indexes("bots")}
    assert "uq_bots_user_default" in bot_indexes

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
    ):
        assert expected_ck in sql

    # Verify ORM metadata compiles clean PostgreSQL CREATE TABLE DDL for bots too.
    from sqlalchemy.dialects import postgresql
    from sqlalchemy.schema import CreateTable

    from app.db.models import Bot

    bot_ddl = str(CreateTable(Bot.__table__).compile(dialect=postgresql.dialect()))
    assert '"memory": false' in bot_ddl
    assert '"NULL' not in bot_ddl
    for default_literal in re.findall(r"DEFAULT '([^']*)'", bot_ddl):
        assert "NULL" not in default_literal
