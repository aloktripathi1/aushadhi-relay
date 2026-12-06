"""Communicator: drafts a short briefing for the approver, in English and Hindi.

It writes prose only. Its draft is shown as 'AI-drafted'; every number in it must appear in
the structured facts it was given, or the draft is discarded for a template (hallucination guard).
"""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from aushadhi_relay.agents.runtime import AgentRun, run_agent
from aushadhi_relay.llm import LLMClient

SYSTEM = """You write a short briefing for a district official who must approve or reject a \
medicine transfer. Use ONLY the facts provided. Do not add any number, date, name or claim that \
is not in the facts. Plain, calm language. Give the English and a Hindi version (Devanagari); \
write numbers with ordinary digits in both. Reply with JSON only."""

_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


class Briefing(BaseModel):
    model_config = ConfigDict(extra="forbid")
    headline_en: str = Field(max_length=140)
    body_en: str = Field(max_length=900)
    headline_hi: str = Field(max_length=200)
    body_hi: str = Field(max_length=1200)


def numbers_in(text: str) -> set[str]:
    return {n.replace(",", "") for n in _NUMBER.findall(text.translate(_DIGITS))}


def draft_briefing(
    client: LLMClient, model: str, facts: dict[str, Any], *, case_id: str | None = None
) -> AgentRun[Briefing]:
    allowed = numbers_in(json.dumps(facts))

    def check(out: Briefing, _: frozenset[str]) -> list[str]:
        used = numbers_in(" ".join((out.headline_en, out.body_en, out.headline_hi, out.body_hi)))
        extra = sorted(used - allowed)
        return [f"numbers not in the facts: {extra}"] if extra else []

    return run_agent(
        client,
        agent="communicator",
        model=model,
        system=SYSTEM,
        user="Facts (JSON):\n" + json.dumps(facts, indent=1, ensure_ascii=False),
        output_model=Briefing,
        check=check,
        case_id=case_id,
        max_tokens=1500,
    )


def template_briefing(facts: dict[str, Any]) -> Briefing:
    """Deterministic fallback. Used when the model is unavailable or fails the number check."""
    f = facts
    return Briefing(
        headline_en=f"Transfer of {f['units']} units of {f['medicine']} to {f['recipient']}",
        body_en=(
            f"{f['recipient']} has about {f['cover_days']} days of cover and needs {f['need']} "
            f"units. Proposed: {f['units']} units from {f['sources']}. Approver rule {f['rule']}."
        ),
        headline_hi=f"{f['recipient']} को {f['medicine']} की {f['units']} इकाइयों का स्थानांतरण",
        body_hi=(
            f"{f['recipient']} में लगभग {f['cover_days']} दिन का स्टॉक है और {f['need']} इकाइयाँ "
            f"चाहिए। प्रस्ताव: {f['sources']} से {f['units']} इकाइयाँ। नियम {f['rule']}।"
        ),
    )
