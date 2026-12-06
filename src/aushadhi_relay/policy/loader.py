from __future__ import annotations

from importlib import resources
from pathlib import Path

from aushadhi_relay.policy.models import Policy

DEFAULT_POLICY_FILE = "synthetic-v1.json"


def load_policy(path: Path | None = None) -> Policy:
    """Load a policy from a JSON file, or the packaged synthetic default."""
    if path is not None:
        return Policy.model_validate_json(path.read_text())
    text = resources.files("aushadhi_relay.policy.data").joinpath(DEFAULT_POLICY_FILE).read_text()
    return Policy.model_validate_json(text)
