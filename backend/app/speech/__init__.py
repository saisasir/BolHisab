"""Modular speech-to-text and text-to-speech provider abstractions."""

from __future__ import annotations

from app.speech.stt import STTProvider, TranscriptResult, get_stt_capabilities
from app.speech.tts import SpeechResult, TTSProvider, get_tts_capabilities

__all__ = [
    "STTProvider",
    "SpeechResult",
    "TTSProvider",
    "TranscriptResult",
    "get_stt_capabilities",
    "get_tts_capabilities",
]
