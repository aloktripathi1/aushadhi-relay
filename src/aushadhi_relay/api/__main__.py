"""Run the app: `python -m aushadhi_relay.api` (see `make run`)."""

from __future__ import annotations

import uvicorn

from aushadhi_relay.api.app import create_app
from aushadhi_relay.config import get_settings
from aushadhi_relay.db.session import make_engine


def build() -> object:
    settings = get_settings()
    return create_app(make_engine(settings.database_url), settings)


if __name__ == "__main__":
    uvicorn.run("aushadhi_relay.api.__main__:build", factory=True, host="127.0.0.1", port=8000)
