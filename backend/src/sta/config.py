"""Application configuration loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Core server
    sta_env: str = Field(default="development", alias="STA_ENV")
    sta_host: str = Field(default="0.0.0.0", alias="STA_HOST")
    sta_port: int = Field(default=8000, alias="STA_PORT")
    sta_api_token: str = Field(default="dev-local-token", alias="STA_API_TOKEN")
    sta_public_base_url: str = Field(default="http://localhost:8000", alias="STA_PUBLIC_BASE_URL")

    # Database
    sta_database_url: str = Field(
        default="sqlite+aiosqlite:///./sta_dev.db",
        alias="STA_DATABASE_URL",
    )

    # LLM / Conversational Agent
    sta_llm_provider: Literal["openai", "anthropic", "gemini", "ollama", "mock"] = Field(
        default="mock",
        alias="STA_LLM_PROVIDER",
    )
    sta_llm_model: str = Field(default="gpt-4o-mini", alias="STA_LLM_MODEL")
    sta_llm_api_key: str = Field(default="", alias="STA_LLM_API_KEY")
    sta_llm_base_url: str = Field(default="", alias="STA_LLM_BASE_URL")

    # Routing & Geocoding
    sta_routing_provider: Literal["google", "heuristic"] = Field(
        default="heuristic",
        alias="STA_ROUTING_PROVIDER",
    )
    google_maps_api_key: str = Field(default="", alias="GOOGLE_MAPS_API_KEY")

    # Google Calendar OAuth2
    google_client_id: str = Field(default="", alias="GOOGLE_CLIENT_ID")
    google_client_secret: str = Field(default="", alias="GOOGLE_CLIENT_SECRET")

    # TickTick Open API OAuth2
    ticktick_client_id: str = Field(default="", alias="TICKTICK_CLIENT_ID")
    ticktick_client_secret: str = Field(default="", alias="TICKTICK_CLIENT_SECRET")

    # APNs (Apple Push Notification Service)
    apns_key_id: str = Field(default="", alias="APNS_KEY_ID")
    apns_team_id: str = Field(default="", alias="APNS_TEAM_ID")
    apns_bundle_id: str = Field(default="com.spacetimeassistant.app", alias="APNS_BUNDLE_ID")
    apns_auth_key_path: str = Field(default="", alias="APNS_AUTH_KEY_PATH")
    apns_use_sandbox: bool = Field(default=True, alias="APNS_USE_SANDBOX")

    # Workers & Space-Time Engine defaults
    sta_enable_workers: bool = Field(default=True, alias="STA_ENABLE_WORKERS")
    sta_departure_check_interval_seconds: int = Field(
        default=60,
        alias="STA_DEPARTURE_CHECK_INTERVAL_SECONDS",
    )
    sta_source_sync_interval_seconds: int = Field(
        default=300,
        alias="STA_SOURCE_SYNC_INTERVAL_SECONDS",
    )
    sta_default_prep_buffer_minutes: int = Field(
        default=10,
        alias="STA_DEFAULT_PREP_BUFFER_MINUTES",
    )
    sta_arrival_cooldown_minutes: int = Field(
        default=60,
        alias="STA_ARRIVAL_COOLDOWN_MINUTES",
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
