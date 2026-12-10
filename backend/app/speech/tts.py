"""Pluggable text-to-speech provider interface and Phase 1 capability metadata."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.core.config import SUPPORTED_LOCALES


@dataclass(frozen=True)
class SpeechResult:
    audio_bytes: bytes
    mime_type: str
    locale: str
    provider: str


class TTSProvider(Protocol):
    """Contract for server-side TTS adapters (integrated in Phase 7)."""

    name: str

    def synthesize(self, text: str, locale: str) -> SpeechResult: ...


class BrowserDelegatedTTSProvider:
    """Phase 1 placeholder indicating speech synthesis currently delegates to browser."""

    name = "browser-speech-synthesis"

    def synthesize(self, text: str, locale: str) -> SpeechResult:
        raise NotImplementedError(
            "Server-side TTS synthesis is scheduled for Phase 7. "
            "Browser speechSynthesis or visual text display is used."
        )


def get_tts_capabilities() -> dict[str, object]:
    return {
        "active_provider": "browser-speech-synthesis",
        "server_tts_enabled": False,
        "supported_locales": list(SUPPORTED_LOCALES),
    }
