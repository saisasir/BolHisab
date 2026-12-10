"""Health check route."""

from __future__ import annotations

from fastapi import APIRouter

from app.core.config import resolve_database_url, storage_mode

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "app": "BolHisab",
        "storage_mode": storage_mode(resolve_database_url()),
    }
