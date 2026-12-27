"""Application settings loaded from environment variables (see .env.example)."""

import ipaddress
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app import __version__

_PLACEHOLDER_PREFIXES = ("change-me", "replace-me", "your-")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "AnyBot"
    app_version: str = __version__

    # Public URL clients use to reach the server.
    public_url: str = "http://localhost:8080"

    database_url: str = "postgresql+asyncpg://anybot:change-me@localhost:5432/anybot"
    redis_url: str = "redis://localhost:6379/0"
    health_check_timeout_seconds: float = Field(default=3.0, gt=0)

    # Comma-separated list of allowed origins for dev servers and native clients.
    cors_origins: str = ""

    # Security & tokens
    jwt_secret: str = ""
    master_encryption_key: str = ""
    access_token_ttl_minutes: int = Field(default=15, gt=0)
    refresh_token_ttl_days: int = Field(default=30, gt=0)
    refresh_cookie_name: str = "anybot_refresh_token"
    # None = auto-derive from PUBLIC_URL scheme (True when https://).
    refresh_cookie_secure: bool | None = None

    # Rate limiting (architecture §13: 10 requests/min per IP on auth endpoints).
    auth_rate_limit_attempts: int = Field(default=10, gt=0)
    auth_rate_limit_window_seconds: int = Field(default=60, gt=0)
    # Comma-separated IPs or CIDRs allowed to supply X-Real-IP (Nginx / Docker bridge).
    trusted_proxy_ips: str = "127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"

    # Optional first-admin seed (used at startup only when zero users exist).
    admin_email: str = ""
    admin_username: str = ""
    admin_password: str = ""

    # Files
    uploads_dir: str = "/data/uploads"
    workspaces_dir: str = "/data/workspaces"
    max_upload_bytes: int = Field(default=26214400, gt=0)

    # LLM providers
    provider_timeout_seconds: float = Field(default=20.0, gt=0)
    provider_models_cache_ttl_seconds: int = Field(default=60, ge=0)

    # Milestone 2: Agent runtime & tool loop
    max_tool_iterations: int = Field(default=10, ge=1, le=50)
    memory_injection_budget: int = Field(default=4000, ge=0, le=64000)
    memory_injection_max_items: int = Field(default=15, ge=0, le=100)
    sandbox_shared_gid: int = 10001
    approval_timeout_seconds: int = Field(default=300, ge=10, le=3600)

    # Milestone 2: Sandboxed shell & file execution
    sandbox_mode: str = "docker"  # "docker" | "mock"
    docker_host: str = ""
    sandbox_image: str = "anybot-sandbox:latest"
    sandbox_workspaces_volume: str = "anybot_workspaces"
    sandbox_tmpfs_size: str = "128m"
    sandbox_cpu_limit: float = Field(default=1.0, gt=0)
    sandbox_memory_mb: int = Field(default=512, ge=64, le=16384)
    sandbox_pids_limit: int = Field(default=128, ge=16, le=4096)
    sandbox_timeout_seconds: int = Field(default=60, ge=1, le=600)
    shell_output_truncate_bytes: int = Field(default=20480, ge=1024)

    # Milestone 2: Web search & fetch
    search_provider: str = "searxng"
    searxng_url: str = "http://searxng:8080"
    brave_api_key: str = ""
    tavily_api_key: str = ""
    serper_api_key: str = ""
    web_fetch_timeout_seconds: float = Field(default=15.0, gt=0)
    web_fetch_max_bytes: int = Field(default=2_000_000, ge=1024)
    web_fetch_max_output_chars: int = Field(default=50_000, ge=1000)

    # Milestone 2: Scheduled routines & MCP
    scheduler_enabled: bool = True
    scheduler_poll_seconds: float = Field(default=30.0, gt=0)
    mcp_timeout_seconds: float = Field(default=20.0, gt=0)
    mcp_allow_private_urls: bool = False

    # Milestone 4: Multi-bot collaboration & delegation
    delegation_max_depth: int = Field(default=3, ge=1, le=20)
    delegation_timeout_seconds: float = Field(default=120.0, gt=0, le=600)

    # Milestone 5: Default bot management & team workflows
    default_bot_max_creates_per_run: int = Field(default=5, ge=1, le=50)
    default_bot_max_bots: int = Field(default=50, ge=1, le=500)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def use_secure_cookie(self) -> bool:
        if self.refresh_cookie_secure is not None:
            return self.refresh_cookie_secure
        return self.public_url.strip().lower().startswith("https://")

    @property
    def trusted_proxy_networks(
        self,
    ) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
        networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
        for raw in self.trusted_proxy_ips.split(","):
            entry = raw.strip()
            if not entry:
                continue
            try:
                networks.append(ipaddress.ip_network(entry, strict=False))
            except ValueError:
                continue
        return networks

    @property
    def has_admin_seed(self) -> bool:
        return bool(
            self.admin_email.strip() and self.admin_username.strip() and self.admin_password
        )


def is_placeholder_secret(value: str) -> bool:
    stripped = value.strip().lower()
    return not stripped or stripped.startswith(_PLACEHOLDER_PREFIXES)


def validate_security_settings(settings: Settings) -> None:
    """Fail fast when JWT_SECRET or MASTER_ENCRYPTION_KEY is missing or invalid."""
    from app.core.crypto import parse_master_key

    if is_placeholder_secret(settings.jwt_secret) or len(settings.jwt_secret.encode("utf-8")) < 16:
        raise RuntimeError(
            "JWT_SECRET must be set to a non-placeholder secret of at least 16 bytes."
        )
    if is_placeholder_secret(settings.master_encryption_key):
        raise RuntimeError("MASTER_ENCRYPTION_KEY must be set to a base64-encoded 32-byte key.")
    try:
        parse_master_key(settings.master_encryption_key)
    except ValueError as exc:
        raise RuntimeError(f"MASTER_ENCRYPTION_KEY is invalid: {exc}") from exc


@lru_cache
def get_settings() -> Settings:
    return Settings()
