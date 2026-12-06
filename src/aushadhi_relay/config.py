"""Runtime settings. Defaults are deliberately the *safe* ones (demo mode, small budget)."""

from __future__ import annotations

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://relay:relay@localhost:5432/relay"

    # LLM access via OpenRouter (D-013). SecretStr never prints its value.
    openrouter_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("OPENROUTER_API_KEY", "openrouter_api_key")
    )
    openrouter_base_url: str = "https://openrouter.ai/api/v1"

    # Budget governance (D-019). The cap is total project spend in USD.
    llm_budget_usd: float = Field(default=4.0, gt=0)
    # Public deployments default to replaying recorded runs: zero live LLM spend.
    demo_mode: bool = True


def get_settings() -> Settings:
    return Settings()
