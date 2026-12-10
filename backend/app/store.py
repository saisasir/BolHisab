"""Backward-compatible storage facade delegating to SQLAlchemy core, migrations, and repos."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import IST, UNDO_WINDOW, resolve_database_url, resolve_db_path, storage_mode
from app.core.database import iso_ist, parse_stored_ist
from app.core.database import now_ist as _core_now_ist
from app.core.database import today_ist as _core_today_ist
from app.core.money import normalise_amount
from app.repositories import customer_repo
from app.services.ledger_service import (
    IdempotencyConflict,
    KeyAlreadyUndone,
    SaveRequest,
    SaveResult,
    TransactionNotFound,
    UndoResult,
    UndoWindowExpired,
    dashboard,
    list_customers,
    payload_hash,
    recent_transactions,
    save_transaction,
    undo_transaction,
)
from app.services.migration_service import ensure_database_ready


def now_ist() -> datetime:
    return _core_now_ist()


def today_ist() -> date:
    return now_ist().date()


def _today_fallback() -> date:
    return _core_today_ist()


def _url_for(path: str | None) -> str:
    if path is None:
        return resolve_database_url()
    if path.startswith("sqlite:") or path.startswith("postgresql"):
        return path
    return f"sqlite:///{Path(path).resolve().as_posix()}"


@contextmanager
def connect(path: str | None = None) -> Iterator[sqlite3.Connection]:
    """Open a migrated raw SQLite connection for backward-compatible callers/tests."""
    url = _url_for(path)
    ensure_database_ready(url)
    db_file = url.removeprefix("sqlite:///")
    conn = sqlite3.connect(db_file, timeout=5.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        if conn.in_transaction:
            conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def known_customer_names(db: Session, store_id: int = 1) -> list[str]:
    return customer_repo.known_names(db, store_id)


def balance_for(db: Session, customer_id: int, store_id: int = 1) -> Any:
    from app.core.money import paise_to_decimal

    return paise_to_decimal(customer_repo.balance_paise_for(db, store_id, customer_id))


__all__ = [
    "IST",
    "IdempotencyConflict",
    "KeyAlreadyUndone",
    "SaveRequest",
    "SaveResult",
    "TransactionNotFound",
    "UNDO_WINDOW",
    "UndoResult",
    "UndoWindowExpired",
    "balance_for",
    "connect",
    "dashboard",
    "iso_ist",
    "known_customer_names",
    "list_customers",
    "normalise_amount",
    "now_ist",
    "parse_stored_ist",
    "payload_hash",
    "recent_transactions",
    "resolve_db_path",
    "save_transaction",
    "storage_mode",
    "today_ist",
    "undo_transaction",
]
