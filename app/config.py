"""Settings read from the environment."""

import logging

from pydantic import model_validator
from pydantic_settings import BaseSettings

logger = logging.getLogger("app.config")

IN_MEMORY_URL = "sqlite://"


class Settings(BaseSettings):
    """Application settings. DATABASE_URL is read from the environment."""

    database_url: str = IN_MEMORY_URL

    @model_validator(mode="after")
    def warn_when_using_fallback(self) -> "Settings":
        if "database_url" not in self.model_fields_set:
            logger.warning(
                "DATABASE_URL is not set; using the in-memory SQLite fallback. "
                "Data will be lost when the app stops."
            )
        return self


def get_settings() -> Settings:
    """Return fresh settings on every call (not cached)."""
    return Settings()
