"""Application settings loaded from environment variables."""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Typed runtime configuration for the RepoAnalytics backend."""

    model_config = SettingsConfigDict(
        env_file=(str(PROJECT_ROOT / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "RepoAnalytics"
    app_env: str = "development"
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    database_url: str = f"sqlite:///{PROJECT_ROOT / 'data' / 'repo_analytics.db'}"
    data_dir: Path = PROJECT_ROOT / "data"
    repos_cache_dir: Path = PROJECT_ROOT / "data" / "repos"

    github_token: SecretStr | None = None
    github_api_timeout_seconds: int = 20
    github_max_pages_per_sync: int = 10
    api_access_key: SecretStr | None = None

    @property
    def cors_origin_list(self) -> list[str]:
        """Return parsed list of allowed CORS origins."""
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def ensure_directories(self) -> None:
        """Create local storage directories if they do not exist."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.repos_cache_dir.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    settings = Settings()
    settings.ensure_directories()
    return settings
