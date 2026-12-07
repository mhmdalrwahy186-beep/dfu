"""Authentication, authorisation, rate limiting and login alerts.

Two auth modes:
* ``firebase`` — the frontend signs in with Firebase Authentication and sends
  the ID token; the backend verifies it with firebase-admin (signature,
  expiry, revocation). Role = custom claim ``role`` (admin/viewer), or the
  email is in ADMIN_EMAILS / VIEWER_EMAILS. Anyone else is denied — public
  sign-ups get no access.
* ``local`` — single-machine use: long random bearer tokens whose SHA-256
  hashes are configured (tokens themselves are never stored).
"""
from __future__ import annotations

import hashlib
import hmac
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Callable

from fastapi import Depends, HTTPException, Request, status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.core.timeutils import iso, utcnow


@dataclass
class Principal:
    subject: str
    role: str  # admin / viewer
    email: str | None = None
    method: str = "local"

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def label(self) -> str:
        return self.email or self.subject


def sha256_hex(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _bearer(request: Request) -> str | None:
    h = request.headers.get("authorization", "")
    if h.lower().startswith("bearer "):
        return h[7:].strip() or None
    return None


def client_ip(request: Request) -> str:
    # Do not trust X-Forwarded-For unless explicitly behind a trusted proxy.
    return request.client.host if request.client else "unknown"


class Authenticator:
    def __init__(self, settings, db, on_new_login: Callable[[Principal, str], None] | None = None,
                 verify_firebase: Callable[[str], dict] | None = None):
        self.s = settings
        self.db = db
        self.on_new_login = on_new_login
        self._verify_firebase = verify_firebase

    def authenticate_token(self, token: str) -> Principal | None:
        if self.s.auth_mode == "local":
            digest = sha256_hex(token)
            if self.s.local_admin_token_sha256 and hmac.compare_digest(digest, self.s.local_admin_token_sha256):
                return Principal("local-admin", "admin", method="local")
            if self.s.local_viewer_token_sha256 and hmac.compare_digest(digest, self.s.local_viewer_token_sha256):
                return Principal("local-viewer", "viewer", method="local")
            return None
        verify = self._verify_firebase
        if verify is None:
            from app.firebase.sync import verify_id_token as verify
        try:
            claims = verify(token)
        except Exception:
            return None
        email = (claims.get("email") or "").lower() or None
        role = claims.get("role")
        if role not in ("admin", "viewer"):
            if email and email in [e.lower() for e in self.s.admin_emails] and claims.get("email_verified"):
                role = "admin"
            elif email and email in [e.lower() for e in self.s.viewer_emails] and claims.get("email_verified"):
                role = "viewer"
            else:
                return None
        return Principal(claims.get("uid") or claims.get("sub"), role, email, "firebase")

    def record_login(self, p: Principal, ip: str) -> None:
        row = self.db.one("SELECT 1 FROM known_logins WHERE subject=? AND ip=?", (p.subject, ip))
        if row:
            return
        self.db.execute("INSERT OR IGNORE INTO known_logins(subject,ip,first_seen) VALUES(?,?,?)", (p.subject, ip, iso(utcnow())))
        self.db.execute("INSERT INTO audit_logs(time,actor,action,target,ip,details) VALUES(?,?,?,?,?,?)",
                        (iso(utcnow()), p.label, "login_new_ip", p.role, ip, "{}"))
        if self.on_new_login:
            self.on_new_login(p, ip)


def get_auth(request: Request) -> Authenticator:
    return request.app.state.container.auth


async def current_principal(request: Request, auth: Authenticator = Depends(get_auth)) -> Principal:
    token = _bearer(request)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "authentication required",
                            headers={"WWW-Authenticate": "Bearer"})
    p = auth.authenticate_token(token)
    if p is None:
        auth.db.execute("INSERT INTO audit_logs(time,actor,action,target,ip,details) VALUES(?,?,?,?,?,?)",
                        (iso(utcnow()), "anonymous", "auth_failed", request.url.path, client_ip(request), "{}"))
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or unauthorised token",
                            headers={"WWW-Authenticate": "Bearer"})
    auth.record_login(p, client_ip(request))
    request.state.principal = p
    return p


async def require_admin(p: Principal = Depends(current_principal)) -> Principal:
    if not p.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "administrator role required")
    return p


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Token bucket per client IP (in-memory)."""

    def __init__(self, app, per_minute: int = 120, burst: int = 40, exempt: tuple[str, ...] = ("/api/health",)):
        super().__init__(app)
        self.rate = per_minute / 60.0
        self.burst = burst
        self.exempt = exempt
        self.buckets: dict[str, tuple[float, float]] = defaultdict(lambda: (float(burst), time.monotonic()))

    async def dispatch(self, request, call_next):
        if request.url.path in self.exempt or request.method == "OPTIONS":
            return await call_next(request)
        key = client_ip(request)
        tokens, last = self.buckets[key]
        now = time.monotonic()
        tokens = min(self.burst, tokens + (now - last) * self.rate)
        if tokens < 1:
            self.buckets[key] = (tokens, now)
            return JSONResponse({"detail": "rate limit exceeded"}, status_code=429, headers={"Retry-After": "5"})
        self.buckets[key] = (tokens - 1, now)
        return await call_next(request)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault("Cache-Control", "no-store")
        return resp
