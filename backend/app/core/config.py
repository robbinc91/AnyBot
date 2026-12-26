"""Application settings loaded from environment variables (see .env.example)."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app import __version__


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "AnyBot"
    app_version: str = __version__

    database_url: str = "postgresql+asyncpg://anybot:change-me@localhost:5432/anybot"
    redis_url: str = "redis://localhost:6379/0"
    health_check_timeout_seconds: float = Field(default=3.0, gt=0)

    # Comma-separated list of allowed origins for dev servers and native clients.
    cors_origins: str = ""

    uploads_dir: str = "/data/uploads"
    workspaces_dir: str = "/data/workspaces"
    max_upload_bytes: int = 26214400

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
