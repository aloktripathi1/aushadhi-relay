"""Record and replay LLM calls so tests and the public demo cost nothing (D-017, D-019).

A cassette entry is keyed by a hash of everything that can change the model's answer. Replay
never touches the network: an unknown request raises `CassetteMiss`.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from aushadhi_relay.llm.client import CassetteMiss, LLMClient
from aushadhi_relay.llm.types import LLMRequest, LLMResponse


def request_key(req: LLMRequest) -> str:
    # `case_id` and `agent` identify who asked, not what was asked, so they stay out of the key.
    body = req.model_dump(mode="json", exclude={"case_id", "agent"})
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()[:24]


class CassetteDir:
    def __init__(self, path: Path) -> None:
        self.path = path

    def file(self, key: str) -> Path:
        return self.path / f"{key}.json"

    def load(self, key: str) -> LLMResponse | None:
        f = self.file(key)
        if not f.exists():
            return None
        return LLMResponse.model_validate(json.loads(f.read_text("utf-8"))["response"])

    def save(self, req: LLMRequest, resp: LLMResponse) -> None:
        self.path.mkdir(parents=True, exist_ok=True)
        entry = {
            "agent": req.agent,
            "model": req.model,
            "request": req.model_dump(mode="json", exclude={"case_id"}),
            "response": resp.model_copy(update={"cached": False}).model_dump(mode="json"),
        }
        self.file(request_key(req)).write_text(
            json.dumps(entry, indent=2, ensure_ascii=False, sort_keys=True) + "\n", "utf-8"
        )


class ReplayClient:
    def __init__(self, cassettes: CassetteDir) -> None:
        self._c = cassettes

    def complete(self, request: LLMRequest) -> LLMResponse:
        key = request_key(request)
        hit = self._c.load(key)
        if hit is None:
            raise CassetteMiss(f"no recording for request {key} ({request.agent}, {request.model})")
        return hit.model_copy(update={"cached": True})


class RecordingClient:
    """Replay if recorded, else call `live` once and save the answer."""

    def __init__(self, live: LLMClient, cassettes: CassetteDir) -> None:
        self._live, self._c = live, cassettes

    def complete(self, request: LLMRequest) -> LLMResponse:
        key = request_key(request)
        hit = self._c.load(key)
        if hit is not None:
            return hit.model_copy(update={"cached": True})
        resp = self._live.complete(request)
        self._c.save(request, resp)
        return resp
