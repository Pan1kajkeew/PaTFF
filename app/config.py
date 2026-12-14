"""Validated application settings."""
from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def parse_admin_ids(raw: str) -> frozenset[int]:
    """Parse comma-separated positive numeric Telegram user IDs."""
    if not raw.strip():
        return frozenset()

    parts = [part.strip() for part in raw.split(",")]
    if any(not part for part in parts):
        raise ValueError("ADMIN_IDS must not contain empty entries.")

    try:
        admin_ids = frozenset(int(value) for value in parts)
    except ValueError as exc:
        message = "ADMIN_IDS must contain comma-separated numeric Telegram user IDs."
        raise ValueError(message) from exc

    if any(admin_id <= 0 for admin_id in admin_ids):
        raise ValueError("ADMIN_IDS values must be positive integers.")

    return admin_ids


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    bot_token: str = Field(min_length=1)
    admin_ids: str = ""
    database_url: str = "sqlite+aiosqlite:///./data/audience_manager.db"
    log_level: str = "INFO"
    discovery_allowed_hosts: str = ""
    discovery_scan_interval_seconds: int = Field(default=21600, ge=300, le=604800)

    @field_validator("admin_ids")
    @classmethod
    def validate_admin_ids(cls, value: str) -> str:
        parse_admin_ids(value)
        return value

    @property
    def discovery_allowed_host_set(self) -> frozenset[str]:
        return frozenset(
            host.strip().lower().rstrip(".")
            for host in self.discovery_allowed_hosts.split(",")
            if host.strip()
        )

    @property
    def admin_id_set(self) -> frozenset[int]:
        return parse_admin_ids(self.admin_ids)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
