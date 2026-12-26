"""Application configuration loaded from the environment or a local .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    application_name: str = "InsightForge AI"
    groq_api_key: SecretStr = SecretStr("")
    groq_model: str = Field(default="openai/gpt-oss-120b", min_length=1)
    groq_fallback_model: str = "openai/gpt-oss-20b"
    groq_fallback_enabled: bool = True
    groq_temperature: float = Field(default=0.2, ge=0.0, le=1.0)
    groq_timeout_seconds: float = Field(default=15.0, gt=0, le=60)
    groq_max_output_tokens: int = Field(default=1024, ge=128, le=16384)
    groq_max_prompt_chars: int = Field(default=9000, ge=2000, le=40000)
    groq_history_turns: int = Field(default=4, ge=0, le=12)
    groq_max_retries: int = Field(default=2, ge=0, le=4)
    groq_max_retry_delay_seconds: float = Field(default=3.0, ge=0, le=15)
    workflow_max_analysis_rows: int = Field(default=1_000_000, gt=0)
    workflow_query_timeout_seconds: float = Field(default=15.0, gt=0, le=120)
    database_url: str = "sqlite:///./insightforge.db"
    max_upload_size_mb: int = Field(default=50, gt=0)
    frontend_origin: str = "http://localhost:5173"
    storage_dir: Path = Path("storage")

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.frontend_origin.split(",") if origin.strip()]

    @property
    def max_upload_size_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
