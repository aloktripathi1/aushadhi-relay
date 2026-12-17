"""Builds the agent hooks from settings: replay (free), record, or live, always budgeted."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from aushadhi_relay.agents.driver import AgentHooks, AgentModels
from aushadhi_relay.config import Settings
from aushadhi_relay.db.llm_log import DbCallLog
from aushadhi_relay.llm import (
    BudgetedClient,
    CassetteDir,
    LLMClient,
    LoggedClient,
    OpenRouterClient,
    RecordingClient,
    ReplayClient,
)
from aushadhi_relay.observability import TracedClient, build_tracer


def _traced(settings: Settings, client: LLMClient) -> LLMClient:
    """Outermost wrapper, only when Langfuse tracing is on (D-060): off, nothing is added."""
    return TracedClient(client) if build_tracer(settings).enabled else client


def build_client(settings: Settings, session: Session, clock: Callable[[], datetime]) -> LLMClient:
    """Wrap order (outside in): Logged -> Recording/Replay -> Budgeted -> OpenRouter.

    When Langfuse tracing is on, a `TracedClient` goes outermost (D-060); off, nothing is added.

    Replays cost nothing and never touch the budget; live calls are refused before they are made
    if they could cross the cap.
    """
    log = DbCallLog(session)
    cassettes = CassetteDir(Path(settings.cassette_dir))
    if settings.llm_mode == "replay":
        return _traced(settings, LoggedClient(ReplayClient(cassettes), log, clock))
    key = settings.openrouter_api_key.get_secret_value() if settings.openrouter_api_key else None
    live: LLMClient = BudgetedClient(
        OpenRouterClient(key, base_url=settings.openrouter_base_url), log, settings.llm_budget_usd
    )
    if settings.llm_mode == "record":
        live = RecordingClient(live, cassettes)
    return _traced(settings, LoggedClient(live, log, clock))


def build_hooks(
    settings: Settings, session: Session, clock: Callable[[], datetime]
) -> AgentHooks | None:
    if not settings.agents_enabled:
        return None
    return AgentHooks(
        build_client(settings, session, clock), AgentModels(), engine=settings.agent_engine
    )
