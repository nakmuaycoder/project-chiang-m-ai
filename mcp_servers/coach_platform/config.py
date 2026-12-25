"""Configuration and stderr-safe logging for coach_platform MCP server."""

import logging
import os
import sys

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


def _configure_logger() -> logging.Logger:
    """Configure logger writing strictly to stderr so MCP stdio stays clean."""
    log = logging.getLogger("coach_platform")
    if not log.handlers:
        handler = logging.StreamHandler(sys.stderr)
        formatter = logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
        )
        handler.setFormatter(formatter)
        log.addHandler(handler)
        log.setLevel(logging.INFO)
        log.propagate = False
    return log


logger = _configure_logger()


class Settings(BaseSettings):
    """Application settings loaded from environment variables / .env."""

    TP_AUTH_COOKIE: SecretStr | None = None
    TRAININGPEAKS_COOKIE: SecretStr | None = None
    KOMOOT_EMAIL: SecretStr | None = None
    KOMOOT_PASSWORD: SecretStr | None = None
    API_TIMEOUT: int = 15
    COACH_PLATFORM: str = "trainingpeaks"
    CACHE_DB_PATH: str = "data/coach_cache.sqlite"
    BASE_RICE_MEAL: int = 120
    BASE_OATS: int = 60
    HISTORICAL_DATA_DIR: str = "."
    WELLNESS_HISTORY_DAYS: int = 30

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    def get_tp_cookie(self) -> str | None:
        """Resolve the TrainingPeaks auth cookie with fallbacks."""
        if self.TP_AUTH_COOKIE and self.TP_AUTH_COOKIE.get_secret_value():
            return self.TP_AUTH_COOKIE.get_secret_value()
        if self.TRAININGPEAKS_COOKIE and self.TRAININGPEAKS_COOKIE.get_secret_value():
            return self.TRAININGPEAKS_COOKIE.get_secret_value()
        return (
            os.getenv("TP_AUTH_COOKIE")
            or os.getenv("TRAININGPEAKS_COOKIE")
            or os.getenv("TP_COOKIE")
            or None
        )

    def get_komoot_credentials(self) -> tuple[str | None, str | None]:
        """Resolve optional Komoot email and password credentials."""
        email = (
            self.KOMOOT_EMAIL.get_secret_value()
            if self.KOMOOT_EMAIL and self.KOMOOT_EMAIL.get_secret_value()
            else os.getenv("KOMOOT_EMAIL")
        )
        password = (
            self.KOMOOT_PASSWORD.get_secret_value()
            if self.KOMOOT_PASSWORD and self.KOMOOT_PASSWORD.get_secret_value()
            else os.getenv("KOMOOT_PASSWORD")
        )
        return (email or None, password or None)


settings = Settings()
