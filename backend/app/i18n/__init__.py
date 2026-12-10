"""Backend localization loader with strict English (en-IN) fallback."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.core.config import DEFAULT_DISPLAY_LANGUAGE, SUPPORTED_LOCALES

LOCALES_DIR = Path(__file__).resolve().parent / "locales"


def resolve_locale(requested: str | None) -> str:
    """Match an exact or prefix BCP-47 locale against supported locales, else 'en-IN'."""
    if not requested:
        return DEFAULT_DISPLAY_LANGUAGE
    candidate = requested.split(",")[0].split(";")[0].strip()
    if candidate in SUPPORTED_LOCALES:
        return candidate
    prefix = candidate.split("-")[0].lower()
    for supported in SUPPORTED_LOCALES:
        if supported.split("-")[0].lower() == prefix:
            return supported
    return DEFAULT_DISPLAY_LANGUAGE


@lru_cache(maxsize=16)
def load_catalog(locale: str) -> dict[str, str]:
    path = LOCALES_DIR / f"{locale}.json"
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {str(k): str(v) for k, v in raw.items()}


def translate(locale: str | None, key: str, **params: Any) -> str:
    """Format a localized backend string, falling back to en-IN if key is absent."""
    target = resolve_locale(locale)
    catalog = load_catalog(target)
    template = catalog.get(key)
    if template is None:
        template = load_catalog(DEFAULT_DISPLAY_LANGUAGE).get(key, key)
    try:
        return template.format(**params)
    except (KeyError, ValueError):
        return template
