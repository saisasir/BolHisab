"""SQLAlchemy 2.0 engine management, SQLite pragmas, and session context helpers."""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.core.config import IST, is_sqlite_url, resolve_database_url

_engine_lock = threading.Lock()
_engines: dict[str, Engine] = {}


def now_ist() -> datetime:
    return datetime.now(IST)


def today_ist() -> date:
    return now_ist().date()


def iso_ist(moment: datetime) -> str:
    """Format a datetime as IST with millisecond precision and +05:30 offset."""
    return moment.astimezone(IST).isoformat(timespec="milliseconds")


def parse_stored_ist(value: str) -> datetime:
    """Parse an ISO timestamp string; naive legacy Round 2 values default to IST."""
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=IST)
    return parsed


def _configure_sqlite_connection(dbapi_conn: Any, _connection_record: Any) -> None:
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.close()


def get_engine(database_url: str | None = None) -> Engine:
    """Return a cached SQLAlchemy Engine for ``database_url``."""
    url = database_url or resolve_database_url()
    with _engine_lock:
        existing = _engines.get(url)
        if existing is not None:
            return existing

        connect_args: dict[str, Any] = {}
        engine_kwargs: dict[str, Any] = {"future": True}
        if is_sqlite_url(url):
            db_file = url.removeprefix("sqlite:///")
            if db_file and db_file != ":memory:":
                parent = os.path.dirname(db_file)
                if parent:
                    Path(parent).mkdir(parents=True, exist_ok=True)
            connect_args = {"check_same_thread": False, "timeout": 5.0}
            engine_kwargs["poolclass"] = NullPool
        else:
            engine_kwargs["pool_pre_ping"] = True

        engine = create_engine(
            url,
            connect_args=connect_args,
            **engine_kwargs,
        )
        if is_sqlite_url(url):
            event.listen(engine, "connect", _configure_sqlite_connection)
        _engines[url] = engine
        return engine


def dispose_engines() -> None:
    """Dispose cached engines (useful in tests when swapping temp DB paths)."""
    with _engine_lock:
        for engine in _engines.values():
            engine.dispose()
        _engines.clear()


def create_session_factory(database_url: str | None = None) -> sessionmaker[Session]:
    engine = get_engine(database_url)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


@contextmanager
def session_scope(database_url: str | None = None) -> Iterator[Session]:
    """Open a session, run migrations if needed, commit on success, rollback on error."""
    from app.services.migration_service import ensure_database_ready

    url = database_url or resolve_database_url()
    ensure_database_ready(url)
    factory = create_session_factory(url)
    session = factory()
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()
