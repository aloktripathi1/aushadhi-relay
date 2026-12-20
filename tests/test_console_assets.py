"""The console ships its own fonts and styles: nothing is fetched from a third party (D-051)."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from aushadhi_relay.api import create_app
from aushadhi_relay.api.guards import CSP
from aushadhi_relay.config import Settings

STATIC = Path(__file__).resolve().parent.parent / "src" / "aushadhi_relay" / "web" / "static"


def client() -> TestClient:
    engine = create_engine("postgresql+psycopg://x@localhost/none")  # static files never touch it
    return TestClient(create_app(engine, Settings(demo_mode=True)))


def test_every_font_the_css_names_is_served_with_the_right_type() -> None:
    css = (STATIC / "fonts.css").read_text()
    files = re.findall(r'url\("(fonts/[^"]+)"\)', css)
    assert len(files) == 6
    c = client()
    for f in files:
        r = c.get("/ui/" + f)
        assert r.status_code == 200 and len(r.content) > 10_000, f
        assert r.headers["content-type"] in {"font/woff2", "application/font-woff2"}, f
        assert r.content[:4] == b"wOF2"


def test_each_font_has_its_licence_beside_it() -> None:
    names = {p.name for p in (STATIC / "fonts").iterdir()}
    assert {
        "LICENSE-Newsreader.txt",
        "LICENSE-InstrumentSans.txt",
        "LICENSE-IBMPlexMono.txt",
        "LICENSE-NotoSansDevanagari.txt",
    } <= names


def test_the_console_loads_no_third_party_resource_and_the_csp_still_allows_only_self() -> None:
    for name in ("index.html", "style.css", "fonts.css"):
        text = (STATIC / name).read_text()
        external = [u for u in re.findall(r"https?://[^\s\"')]+", text) if "w3.org" not in u]
        assert external == [], (name, external)
    assert "font-src 'self'" in CSP and "default-src 'none'" in CSP


def test_the_sign_in_result_never_travels_in_a_query_string_or_is_left_in_the_address_bar() -> None:
    js = (STATIC / "app.js").read_text()
    assert "location.hash" in js and "history.replaceState" in js
    assert "?token=" not in js
