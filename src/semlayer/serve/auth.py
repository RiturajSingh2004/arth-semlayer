"""Server-side principal & role authentication for Streamable HTTP MCP (stdlib-only HS256 JWT + gateway headers)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from collections.abc import Mapping
from contextlib import contextmanager
from contextvars import ContextVar

from pydantic import BaseModel, Field

from semlayer.core import emit_cloud_log

_REQUEST_ROLE: ContextVar[str | None] = ContextVar("semlayer_request_role", default=None)


class AuthError(Exception):
    """Authentication or role-extraction failure (maps to HTTP 401)."""


def get_request_role() -> str | None:
    """Return the server-bound caller role for the active request, if any."""
    return _REQUEST_ROLE.get()


@contextmanager
def request_role(role: str | None):
    """Bind a per-request server-enforced caller role within the current async/thread context."""
    cleaned = role.strip() if role and role.strip() else None
    token = _REQUEST_ROLE.set(cleaned)
    try:
        yield cleaned
    finally:
        _REQUEST_ROLE.reset(token)


class AuthConfig(BaseModel):
    """Authentication configuration for Streamable HTTP MCP serving."""

    jwt_secret: str | None = None
    jwt_role_claim: str = "role"
    jwt_issuer: str | None = None
    jwt_audience: str | None = None
    jwt_require_exp: bool = True
    role_header: str | None = None
    gateway_secret_header: str = "X-Semlayer-Gateway-Secret"
    gateway_secret: str | None = None
    role_map: dict[str, str] = Field(default_factory=dict)
    leeway_seconds: int = 30

    @property
    def enabled(self) -> bool:
        return bool((self.jwt_secret and self.jwt_secret.strip()) or (self.role_header and self.role_header.strip()))

    @property
    def mode(self) -> str:
        if self.jwt_secret and self.jwt_secret.strip():
            return "jwt"
        if self.role_header and self.role_header.strip():
            return "header"
        return "none"


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    if not segment or any(ch.isspace() for ch in segment):
        raise AuthError("malformed JWT encoding")
    pad = "=" * (-len(segment) % 4)
    try:
        return base64.urlsafe_b64decode(segment + pad)
    except Exception as e:
        raise AuthError(f"malformed JWT base64url segment: {e}") from e


def encode_hs256_jwt(payload: Mapping[str, object], secret: str) -> str:
    """Create a compact HS256 JWT using Python stdlib only."""
    if not secret:
        raise ValueError("JWT secret must be non-empty")
    header_b64 = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    payload_b64 = _b64url_encode(json.dumps(dict(payload), separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64url_encode(sig)}"


def verify_hs256_jwt(
    token: str,
    secret: str,
    *,
    issuer: str | None = None,
    audience: str | None = None,
    require_exp: bool = False,
    leeway: int = 30,
    now: float | None = None,
) -> dict:
    """Verify an HS256 JWT signature, algorithm, and temporal/issuer/audience claims."""
    if not secret:
        raise AuthError("JWT verification is not configured")
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise AuthError("invalid JWT structure")
    header_b64, payload_b64, sig_b64 = parts
    try:
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except AuthError:
        raise
    except Exception as e:
        raise AuthError(f"invalid JWT JSON: {e}") from e
    if not isinstance(header, dict) or not isinstance(payload, dict):
        raise AuthError("JWT header and payload must be JSON objects")
    if header.get("alg") != "HS256":
        raise AuthError(f"unsupported JWT algorithm: {header.get('alg')!r}")

    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    actual_sig = _b64url_decode(sig_b64)
    if not hmac.compare_digest(expected_sig, actual_sig):
        raise AuthError("invalid JWT signature")

    ts = time.time() if now is None else float(now)
    if require_exp and "exp" not in payload:
        raise AuthError("missing required exp claim")
    if "exp" in payload:
        exp = payload["exp"]
        if not isinstance(exp, (int, float)) or isinstance(exp, bool):
            raise AuthError("invalid exp claim")
        if ts > float(exp) + leeway:
            raise AuthError("JWT has expired")
    if "nbf" in payload:
        nbf = payload["nbf"]
        if not isinstance(nbf, (int, float)) or isinstance(nbf, bool):
            raise AuthError("invalid nbf claim")
        if ts + leeway < float(nbf):
            raise AuthError("JWT is not yet valid")
    if issuer is not None and payload.get("iss") != issuer:
        raise AuthError("JWT issuer mismatch")
    if audience is not None:
        aud = payload.get("aud")
        ok = (aud == audience) if isinstance(aud, str) else (isinstance(aud, list) and audience in aud)
        if not ok:
            raise AuthError("JWT audience mismatch")
    return payload


def _claim_lookup(payload: dict, claim_path: str):
    cur: object = payload
    for part in claim_path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _map_identity_to_role(raw: object, role_map: Mapping[str, str]) -> str:
    candidates: list[str] = []
    if isinstance(raw, str) and raw.strip():
        val = raw.strip()
        candidates.append(val)
        # Support GCP IAP identity header format: "accounts.google.com:alice@example.com"
        if ":" in val:
            tail = val.split(":", 1)[1].strip()
            if tail:
                candidates.append(tail)
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, str) and item.strip():
                candidates.append(item.strip())
    if not candidates:
        raise AuthError("missing caller role or identity")

    if role_map:
        for cand in candidates:
            if cand in role_map and role_map[cand].strip():
                return role_map[cand].strip()
        raise AuthError("caller identity is not mapped to any permitted role")

    if len(candidates) > 1 and isinstance(raw, list):
        raise AuthError("ambiguous multi-role claim without role_map")
    return candidates[0]


def extract_role_from_headers(
    headers: Mapping[str, str],
    auth: AuthConfig,
    *,
    now: float | None = None,
) -> str | None:
    """Resolve the verified server-bound caller role from HTTP headers."""
    if not auth.enabled:
        return None
    norm = {k.lower(): v for k, v in headers.items()}

    if auth.jwt_secret and auth.jwt_secret.strip():
        raw_auth = norm.get("authorization", "").strip()
        if not raw_auth.lower().startswith("bearer "):
            raise AuthError("missing Authorization: Bearer token")
        token = raw_auth[7:].strip()
        if not token:
            raise AuthError("empty Bearer token")
        payload = verify_hs256_jwt(
            token,
            auth.jwt_secret,
            issuer=auth.jwt_issuer,
            audience=auth.jwt_audience,
            require_exp=auth.jwt_require_exp,
            leeway=auth.leeway_seconds,
            now=now,
        )
        raw_claim = _claim_lookup(payload, auth.jwt_role_claim)
        return _map_identity_to_role(raw_claim, auth.role_map)

    assert auth.role_header is not None
    if auth.gateway_secret and auth.gateway_secret.strip():
        supplied_secret = norm.get(auth.gateway_secret_header.lower(), "")
        if not supplied_secret or not hmac.compare_digest(supplied_secret, auth.gateway_secret):
            raise AuthError("invalid or missing gateway secret header")
    raw_hdr = norm.get(auth.role_header.lower(), "").strip()
    if not raw_hdr:
        raise AuthError(f"missing required role header {auth.role_header!r}")
    return _map_identity_to_role(raw_hdr, auth.role_map)


class RoleBindingASGIApp:
    """ASGI 3.0 wrapper adding `/healthz` and per-request authenticated role binding to Streamable HTTP MCP."""

    def __init__(self, app, auth: AuthConfig | None = None, *, static_role: str | None = None):
        self.app = app
        self.auth = auth or AuthConfig()
        self.static_role = static_role.strip() if static_role and static_role.strip() else None

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if path == "/healthz" and scope.get("method", "GET").upper() == "GET":
            body = json.dumps(
                {
                    "status": "ok",
                    "transport": "streamable-http",
                    "auth_mode": "static" if self.static_role else self.auth.mode,
                }
            ).encode("utf-8")
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode("ascii")),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return

        resolved_role: str | None = self.static_role
        if not resolved_role and self.auth.enabled:
            headers = {
                k.decode("latin-1"): v.decode("latin-1")
                for k, v in scope.get("headers", [])
            }
            try:
                resolved_role = extract_role_from_headers(headers, self.auth)
            except AuthError as e:
                emit_cloud_log("WARNING", f"mcp.http.auth_failed: {e}", event="mcp.auth_failed", reason=str(e))
                body = json.dumps({"error": str(e)}).encode("utf-8")
                await send(
                    {
                        "type": "http.response.start",
                        "status": 401,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"www-authenticate", b"Bearer"),
                            (b"content-length", str(len(body)).encode("ascii")),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
                return

        if resolved_role:
            with request_role(resolved_role):
                await self.app(scope, receive, send)
        else:
            await self.app(scope, receive, send)
