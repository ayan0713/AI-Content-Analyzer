"""Settings, read from environment variables (and a local .env in development)."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "dev"
    log_level: str = "INFO"
    database_url: str = "postgresql+psycopg://app:change-me@localhost:5432/content"
    # Run the Procrastinate worker inside the API process (ADR-001). Off for tests and CLIs.
    run_worker: bool = False
    worker_concurrency: int = 2
    # Built web inbox (npm run build in web/). Served at / when it exists; private per ADR-006.
    web_dist_dir: Path = Path("web/dist")
    # Phone saves appended by the iOS Shortcut via iCloud Drive (ADR-007). Unset = not imported.
    inbox_file: Path | None = None

    # LLM (ADR-003). No key = the analysis stage is skipped and items wait for a backfill.
    anthropic_api_key: str | None = None
    llm_model_triage: str = "claude-haiku-5-5"
    llm_model_synthesis: str = "claude-sonnet-5-5"
    llm_daily_budget_usd: float = 0.50
    # USD per million tokens for the triage model (Haiku 5.5, prompts up to 100K tokens).
    llm_triage_input_price: float = 0.10
    llm_triage_output_price: float = 0.50
    # What "relevant" means when ranking saves. Override with OWNER_GOALS.
    owner_goals: str = (
        "Land a 2027 internship as a forward-deployed engineer (FDE) or AI engineer, "
        "and grow into an AI engineer. Quant finance content is not a goal."
    )

    @property
    def libpq_url(self) -> str:
        """The same URL without SQLAlchemy's driver suffix, for psycopg/Procrastinate."""
        return self.database_url.replace("postgresql+psycopg://", "postgresql://", 1)


@lru_cache
def get_settings() -> Settings:
    return Settings()
