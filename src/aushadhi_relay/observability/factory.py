"""Builds the process's tracer from settings. Off unless both Langfuse keys are set (D-060)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache

from aushadhi_relay.config import Settings
from aushadhi_relay.observability.tracing import Depth, NullTracer, Tracer

log = logging.getLogger("aushadhi.tracing")
NULL_TRACER = NullTracer()


@lru_cache(maxsize=4)
def _langfuse(
    public_key: str, secret_key: str, base_url: str, depth: Depth, environment: str, release: str
) -> Tracer:
    """One client per configuration. Any problem here means "tracing off", never a crash."""
    try:
        from langfuse import Langfuse

        from aushadhi_relay.observability.langfuse_tracer import LangfuseTracer
    except ImportError:
        log.warning(
            "Langfuse keys are set but the `langfuse` package is not installed: tracing off"
        )
        return NULL_TRACER
    try:
        client = Langfuse(
            public_key=public_key,
            secret_key=secret_key,
            base_url=base_url,
            timeout=5,
            environment=environment,
            release=release,
        )
    except Exception as exc:
        log.warning("Langfuse could not start (%s): tracing off", type(exc).__name__)
        return NULL_TRACER
    log.info("Langfuse tracing on (%s depth) -> %s", depth, base_url)
    return LangfuseTracer(client, depth)


def build_tracer(settings: Settings) -> Tracer:
    if not settings.langfuse_enabled:
        return NULL_TRACER
    assert settings.langfuse_secret_key is not None
    return _langfuse(
        settings.langfuse_public_key,
        settings.langfuse_secret_key.get_secret_value(),
        settings.langfuse_base_url,
        settings.langfuse_depth,
        settings.environment,
        settings.build_sha,
    )


@dataclass(frozen=True)
class TracingContext:
    """What a `CaseService` needs to trace its automatic runs. Absent when tracing is off."""

    tracer: Tracer
    tags: tuple[str, ...]
    metadata: dict[str, str]


def tracing_context(settings: Settings, *, tags: tuple[str, ...] = ()) -> TracingContext | None:
    tracer = build_tracer(settings)
    if not tracer.enabled:
        return None
    return TracingContext(
        tracer,
        (f"mode:{settings.llm_mode}", *tags),
        {
            "llm_mode": settings.llm_mode,
            "engine": settings.agent_engine,
            "trace_depth": tracer.depth,
            "environment": settings.environment,
        },
    )


def reset_tracer_cache() -> None:
    """For tests: forget the tracer built for the last configuration."""
    _langfuse.cache_clear()
