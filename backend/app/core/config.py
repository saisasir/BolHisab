"""Centralized application configuration, runtime security checks, and locale constants."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from datetime import timedelta, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
IST = timezone(timedelta(hours=5, minutes=30))
UNDO_WINDOW = timedelta(seconds=30)

SUPPORTED_LOCALES: tuple[str, ...] = (
    "en-IN",
    "hi-IN",
    "te-IN",
    "ta-IN",
    "kn-IN",
    "mr-IN",
    "gu-IN",
    "bn-IN",
    "ml-IN",
    "pa-IN",
    "or-IN",
)
VOICE_INPUT_OPTIONS: tuple[str, ...] = ("auto", *SUPPORTED_LOCALES)

DEFAULT_DISPLAY_LANGUAGE = "en-IN"
DEFAULT_VOICE_INPUT_LANGUAGE = "auto"
DEFAULT_VOICE_RESPONSE_LANGUAGE = "en-IN"

_INSECURE_SECRET_VALUES = frozenset(
    {
        "change-me",
        "change-me-in-production",
        "changeme",
        "secret",
        "dev-secret",
        "bolhisab-secret",
        "default",
        "password",
    }
)
MIN_PRODUCTION_SECRET_LEN = 32

# Process-local ephemeral fallback strictly for development/test mode.
_EPHEMERAL_JWT_SECRET = secrets.token_urlsafe(32)


class InsecureConfigurationError(RuntimeError):
    """Raised when production configuration violates fail-secure security rules."""


def app_env() -> str:
    """Resolve runtime environment: 'production', 'test', or 'development'."""
    explicit = (os.getenv("BOLHISAB_ENV") or os.getenv("APP_ENV") or "").strip().lower()
    if explicit in ("prod", "production"):
        return "production"
    if explicit in ("test", "testing"):
        return "test"
    if explicit in ("dev", "development"):
        return "development"
    if os.getenv("VERCEL"):
        return "production"
    if os.getenv("PYTEST_CURRENT_TEST"):
        return "test"
    return "development"


def is_production() -> bool:
    return app_env() == "production"


def resolve_db_path() -> str:
    """Resolve SQLite path dynamically from environment variables."""
    explicit = os.getenv("DATABASE_PATH")
    if explicit:
        return explicit
    if os.getenv("VERCEL"):
        return "/tmp/bolhisab.db"
    return str(BACKEND_DIR / "data" / "bolhisab.db")


def resolve_database_url() -> str:
    """Return SQLAlchemy database URL (PostgreSQL if DATABASE_URL set, else SQLite)."""
    explicit_url = os.getenv("DATABASE_URL", "").strip()
    if explicit_url:
        for prefix in ("postgres://", "postgresql://"):  # Neon and Heroku style URLs
            if explicit_url.startswith(prefix):
                return "postgresql+psycopg://" + explicit_url[len(prefix):]
        return explicit_url
    db_path = Path(resolve_db_path()).resolve()
    return f"sqlite:///{db_path.as_posix()}"


def is_sqlite_url(url: str) -> bool:
    return url.startswith("sqlite:")


def storage_mode(url_or_path: str | None = None) -> str:
    """Report 'ephemeral' for /tmp SQLite, 'postgres' for PostgreSQL, else 'persistent'."""
    target = url_or_path or resolve_database_url()
    if target.startswith("postgresql"):
        return "postgres"
    raw_db_path = resolve_db_path().replace("\\", "/")
    if not os.getenv("DATABASE_URL") and (
        raw_db_path == "/tmp" or raw_db_path.startswith("/tmp/")
    ):
        return "ephemeral"
    path_part = target.removeprefix("sqlite:///").replace("\\", "/")
    if path_part == "/tmp" or path_part.startswith("/tmp/"):
        return "ephemeral"
    return "persistent"


def cors_origins() -> list[str]:
    raw = os.getenv("CORS_ORIGINS", "")
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def trust_proxy_headers() -> bool:
    setting = os.getenv("TRUST_PROXY_HEADERS", "auto").strip().lower()
    if setting == "true":
        return True
    if setting == "false":
        return False
    return bool(os.getenv("VERCEL"))


def _configured_jwt_secret() -> str:
    return (os.getenv("BOLHISAB_JWT_SECRET") or os.getenv("JWT_SECRET") or "").strip()


def _validate_secret_strength(secret: str) -> None:
    if not secret:
        raise InsecureConfigurationError(
            "BOLHISAB_JWT_SECRET must be configured in production."
        )
    if len(secret) < MIN_PRODUCTION_SECRET_LEN or secret.lower() in _INSECURE_SECRET_VALUES:
        raise InsecureConfigurationError(
            "BOLHISAB_JWT_SECRET is too weak or uses a placeholder value."
        )


def jwt_secret() -> str:
    configured = _configured_jwt_secret()
    if is_production():
        _validate_secret_strength(configured)
        return configured
    return configured or _EPHEMERAL_JWT_SECRET


def jwt_algorithm() -> str:
    return "HS256"


def token_expire_minutes() -> int:
    raw = os.getenv("JWT_EXPIRE_MINUTES", "10080")
    try:
        return max(5, int(raw))
    except ValueError:
        return 10080


def allow_legacy_compat() -> bool:
    """Legacy unauthenticated /api/* fallback is strictly forbidden in production."""
    if is_production():
        return False
    return os.getenv("ALLOW_LEGACY_COMPAT", "true").strip().lower() != "false"


def validate_runtime_security() -> None:
    """Fail closed at startup if explicit production mode has unsafe settings."""
    explicit_prod = (os.getenv("BOLHISAB_ENV") or os.getenv("APP_ENV") or "").strip().lower() in (
        "prod",
        "production",
    )
    if not explicit_prod:
        return
    _validate_secret_strength(_configured_jwt_secret())
    if os.getenv("ALLOW_LEGACY_COMPAT", "").strip().lower() == "true":
        raise InsecureConfigurationError(
            "ALLOW_LEGACY_COMPAT=true is forbidden when BOLHISAB_ENV=production."
        )


def default_store_name() -> str:
    return os.getenv("DEFAULT_STORE_NAME", "Sai's General Store").strip() or "Sai's General Store"


@dataclass(frozen=True)
class Settings:
    app_env: str
    database_url: str
    database_path: str
    storage_mode: str
    cors_origins: list[str]
    trust_proxy_headers: bool
    jwt_secret: str
    jwt_algorithm: str
    token_expire_minutes: int
    allow_legacy_compat: bool
    default_store_name: str


def get_settings() -> Settings:
    url = resolve_database_url()
    return Settings(
        app_env=app_env(),
        database_url=url,
        database_path=resolve_db_path(),
        storage_mode=storage_mode(url),
        cors_origins=cors_origins(),
        trust_proxy_headers=trust_proxy_headers(),
        jwt_secret=jwt_secret(),
        jwt_algorithm=jwt_algorithm(),
        token_expire_minutes=token_expire_minutes(),
        allow_legacy_compat=allow_legacy_compat(),
        default_store_name=default_store_name(),
    )
