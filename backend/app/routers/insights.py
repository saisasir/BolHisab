"""Read-only shop insights."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.dependencies import StoreContext, get_db, get_store_context
from app.services import summary_service

router = APIRouter(prefix="/api/v1/insights", tags=["insights"])


class SummaryRequest(BaseModel):
    language: str = "en"


@router.post("/daily-summary")
def daily_summary(
    payload: SummaryRequest,
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return summary_service.daily_summary(db, store_id=ctx.store_id, language=payload.language)
