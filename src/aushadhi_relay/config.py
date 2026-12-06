"""Runtime settings. Defaults are deliberately the *safe* ones (demo mode, small budget)."""

from __future__ import annotations

from datetime import datetime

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
    # The project plan allows $4; the owner's key is limited to $2, so $2 is the effective cap.
    llm_budget_usd: float = Field(default=2.0, gt=0)
    # Public deployments default to replaying recorded runs: zero live LLM spend.
    demo_mode: bool = True
    # replay = cassettes only (free); record = replay, else call live and save; live = always call
    llm_mode: str = Field(default="replay", pattern="^(replay|record|live)$")
    cassette_dir: str = "cassettes"
    # Agents are opt-in: off, the system runs on the deterministic rules alone (D-006).
    agents_enabled: bool = False
    # Which loop runs the investigator: our own, or the same loop as a LangGraph graph (D-042).
    agent_engine: str = Field(default="native", pattern="^(native|langgraph)$")

    # --- API and sign-in (M3b). Demo mode allows one-click personas; otherwise a password.
    secret_key: SecretStr | None = None  # signs session tokens; required outside demo mode
    demo_password: SecretStr | None = None  # required to sign in when demo_mode is false
    token_ttl_minutes: int = Field(default=480, gt=0)
    # Synthetic data carries a fixed "now". Set this to run the app inside that moment.
    simulated_now: datetime | None = None


def get_settings() -> Settings:
    return Settings()
