"""SQLAlchemy declarative base and cross-dialect column types."""

import json
from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, MetaData, String, Text, TypeDecorator, func
from sqlalchemy.dialects.postgresql import CITEXT, JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import UserDefinedType

# Consistent naming convention so Alembic autogenerate produces deterministic names.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class CIText(TypeDecorator[str]):
    """PostgreSQL CITEXT with case-insensitive COLLATE NOCASE fallback on SQLite."""

    impl = String(320)
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(CITEXT())
        return dialect.type_descriptor(String(320, collation="NOCASE"))


class _PGVector(UserDefinedType):
    """Raw PostgreSQL pgvector column type."""

    cache_ok = True

    def __init__(self, dim: int | None = None) -> None:
        self.dim = dim

    def get_col_spec(self, **kw) -> str:  # noqa: ARG002
        return f"vector({self.dim})" if self.dim is not None else "vector"


class VectorType(TypeDecorator[list[float] | None]):
    """pgvector on PostgreSQL; JSON-encoded float array stored as TEXT on SQLite."""

    impl = Text
    cache_ok = True

    def __init__(self, dim: int | None = None) -> None:
        super().__init__()
        self.dim = dim

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(_PGVector(self.dim))
        return dialect.type_descriptor(Text())

    def process_bind_param(self, value: list[float] | None, dialect):
        if value is None:
            return None
        if dialect.name == "postgresql":
            return "[" + ",".join(str(float(x)) for x in value) + "]"
        return json.dumps([float(x) for x in value])

    def process_result_value(self, value, dialect):  # noqa: ARG002
        if value is None:
            return None
        if isinstance(value, list):
            return [float(x) for x in value]
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return None
            try:
                parsed = json.loads(raw)
                return [float(x) for x in parsed] if isinstance(parsed, list) else None
            except ValueError:
                return None
        return None


class TSVectorType(TypeDecorator[str | None]):
    """PostgreSQL TSVECTOR with nullable TEXT fallback on SQLite."""

    impl = Text
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(TSVECTOR())
        return dialect.type_descriptor(Text())


# JSONB on PostgreSQL, plain JSON on SQLite (for standalone tests).
JSONType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(UTC)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
        server_default=func.now(),
        nullable=False,
    )
