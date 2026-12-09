"""Application configuration loaded strictly from environment variables."""

from functools import lru_cache
from typing import List
from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed environment configuration for the Zodiac BDE Voice Caller API."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    # Sarvam Voice Agents (Samvaad)
    sarvam_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("SAMVAAD_VOICE_AGENT_API_KEY", "SARVAM_API_KEY"),
    )
    sarvam_agent_id: str = Field(
        default="",
        validation_alias=AliasChoices("SARVAM_AGENT_ID"),
    )
    sarvam_app_version: int = Field(
        default=1,
        validation_alias=AliasChoices("SARVAM_APP_VERSION"),
    )
    sarvam_org_id: str = Field(
        default="",
        validation_alias=AliasChoices("SARVAM_ORG_ID", "SAMVAAD_ORG_ID"),
    )
    sarvam_workspace_id: str = Field(
        default="",
        validation_alias=AliasChoices("SARVAM_WORKSPACE_ID", "SAMVAAD_WORKSPACE_ID", "SAMVAAD_REFERENCE_ID"),
    )
    sarvam_connection_id: str = Field(
        default="",
        validation_alias=AliasChoices("SARVAM_CONNECTION_ID"),
    )
    sarvam_from_number: str = Field(
        default="",
        validation_alias=AliasChoices("SARVAM_FROM_NUMBER", "SARVAM_PHONE_NUMBER"),
    )
    sarvam_webhook_secret: str = Field(
        default="",
        validation_alias=AliasChoices("SARVAM_WEBHOOK_SECRET"),
    )

    # Supabase
    supabase_url: str = Field(
        default="",
        validation_alias=AliasChoices("SUPABASE_URL"),
    )
    supabase_service_key: str = Field(
        default="",
        validation_alias=AliasChoices("SUPABASE_SERVICE_KEY", "SUPABASE_SECRET_KEY"),
    )
    supabase_anon_key: str = Field(
        default="",
        validation_alias=AliasChoices("VITE_SUPABASE_ANON_KEY", "SUPABASE_PUBLISHABLE_KEY"),
    )

    # SMTP Email
    smtp_host: str = Field(default="smtp.gmail.com", validation_alias=AliasChoices("SMTP_HOST"))
    smtp_port: int = Field(default=587, validation_alias=AliasChoices("SMTP_PORT"))
    smtp_user: str = Field(default="", validation_alias=AliasChoices("SMTP_USER"))
    smtp_password: str = Field(default="", validation_alias=AliasChoices("SMTP_PASSWORD"))
    smtp_from: str = Field(default="", validation_alias=AliasChoices("SMTP_FROM"))

    # LLM for LangGraph
    llm_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("LLM_API_KEY", "OPENROUTER_API_KEY"),
    )
    openai_base_url: str = Field(
        default="https://openrouter.ai/api/v1",
        validation_alias=AliasChoices("OPENAI_BASE_URL"),
    )
    openai_model: str = Field(
        default="meta/muse-ember-1.1:free",
        validation_alias=AliasChoices("OPENAI_MODEL", "LLM_MODEL"),
    )

    # App & Internal Services
    app_secret: str = Field(default="dev-change-me", validation_alias=AliasChoices("APP_SECRET"))
    public_url: str = Field(
        default="http://localhost:5173",
        validation_alias=AliasChoices("PUBLIC_URL"),
    )
    whatsapp_service_url: str = Field(
        default="http://whatsapp:4000",
        validation_alias=AliasChoices("WHATSAPP_SERVICE_URL"),
    )
    recordings_bucket: str = Field(default="recordings", validation_alias=AliasChoices("RECORDINGS_BUCKET"))
    log_level: str = Field(default="INFO", validation_alias=AliasChoices("LOG_LEVEL"))

    @property
    def cors_origins(self) -> List[str]:
        """Allowed CORS origins: PUBLIC_URL plus local Vite dev origin when running locally."""
        origins = []
        if self.public_url:
            origins.append(self.public_url.rstrip("/"))
        # Include localhost dev only when PUBLIC_URL itself is localhost or not production
        if "localhost" in self.public_url or "127.0.0.1" in self.public_url or not self.public_url:
            for dev in ("http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:3000"):
                if dev not in origins:
                    origins.append(dev)
        return origins


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()

