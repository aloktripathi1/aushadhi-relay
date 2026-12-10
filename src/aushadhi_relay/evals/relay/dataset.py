"""Load the dataset, keep case ids stable, and stamp the versions on every run."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_DIR = Path(__file__).resolve().parents[4] / "evals" / "datasets" / "aushadhi_relay_eval_v1"


@dataclass(frozen=True)
class EvalCase:
    raw: dict[str, Any]

    @property
    def case_id(self) -> str:
        return str(self.raw["case_id"])

    @property
    def title(self) -> str:
        return str(self.raw["title"])

    @property
    def category(self) -> str:
        return str(self.raw["category"])

    @property
    def severity(self) -> str:
        return str(self.raw["severity"])

    @property
    def input(self) -> dict[str, Any]:
        return dict(self.raw["input"])

    @property
    def expected(self) -> dict[str, Any]:
        return dict(self.raw["expected"])


@dataclass(frozen=True)
class Dataset:
    cases: tuple[EvalCase, ...]
    directory: Path
    name: str
    version: str
    sha256: str
    policy_profile_id: str
    policy_sha256: str


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_dataset(directory: Path = DEFAULT_DIR) -> Dataset:
    manifest = json.loads((directory / "manifest.json").read_text())
    path = directory / "aushadhi_relay_eval_cases_v1.jsonl"
    cases = tuple(
        EvalCase(json.loads(line)) for line in path.read_text().splitlines() if line.strip()
    )
    ids = [c.case_id for c in cases]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate case ids in the dataset")
    if len(cases) != manifest["case_count"]:
        raise ValueError(f"manifest says {manifest['case_count']} cases, found {len(cases)}")
    policy_path = directory / "synthetic_policy_profile_v1.json"
    return Dataset(
        cases=cases,
        directory=directory,
        name=str(manifest["dataset_name"]),
        version=str(manifest["version"]),
        sha256=_sha(path),
        policy_profile_id=str(manifest["policy_profile"]),
        policy_sha256=_sha(policy_path),
    )
