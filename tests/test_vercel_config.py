"""The Vercel forwarder (D-064) must stay a pure forwarder: one rewrite, no function, no secret."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_vercel_json_is_a_pure_forwarder() -> None:
    cfg = json.loads((ROOT / "vercel.json").read_text())
    assert cfg["buildCommand"] is None and cfg["installCommand"] is None
    assert "functions" not in cfg and "env" not in cfg
    index, rest = cfg["rewrites"]
    origin = rest["destination"].removesuffix("/:path*")
    assert origin.startswith("https://") and rest["source"] == "/:path*"
    assert index == {"source": "/ui/", "destination": origin + "/ui/"}
    # Send the bare site and /ui to /ui/ here: the server's own redirect would name its own host.
    assert {(r["source"], r["destination"]) for r in cfg["redirects"]} == {
        ("/", "/ui/"),
        ("/ui", "/ui/"),
    }
    assert "trailingSlash" not in cfg
    assert (ROOT / cfg["outputDirectory"]).is_dir()
