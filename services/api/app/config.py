from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    database_url: str = "postgresql+psycopg://tellsmith:local_dev_only_change_me@127.0.0.1:5432/tellsmith"
    cors_origins: str = "http://localhost:3000"
    trusted_hosts: str = "localhost,127.0.0.1"
    session_cookie_name: str = "tellsmith_session"
    session_idle_minutes: int = 480
    session_absolute_days: int = 30
    livekit_url: str | None = None
    livekit_api_key: str | None = None
    livekit_api_secret: str | None = None
    livekit_token_minutes: int = Field(default=10, ge=1, le=10)
    agent_enabled: bool = False
    agent_name: str = "tellsmith-engineer"
    # Text analysis provider is selectable. Groq remains separately configurable
    # for the optional automation agent and is not used by app.text_analysis.
    text_analysis_provider: str = "openrouter"
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-flash-latest"
    gemini_timeout_seconds: float = Field(default=20.0, ge=2.0, le=60.0)
    openrouter_api_key: str | None = None
    openrouter_model: str = "openai/gpt-oss-120b:free"
    openrouter_timeout_seconds: float = Field(default=20.0, ge=2.0, le=60.0)
    groq_api_key: str | None = None
    groq_model: str = "openai/gpt-oss-120b"
    groq_timeout_seconds: float = Field(default=20.0, ge=2.0, le=60.0)

    deepgram_api_key: str | None = None
    deepgram_stt_model: str = "nova-3"
    n8n_base_url: str | None = None
    n8n_api_key: str | None = None
    n8n_timeout_seconds: float = Field(default=20.0, ge=2.0, le=60.0)
    automation_agent_enabled: bool = False
    automation_agent_max_tool_calls: int = Field(default=16, ge=8, le=24)
    automation_agent_deadline_seconds: float = Field(default=140.0, ge=30.0, le=170.0)

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @field_validator("app_env")
    @classmethod
    def valid_environment(cls, value: str) -> str:
        value = value.lower().strip()
        if value not in {"development", "test", "production"}:
            raise ValueError("APP_ENV must be development, test, or production")
        return value

    @field_validator("cors_origins")
    @classmethod
    def explicit_cors_origins(cls, value: str) -> str:
        origins = [origin.strip() for origin in value.split(",") if origin.strip()]
        if "*" in origins:
            raise ValueError("CORS_ORIGINS must list explicit origins when credentials are enabled")
        return value

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip().rstrip("/") for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def allowed_hosts(self) -> list[str]:
        return [host.strip() for host in self.trusted_hosts.split(",") if host.strip()]

    @property
    def session_cookie_secure(self) -> bool:
        return self.app_env == "production"

    @property
    def livekit_configured(self) -> bool:
        return bool(self.livekit_url and self.livekit_api_key and self.livekit_api_secret)

    @property
    def text_analysis_model(self) -> str:
        return self.gemini_model if self.text_analysis_provider.lower().strip() == "gemini" else self.openrouter_model


@lru_cache
def get_settings() -> Settings:
    return Settings()
