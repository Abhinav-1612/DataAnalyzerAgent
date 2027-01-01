"""Application configuration loaded from the environment or a local .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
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
    gallery_projection_mb: int = Field(default=512, gt=0)
    workflow_query_timeout_seconds: float = Field(default=15.0, gt=0, le=120)
    database_url: str = "sqlite:///./insightforge.db"
    max_upload_size_mb: int = Field(default=50, gt=0)
    frontend_origin: str = "http://localhost:5173"
    storage_dir: Path = Path("storage")
    auth_jwt_secret: SecretStr = SecretStr("")
    auth_session_minutes: int = Field(default=120, ge=5, le=1440)
    auth_cookie_secure: bool = False
    auth_allow_registration: bool = True
    expose_shared_provider_usage: bool = False
    max_ingest_rows: int = Field(default=250_000, ge=1)
    max_ingest_columns: int = Field(default=200, ge=1)
    max_ingest_cells: int = Field(default=5_000_000, ge=1)
    max_xlsx_expanded_mb: int = Field(default=200, ge=1)

    @field_validator("auth_jwt_secret")
    @classmethod
    def validate_signing_secret(cls, value: SecretStr) -> SecretStr:
        secret = value.get_secret_value()
        if secret and len(secret.encode("utf-8")) < 32:
            raise ValueError("AUTH_JWT_SECRET must be at least 32 bytes.")
        return value

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        hide_input_in_errors=True,
    )

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.frontend_origin.split(",") if origin.strip().startswith(("http://", "https://"))]

    @property
    def max_upload_size_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
