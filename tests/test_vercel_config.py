"""The Vercel forwarder (D-064) must stay a pure forwarder: one rewrite, no function, no secret."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_vercel_json_is_a_single_catch_all_rewrite() -> None:
    cfg = json.loads((ROOT / "vercel.json").read_text())
    assert cfg["buildCommand"] is None and cfg["installCommand"] is None
    assert "functions" not in cfg and "env" not in cfg
    (rule,) = cfg["rewrites"]
    assert rule["source"] == "/:path*"
    assert rule["destination"].startswith("https://")
    assert rule["destination"].endswith("/:path*")
    assert (ROOT / cfg["outputDirectory"]).is_dir()
