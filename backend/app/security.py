"""Backward-compatible re-export of security primitives."""

from __future__ import annotations

from app.core.security import (
    WriteRateLimiter,
    client_ip,
    cors_origins,
    install_security,
    trust_proxy_headers,
)

__all__ = [
    "WriteRateLimiter",
    "client_ip",
    "cors_origins",
    "install_security",
    "trust_proxy_headers",
]
