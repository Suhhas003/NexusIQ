"""Application settings loaded from environment variables (see ../.env.example)."""

from functools import lru_cache

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEV_SECRET = "dev-only-insecure-secret-change-me-0123456789"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "NexusIQ API"
    app_version: str = "0.1.0"
    environment: str = Field(default="development", description="development | test | production")

    # PostgreSQL in CI/deployment, e.g. postgresql+psycopg://user:pass@host:5432/nexusiq
    # SQLite is accepted for local development only.
    database_url: str = "sqlite:///./nexusiq_dev.db"
    # Separate database used only by pytest (tables are wiped between tests).
    test_database_url: str | None = None

    jwt_secret: str = _DEV_SECRET
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60

    cors_origins: str = "http://localhost:3000"

    max_upload_mb: int = 20

    @field_validator("database_url", "test_database_url")
    @classmethod
    def _psycopg_driver(cls, v: str | None) -> str | None:
        """Hosted PostgreSQL (Neon, Render, Supabase) hands out ``postgres://`` or ``postgresql://`` URLs; the app
        uses the psycopg 3 driver, so name it explicitly."""
        if v is None:
            return v
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix):]
        return v

    @model_validator(mode="after")
    def _forbid_default_secret_in_production(self) -> "Settings":
        if self.environment == "production" and self.jwt_secret == _DEV_SECRET:
            raise ValueError("JWT_SECRET must be set to a strong secret in production")
        if self.environment == "production" and self.database_url.startswith("sqlite"):
            raise ValueError("SQLite is not allowed in production; set DATABASE_URL to PostgreSQL")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
