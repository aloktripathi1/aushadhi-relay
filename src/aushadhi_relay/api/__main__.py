"""Run the app: `python -m aushadhi_relay.api` (see `make run`)."""

from __future__ import annotations

import uvicorn

from aushadhi_relay.api.app import create_app
from aushadhi_relay.api.guards import configure_logging
from aushadhi_relay.config import get_settings
from aushadhi_relay.db.session import make_engine


def build() -> object:
    settings = get_settings()
    configure_logging(settings)
    return create_app(make_engine(settings.database_url), settings)


if __name__ == "__main__":
    s = get_settings()
    uvicorn.run(
        "aushadhi_relay.api.__main__:build",
        factory=True,
        host=s.api_host,
        port=s.api_port,
        log_config=None,  # configure_logging owns logging
        server_header=False,
        timeout_keep_alive=5,
        timeout_graceful_shutdown=20,
        limit_concurrency=100,
    )
