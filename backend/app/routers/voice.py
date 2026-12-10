"""Voice and speech provider capability routes."""

from __future__ import annotations

from fastapi import APIRouter

from app.core.config import SUPPORTED_LOCALES, VOICE_INPUT_OPTIONS
from app.speech import get_stt_capabilities, get_tts_capabilities

router = APIRouter(prefix="/api/v1/voice", tags=["voice"])


@router.get("/capabilities")
def voice_capabilities() -> dict[str, object]:
    return {
        "supported_locales": list(SUPPORTED_LOCALES),
        "voice_input_options": list(VOICE_INPUT_OPTIONS),
        "stt": get_stt_capabilities(),
        "tts": get_tts_capabilities(),
    }
