"""Password hashing, JWT session tokens, CORS, and write rate limiting."""

from __future__ import annotations

import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import (
    cors_origins,
    jwt_algorithm,
    jwt_secret,
    token_expire_minutes,
    trust_proxy_headers,
)

WRITE_METHODS = frozenset({"POST", "PATCH", "PUT", "DELETE"})


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt."""
    salt = bcrypt.gensalt(rounds=12)
    hashed = bcrypt.hashpw(password.encode("utf-8"), salt)
    return hashed.decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    if not password or not password_hash:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(
    user_id: int,
    email: str,
    expires_delta: timedelta | None = None,
    jti: str | None = None,
) -> tuple[str, str, datetime]:
    """Issue a signed JWT access token with unique jti and return (token, jti, expires_at)."""
    now = datetime.now(timezone.utc)
    delta = expires_delta or timedelta(minutes=token_expire_minutes())
    expires_at = now + delta
    token_jti = jti or uuid.uuid4().hex
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "email": email,
        "jti": token_jti,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    token = jwt.encode(payload, jwt_secret(), algorithm=jwt_algorithm())
    return str(token), token_jti, expires_at


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and validate a JWT access token requiring sub, jti, and exp."""
    decoded = jwt.decode(
        token,
        jwt_secret(),
        algorithms=[jwt_algorithm()],
        options={"require": ["sub", "jti", "exp"]},
    )
    return dict(decoded)


class WriteRateLimiter:
    """Sliding window per client IP for write methods."""

    def __init__(
        self,
        limit: int = 60,
        window_s: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.limit = limit
        self.window_s = window_s
        self._clock = clock
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = {}

    def check(self, ip: str) -> tuple[bool, int]:
        now = self._clock()
        with self._lock:
            if len(self._hits) > 1000:
                self._prune(now)
            hits = self._hits.setdefault(ip, deque())
            self._expire(hits, now)
            if len(hits) >= self.limit:
                retry_after = max(1, int(self.window_s - (now - hits[0])) + 1)
                return False, retry_after
            hits.append(now)
            return True, 0

    def _expire(self, hits: deque[float], now: float) -> None:
        while hits and now - hits[0] >= self.window_s:
            hits.popleft()

    def _prune(self, now: float) -> None:
        for ip in list(self._hits):
            hits = self._hits[ip]
            self._expire(hits, now)
            if not hits:
                del self._hits[ip]


def client_ip(request: Request) -> str:
    if trust_proxy_headers():
        forwarded = request.headers.get("x-forwarded-for", "")
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    return request.client.host if request.client else "unknown"


def install_security(app: FastAPI, limiter: WriteRateLimiter | None = None) -> WriteRateLimiter:
    """Install CORS (when origins configured) and write rate limiting middleware."""
    origins = cors_origins()
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
            allow_headers=["Content-Type", "Idempotency-Key", "Authorization", "X-Store-Id"],
        )

    active = limiter or WriteRateLimiter()
    app.state.rate_limiter = active

    @app.middleware("http")
    async def write_rate_limit(request: Request, call_next: Callable[..., Any]) -> object:
        if request.method in WRITE_METHODS:
            current: WriteRateLimiter = request.app.state.rate_limiter
            allowed, retry_after = current.check(client_ip(request))
            if not allowed:
                return JSONResponse(
                    status_code=429,
                    headers={"Retry-After": str(retry_after)},
                    content={
                        "detail": "Too many changes in a short time. "
                        f"Please wait {retry_after} seconds and try again.",
                        "error_code": "RATE_LIMITED",
                        "params": {"retry_after": retry_after},
                    },
                )
        return await call_next(request)

    return active
