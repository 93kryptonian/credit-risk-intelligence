"""Settings read from environment variables (prefix ``CRI_``)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PLACEHOLDER_SECRETS = {"", "change-me", "changeme", "dev-secret-change-me"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CRI_", env_file=None, extra="ignore")

    env: str = "development"  # development | test | production
    database_url: str = "postgresql+psycopg://cri:cri@localhost:5432/cri"
    #: Directory that holds model bundles; model_versions.bundle_path is relative to it.
    bundle_dir: Path = Path("./bundles")
    jwt_secret: str = "dev-secret-change-me"
    access_token_minutes: int = Field(default=60, ge=5, le=24 * 60)
    log_level: str = "INFO"
    cors_origins: List[str] = ["http://localhost:5173"]
    reason_code_limit: int = Field(default=4, ge=1, le=8)

    def check_secrets(self) -> None:
        """Refuse to start outside development with a placeholder secret."""
        if self.env not in ("development", "test") and (
            self.jwt_secret in PLACEHOLDER_SECRETS or len(self.jwt_secret) < 32
        ):
            raise RuntimeError("CRI_JWT_SECRET must be set to a random value of at least 32 characters")


@lru_cache
def get_settings() -> Settings:
    return Settings()
