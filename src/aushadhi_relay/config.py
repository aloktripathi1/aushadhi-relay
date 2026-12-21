"""Runtime settings. Defaults are deliberately the *safe* ones (demo mode, small budget)."""

from __future__ import annotations

from datetime import datetime
from importlib.util import find_spec
from typing import Literal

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
    # D-066: a public (demo-mode) deployment may call a live model only when this is set on purpose.
    allow_public_live_llm: bool = False
    cassette_dir: str = "cassettes"
    # Agents are opt-in: off, the system runs on the deterministic rules alone (D-006).
    agents_enabled: bool = False
    # Which loop runs the investigator: our own, or the same loop as a LangGraph graph (D-042).
    agent_engine: str = Field(default="native", pattern="^(native|langgraph)$")

    # Optional Langfuse tracing (D-060): a second view of agent runs. On only with BOTH keys.
    langfuse_public_key: str = ""
    langfuse_secret_key: SecretStr | None = None
    langfuse_base_url: str = "https://cloud.langfuse.com"
    # "" = default by environment: full in development, shallow in production (no free text sent).
    langfuse_trace_depth: str = Field(default="", pattern="^(|full|shallow)$")

    # --- API and sign-in (M3b). Demo mode allows one-click personas; otherwise a password.
    secret_key: SecretStr | None = None  # signs session tokens; required outside demo mode
    demo_password: SecretStr | None = None  # required to sign in when demo_mode is false
    token_ttl_minutes: int = Field(default=480, gt=0)
    # --- Google sign-in (D-051). Google proves identity; our allow-list decides the role.
    google_client_id: str = ""
    google_client_secret: SecretStr | None = None
    public_base_url: str = ""  # e.g. https://13-233-1-2.sslip.io ; builds the OAuth redirect URI
    bootstrap_admin_emails: str = ""  # comma-separated; each may sign in as a district officer
    # Synthetic data carries a fixed "now". Set this to run the app inside that moment.
    simulated_now: datetime | None = None

    # --- Production guardrails (D-044). `production` makes unsafe settings a start-up error.
    environment: str = Field(default="development", pattern="^(development|production)$")
    build_sha: str = "dev"  # set by the image build; shown in /health so a deploy can be verified
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    log_format: str = Field(default="text", pattern="^(text|json)$")
    # Only a direct peer inside these networks may tell us the client's address (X-Forwarded-For).
    trusted_proxies: str = ""  # comma-separated CIDRs, e.g. "172.16.0.0/12"
    max_body_bytes: int = Field(default=262_144, ge=1_024)
    # Per client address, per minute. Off in development so local work and tests are not throttled.
    rate_limit_enabled: bool = False
    rate_limit_per_minute: int = Field(default=300, ge=1)  # everything except static files/health
    rate_limit_write_per_minute: int = Field(default=30, ge=1)  # POST requests
    rate_limit_login_per_minute: int = Field(default=10, ge=1)  # sign-in attempts
    login_lockout_failures: int = Field(default=5, ge=1)  # bad passwords per (address, user)
    login_lockout_seconds: int = Field(default=300, ge=1)

    # Seconds between watchdog sweeps of waiting cases; 0 turns the background sweep off (D-048).
    sweep_interval_seconds: int = Field(default=0, ge=0, le=86_400)

    @property
    def langfuse_enabled(self) -> bool:
        secret = self.langfuse_secret_key.get_secret_value() if self.langfuse_secret_key else ""
        return bool(self.langfuse_public_key.strip() and secret.strip())

    @property
    def langfuse_depth(self) -> Literal["full", "shallow"]:
        if self.langfuse_trace_depth:
            return "shallow" if self.langfuse_trace_depth == "shallow" else "full"
        return "shallow" if self.environment == "production" else "full"

    @property
    def google_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret and self.public_base_url)

    @property
    def password_login_enabled(self) -> bool:
        """The shared-password login is a demo device; with Google on and demo off it is removed."""
        return not (self.google_enabled and not self.demo_mode)

    def bootstrap_admins(self) -> frozenset[str]:
        return frozenset(
            e.strip().lower() for e in self.bootstrap_admin_emails.split(",") if e.strip()
        )

    def production_problems(self) -> list[str]:
        """Everything wrong with these settings for a public deployment (empty means fine)."""
        if self.environment != "production":
            return []
        problems: list[str] = []
        key = self.secret_key.get_secret_value() if self.secret_key else ""
        if len(key) < 32:
            problems.append("SECRET_KEY must be set to at least 32 characters")
        if self.database_url == Settings.model_fields["database_url"].default or (
            "relay:relay@" in self.database_url
        ):
            problems.append("DATABASE_URL still uses the development credentials")
        if self.agent_engine == "langgraph" and find_spec("langgraph") is None:
            problems.append("AGENT_ENGINE=langgraph needs the optional extra `langgraph` installed")
        if self.demo_mode and self.llm_mode != "replay":
            if not self.allow_public_live_llm:
                problems.append(
                    "a public demo must use LLM_MODE=replay (it must not be able to spend), "
                    "unless ALLOW_PUBLIC_LIVE_LLM=true is set on purpose (D-066)"
                )
            elif not self.openrouter_api_key:
                problems.append("ALLOW_PUBLIC_LIVE_LLM needs OPENROUTER_API_KEY to be set")
        if self.password_login_enabled and not self.demo_mode:
            pw = self.demo_password.get_secret_value() if self.demo_password else ""
            if len(pw) < 12:
                problems.append("DEMO_PASSWORD must be at least 12 characters when DEMO_MODE=false")
        if self.google_client_id or self.google_client_secret:
            if not self.google_enabled:
                problems.append(
                    "Google sign-in needs GOOGLE_CLIENT_ID, _SECRET and PUBLIC_BASE_URL"
                )
            elif not self.public_base_url.startswith("https://"):
                problems.append("PUBLIC_BASE_URL must be https:// for Google sign-in")
        if self.google_enabled and not self.demo_mode and not self.bootstrap_admins():
            problems.append("BOOTSTRAP_ADMIN_EMAILS must name the first administrator")
        if not self.rate_limit_enabled:
            problems.append("RATE_LIMIT_ENABLED must be true")
        if self.log_format != "json":
            problems.append("LOG_FORMAT must be json")
        return problems


def get_settings() -> Settings:
    return Settings()
