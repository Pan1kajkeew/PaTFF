"""Validated application settings."""
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def parse_admin_ids(raw: str) -> frozenset[int]:
    """Parse comma-separated numeric Telegram user IDs."""
    values = (part.strip() for part in raw.split(","))
    return frozenset(int(value) for value in values if value)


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

    @property
    def admin_id_set(self) -> frozenset[int]:
        return parse_admin_ids(self.admin_ids)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
