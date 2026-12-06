"""Stateless signed tokens: `user_id.expiry.signature` (HMAC-SHA256). Standard library only."""

from __future__ import annotations

import base64
import hashlib
import hmac
from datetime import datetime, timedelta


class InvalidToken(Exception):
    pass


def _sign(secret: bytes, body: str) -> str:
    mac = hmac.new(secret, body.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).decode().rstrip("=")


def issue_token(secret: bytes, user_id: str, now: datetime, ttl: timedelta) -> str:
    body = f"{user_id}.{int((now + ttl).timestamp())}"
    return f"{body}.{_sign(secret, body)}"


def verify_token(secret: bytes, token: str, now: datetime) -> str:
    """Return the user id, or raise InvalidToken (bad signature, malformed or expired)."""
    try:
        user_id, expiry, signature = token.rsplit(".", 2)
        expires = int(expiry)
    except ValueError as exc:
        raise InvalidToken("malformed token") from exc
    if not hmac.compare_digest(signature, _sign(secret, f"{user_id}.{expiry}")):
        raise InvalidToken("bad signature")
    if now.timestamp() > expires:
        raise InvalidToken("expired")
    return user_id
