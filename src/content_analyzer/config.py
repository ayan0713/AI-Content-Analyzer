"""Settings, read from environment variables (and a local .env in development)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "dev"
    log_level: str = "INFO"
    database_url: str = "postgresql+psycopg://app:change-me@localhost:5432/content"
    # Run the Procrastinate worker inside the API process (ADR-001). Off for tests and CLIs.
    run_worker: bool = False
    worker_concurrency: int = 2

    @property
    def libpq_url(self) -> str:
        """The same URL without SQLAlchemy's driver suffix, for psycopg/Procrastinate."""
        return self.database_url.replace("postgresql+psycopg://", "postgresql://", 1)


@lru_cache
def get_settings() -> Settings:
    return Settings()
