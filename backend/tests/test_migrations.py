"""Schema and Alembic migration verification (SQLite live + PostgreSQL DDL render)."""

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
