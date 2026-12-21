"""The Vercel forwarder (D-064) must stay a pure forwarder: one rewrite, no function, no secret."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_vercel_json_is_a_pure_forwarder() -> None:
    cfg = json.loads((ROOT / "vercel.json").read_text())
    assert cfg["buildCommand"] is None and cfg["installCommand"] is None
    assert "functions" not in cfg and "env" not in cfg
    root, rest = cfg["rewrites"]
    assert root["source"] == "/" and rest["source"] == "/:path*"
    assert root["destination"].startswith("https://") and root["destination"].endswith("/")
    assert rest["destination"] == root["destination"] + ":path*"
    assert "trailingSlash" not in cfg  # forcing no slash loops with the server's /ui -> /ui/
    assert (ROOT / cfg["outputDirectory"]).is_dir()
