"""Pluggable speech-to-text provider interface and Phase 1 capability metadata."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.core.config import SUPPORTED_LOCALES


@dataclass(frozen=True)
class TranscriptResult:
    text: str
    detected_language: str
    confidence: float | None = None
    provider: str = "browser-web-speech"


class STTProvider(Protocol):
    """Contract for server-side STT adapters (integrated in Phase 7)."""

    name: str

    def supports_auto_detect(self) -> bool: ...

    def transcribe(
        self,
        audio_bytes: bytes,
        mime_type: str,
        language_hint: str = "auto",
    ) -> TranscriptResult: ...


class BrowserDelegatedSTTProvider:
    """Phase 1 placeholder indicating transcription currently runs client-side or via text."""

    name = "browser-web-speech"

    def supports_auto_detect(self) -> bool:
        return False

    def transcribe(
        self,
        audio_bytes: bytes,
        mime_type: str,
        language_hint: str = "auto",
    ) -> TranscriptResult:
        raise NotImplementedError(
            "Server-side audio transcription provider is scheduled for Phase 7. "
            "Use browser Web Speech API or manual command input."
        )


def get_stt_capabilities() -> dict[str, object]:
    """Report honest Phase 1 speech recognition support status."""
    return {
        "active_provider": "browser-web-speech",
        "server_transcription_enabled": False,
        "auto_detect_supported": False,
        "manual_text_fallback": True,
        "locales": [
            {
                "locale": loc,
                "ui_shell_status": "complete" if loc == "en-IN" else "shell_baseline",
                "command_parser_status": (
                    "verified"
                    if loc == "en-IN"
                    else ("partial_keywords" if loc == "hi-IN" else "text_fallback_only")
                ),
                "browser_stt_note": "Dependent on client browser/OS Web Speech support.",
            }
            for loc in SUPPORTED_LOCALES
        ],
    }
