"""CORS settings, write rate limiting, and client address resolution."""

from __future__ import annotations

import os
import threading
import time
from collections import deque
from collections.abc import Callable

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

WRITE_METHODS = frozenset({"POST", "DELETE"})


def cors_origins() -> list[str]:
    """Origins from CORS_ORIGINS (comma-separated). Empty means same-origin only."""
    raw = os.getenv("CORS_ORIGINS", "")
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def trust_proxy_headers() -> bool:
    """TRUST_PROXY_HEADERS: 'true', 'false', or 'auto' (the default).

    'auto' trusts X-Forwarded-For only when VERCEL is set, because Vercel's proxy
    sits in front of every request.
    """
    setting = os.getenv("TRUST_PROXY_HEADERS", "auto").strip().lower()
    if setting == "true":
        return True
    if setting == "false":
        return False
    return bool(os.getenv("VERCEL"))


class WriteRateLimiter:
    """Sliding window per client IP for write methods (design D5)."""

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
        """Record one write for ``ip``. Returns (allowed, retry_after_seconds)."""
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
        """Drop IPs whose recorded writes have all left the window."""
        for ip in list(self._hits):
            hits = self._hits[ip]
            self._expire(hits, now)
            if not hits:
                del self._hits[ip]


def client_ip(request: Request) -> str:
    """The first X-Forwarded-For entry when proxy headers are trusted, else the socket address."""
    if trust_proxy_headers():
        forwarded = request.headers.get("x-forwarded-for", "")
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    return request.client.host if request.client else "unknown"


def install_security(app: FastAPI, limiter: WriteRateLimiter | None = None) -> WriteRateLimiter:
    """Add CORS (only when origins are configured) and the write rate limit to ``app``."""
    origins = cors_origins()
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "DELETE"],
            allow_headers=["Content-Type", "Idempotency-Key"],
        )

    active = limiter or WriteRateLimiter()
    app.state.rate_limiter = active

    @app.middleware("http")
    async def write_rate_limit(request: Request, call_next: Callable) -> object:
        if request.method in WRITE_METHODS:
            current: WriteRateLimiter = request.app.state.rate_limiter
            allowed, retry_after = current.check(client_ip(request))
            if not allowed:
                return JSONResponse(
                    status_code=429,
                    headers={"Retry-After": str(retry_after)},
                    content={
                        "detail": "Too many changes in a short time. "
                        f"Please wait {retry_after} seconds and try again."
                    },
                )
        return await call_next(request)

    return active
