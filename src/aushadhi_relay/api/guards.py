"""Edge guardrails for the API (D-044): headers, request ids, access log, limits, client address.

Nothing here knows about cases. It wraps every request, never reads a body or a token, and fails
safe: a bug in a guard must not become a way around the case machine, so the machine does not
depend on any of it.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import re
import threading
import time
import uuid
from collections import OrderedDict, deque
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

from aushadhi_relay.config import Settings

log = logging.getLogger("aushadhi.access")

# Scripts only from ourselves. Inline style attributes are allowed (the console sets a few);
# inline *script*, remote script, framing, plugins and base-tag hijacks are not.
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; font-src 'self'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'; object-src 'none'"
)
_OAUTH_PATHS = frozenset({"/auth/google/start", "/auth/google/callback"})
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}
HSTS = "max-age=31536000; includeSubDomains"
_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
_EXEMPT_PREFIXES = ("/ui", "/healthz", "/readyz")


class SlidingWindow:
    """Count events per key in the last `window` seconds. Thread-safe, bounded memory."""

    def __init__(self, *, clock: Callable[[], float] = time.monotonic, max_keys: int = 20_000):
        self._clock = clock
        self._max_keys = max_keys
        self._hits: OrderedDict[str, deque[float]] = OrderedDict()
        self._lock = threading.Lock()

    def hit(self, key: str, *, limit: int, window: float) -> float:
        """Record an event. Return 0 if allowed, else the seconds until it would be allowed."""
        now = self._clock()
        with self._lock:
            q = self._hits.setdefault(key, deque())
            self._hits.move_to_end(key)
            while q and q[0] <= now - window:
                q.popleft()
            if len(q) >= limit:
                return max(0.1, q[0] + window - now)
            q.append(now)
            while len(self._hits) > self._max_keys:  # forget the least recently seen address
                self._hits.popitem(last=False)
            return 0.0

    def count(self, key: str, *, window: float) -> int:
        now = self._clock()
        with self._lock:
            q = self._hits.get(key)
            return sum(1 for t in q if t > now - window) if q else 0

    def clear(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)


class LoginGuard:
    """Lock a (client address, user) pair out after repeated bad passwords.

    Keyed by address as well as user, so a stranger cannot lock the real user out of their
    account from somewhere else. Per-address sign-in volume is limited separately.
    """

    def __init__(self, settings: Settings, clock: Callable[[], float] = time.monotonic):
        self._window = SlidingWindow(clock=clock)
        self._failures = settings.login_lockout_failures
        self._seconds = float(settings.login_lockout_seconds)

    @staticmethod
    def _key(ip: str, user_id: str) -> str:
        return f"{ip}|{user_id[:64]}"

    def retry_after(self, ip: str, user_id: str) -> float:
        key = self._key(ip, user_id)
        if self._window.count(key, window=self._seconds) < self._failures:
            return 0.0
        return self._seconds  # coarse but safe: tell the caller the full lockout length

    def failed(self, ip: str, user_id: str) -> None:
        self._window.hit(self._key(ip, user_id), limit=10**6, window=self._seconds)

    def succeeded(self, ip: str, user_id: str) -> None:
        self._window.clear(self._key(ip, user_id))


def parse_networks(spec: str) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    return [ipaddress.ip_network(p.strip(), strict=False) for p in spec.split(",") if p.strip()]


def client_ip(
    peer: str | None,
    forwarded_for: str | None,
    trusted: list[ipaddress.IPv4Network | ipaddress.IPv6Network],
) -> str:
    """The caller's address. X-Forwarded-For is believed only when the direct peer is trusted,
    and then only from the right: the first hop *not* inside a trusted network is the client."""
    if not peer:
        return "unknown"
    if not trusted or not forwarded_for or not _within(peer, trusted):
        return peer
    for hop in reversed([h.strip() for h in forwarded_for.split(",") if h.strip()]):
        if not _valid_ip(hop):
            return peer  # garbage in the header: do not guess
        if not _within(hop, trusted):
            return hop
    return peer


def _valid_ip(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return False
    return True


def _within(addr: str, nets: list[ipaddress.IPv4Network | ipaddress.IPv6Network]) -> bool:
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    return any(ip in n for n in nets)


def _too_many(retry_after: float, request_id: str, what: str) -> JSONResponse:
    seconds = max(1, int(retry_after + 0.999))
    return JSONResponse(
        status_code=429,
        content={"detail": f"too many {what}; try again in {seconds}s", "request_id": request_id},
        headers={"Retry-After": str(seconds)},
    )


class GuardMiddleware(BaseHTTPMiddleware):
    def __init__(
        self,
        app: ASGIApp,
        settings: Settings,
        limiter: SlidingWindow,
    ) -> None:
        super().__init__(app)
        self.settings = settings
        self.limiter = limiter
        self.trusted = parse_networks(settings.trusted_proxies)
        self.production = settings.environment == "production"

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        started = time.monotonic()
        inbound = request.headers.get("x-request-id", "")
        request_id = inbound if _REQUEST_ID.match(inbound) else uuid.uuid4().hex
        peer = request.client.host if request.client else None
        ip = client_ip(peer, request.headers.get("x-forwarded-for"), self.trusted)
        request.state.request_id = request_id
        request.state.client_ip = ip
        request.state.user_id = None

        response = self._refuse(request, request_id, ip)
        if response is None:
            try:
                response = await call_next(request)
            except Exception:
                log.exception(
                    "unhandled error", extra=_extra(request, request_id, ip, 500, started)
                )
                response = JSONResponse(
                    status_code=500,
                    content={"detail": "internal error", "request_id": request_id},
                )
        self._decorate(request, response, request_id)
        log.info("request", extra=_extra(request, request_id, ip, response.status_code, started))
        return response

    def _refuse(self, request: Request, request_id: str, ip: str) -> Response | None:
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > self.settings.max_body_bytes:
            return JSONResponse(
                status_code=413, content={"detail": "request too large", "request_id": request_id}
            )
        path = request.url.path
        if not self.settings.rate_limit_enabled or path.startswith(_EXEMPT_PREFIXES):
            return None
        s = self.settings
        checks = [("all", ip, s.rate_limit_per_minute, "requests")]
        if path in _OAUTH_PATHS:
            checks.append(("login", ip, s.rate_limit_login_per_minute, "sign-in attempts"))
        if request.method == "POST":
            checks.append(("write", ip, s.rate_limit_write_per_minute, "changes"))
            if path == "/auth/login":
                checks.append(("login", ip, s.rate_limit_login_per_minute, "sign-in attempts"))
        for bucket, who, limit, what in checks:
            wait = self.limiter.hit(f"{bucket}|{who}", limit=limit, window=60.0)
            if wait:
                return _too_many(wait, request_id, what)
        return None

    def _decorate(self, request: Request, response: Response, request_id: str) -> None:
        h = response.headers
        h["X-Request-ID"] = request_id
        for name, value in SECURITY_HEADERS.items():
            h.setdefault(name, value)
        if self.production:
            h.setdefault("Strict-Transport-Security", HSTS)
        if not request.url.path.startswith("/ui"):
            h.setdefault("Cache-Control", "no-store")  # API answers hold names and case data
        else:
            h.setdefault("Cache-Control", "no-cache")  # always revalidate the console files


def _extra(
    request: Request, request_id: str, ip: str, status: int, started: float
) -> dict[str, Any]:
    return {
        "request_id": request_id,
        "method": request.method,
        "path": request.url.path,
        "status": status,
        "ip": ip,
        "user": getattr(request.state, "user_id", None),
        "ms": round((time.monotonic() - started) * 1000, 1),
    }


class JsonFormatter(logging.Formatter):
    """One JSON object per line: easy to ship, to search and to alarm on."""

    _STANDARD = frozenset(logging.makeLogRecord({}).__dict__) | {"message", "asctime"}

    def format(self, record: logging.LogRecord) -> str:
        doc: dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created))
            + f".{int(record.msecs):03d}Z",
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for k, v in record.__dict__.items():
            if k not in self._STANDARD and not k.startswith("_"):
                doc[k] = v
        if record.exc_info:
            doc["exc"] = self.formatException(record.exc_info)
        return json.dumps(doc, default=str, ensure_ascii=False)


def configure_logging(settings: Settings) -> None:
    """Route everything (ours, uvicorn's, SQLAlchemy's) to stdout in the chosen format."""
    handler = logging.StreamHandler()
    if settings.log_format == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.error"):
        lg = logging.getLogger(name)
        lg.handlers[:] = []
        lg.propagate = True
    logging.getLogger("uvicorn.access").disabled = True  # GuardMiddleware logs requests, once
    logging.getLogger("httpx").setLevel(logging.WARNING)
