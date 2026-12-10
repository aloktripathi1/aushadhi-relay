"""Google sign-in as OpenID Connect: authorization code + PKCE + state + nonce (D-051).

Google proves who the person is. It decides nothing else: the role comes from our allow-list.
The ID token is read straight from Google's token endpoint over TLS, which OpenID Connect Core
3.1.3.7 accepts without checking the signature, so its *claims* are what we verify here.
Standard library plus `httpx`, which the project already uses.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

import httpx

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ISSUERS = frozenset({"https://accounts.google.com", "accounts.google.com"})
FLOW_COOKIE = "ar_oauth"
FLOW_SECONDS = 600
CALLBACK_PATH = "/auth/google/callback"


class GoogleSignInError(Exception):
    """Sign-in could not be completed. `code` is safe to show; the message is for the log."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


@dataclass(frozen=True)
class Flow:
    state: str
    verifier: str
    nonce: str

    @property
    def challenge(self) -> str:
        return _b64(hashlib.sha256(self.verifier.encode()).digest())


def new_flow() -> Flow:
    return Flow(
        state=secrets.token_urlsafe(24),
        verifier=secrets.token_urlsafe(48),
        nonce=secrets.token_urlsafe(24),
    )


def redirect_uri(public_base_url: str) -> str:
    return public_base_url.rstrip("/") + CALLBACK_PATH


def authorize_url(client_id: str, base_url: str, flow: Flow) -> str:
    query = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri(base_url),
            "response_type": "code",
            "scope": "openid email profile",
            "state": flow.state,
            "nonce": flow.nonce,
            "code_challenge": flow.challenge,
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
    )
    return f"{AUTH_URL}?{query}"


def _mac(secret: bytes, body: str) -> str:
    return _b64(hmac.new(secret, b"oauth-flow:" + body.encode(), hashlib.sha256).digest())


def seal_flow(secret: bytes, flow: Flow, now: datetime) -> str:
    body = _b64(
        json.dumps(
            {
                "s": flow.state,
                "v": flow.verifier,
                "n": flow.nonce,
                "x": int(now.timestamp()) + FLOW_SECONDS,
            }
        ).encode()
    )
    return f"{body}.{_mac(secret, body)}"


def open_flow(secret: bytes, cookie: str | None, now: datetime) -> Flow:
    if not cookie or "." not in cookie:
        raise GoogleSignInError("flow_missing", "no sign-in in progress")
    body, mac = cookie.rsplit(".", 1)
    if not hmac.compare_digest(mac, _mac(secret, body)):
        raise GoogleSignInError("flow_invalid", "bad flow signature")
    try:
        data = json.loads(_unb64(body))
        expires = int(data["x"])
        flow = Flow(state=str(data["s"]), verifier=str(data["v"]), nonce=str(data["n"]))
    except (ValueError, KeyError, TypeError) as exc:
        raise GoogleSignInError("flow_invalid", "malformed flow") from exc
    if now.timestamp() > expires:
        raise GoogleSignInError("flow_expired", "sign-in took too long")
    return flow


def exchange_code(
    client: httpx.Client,
    *,
    client_id: str,
    client_secret: str,
    base_url: str,
    code: str,
    flow: Flow,
) -> dict[str, Any]:
    """Trade the one-time code for an ID token at Google (server to server, over TLS)."""
    try:
        resp = client.post(
            TOKEN_URL,
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri(base_url),
                "grant_type": "authorization_code",
                "code_verifier": flow.verifier,
            },
            timeout=10.0,
        )
    except httpx.HTTPError as exc:
        raise GoogleSignInError("google_unreachable", type(exc).__name__) from exc
    if resp.status_code != 200:
        raise GoogleSignInError("code_rejected", f"token endpoint said {resp.status_code}")
    try:
        payload = resp.json()
        token = str(payload["id_token"])
        claims = json.loads(_unb64(token.split(".")[1]))
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise GoogleSignInError("token_malformed", "no usable id_token") from exc
    if not isinstance(claims, dict):
        raise GoogleSignInError("token_malformed", "claims are not an object")
    return claims


@dataclass(frozen=True)
class Identity:
    email: str
    name: str


def verify_claims(claims: dict[str, Any], *, client_id: str, nonce: str, now: datetime) -> Identity:
    if claims.get("iss") not in ISSUERS:
        raise GoogleSignInError("bad_issuer", str(claims.get("iss")))
    aud = claims.get("aud")
    if aud != client_id and not (isinstance(aud, list) and client_id in aud):
        raise GoogleSignInError("bad_audience", "token is for another client")
    try:
        if now.timestamp() > float(claims["exp"]):
            raise GoogleSignInError("token_expired", "id_token expired")
    except (KeyError, TypeError, ValueError) as exc:
        raise GoogleSignInError("token_malformed", "no exp") from exc
    if not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
        raise GoogleSignInError("bad_nonce", "nonce mismatch")
    email = str(claims.get("email", "")).strip().lower()
    if claims.get("email_verified") is not True or "@" not in email:
        raise GoogleSignInError("email_unverified", "Google has not verified this email")
    name = str(claims.get("name") or email.split("@")[0])[:200]
    return Identity(email=email, name=name)
