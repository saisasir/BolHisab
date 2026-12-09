"""SQLite storage: connections, schema migration, balances, saves and undo.

Writes run inside ``BEGIN IMMEDIATE`` so two saves that arrive together take
the database write lock one after another. The connection runs in autocommit
mode, and this module starts and ends every write transaction explicitly.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
IST = timezone(timedelta(hours=5, minutes=30))
UNDO_WINDOW = timedelta(seconds=30)
SCHEMA_VERSION = 2
CENT = Decimal("0.01")

_schema_lock = threading.Lock()
_schema_done: set[str] = set()


class IdempotencyConflict(Exception):
    """The same idempotency key was sent with a different payload (design D3)."""


class KeyAlreadyUndone(Exception):
    """The idempotency key belongs to a transaction that was undone."""


class TransactionNotFound(Exception):
    """No transaction has this id, so it was never saved or was already undone."""


class UndoWindowExpired(Exception):
    """The transaction is older than the 30 second undo window (design D4)."""


@dataclass(frozen=True)
class SaveRequest:
    kind: str
    amount: Decimal
    customer: str | None
    note: str


@dataclass(frozen=True)
class SaveResult:
    transaction_id: int
    kind: str
    amount: Decimal
    customer: str | None
    balance: Decimal | None
    created_at: str
    replayed: bool
    customer_is_new: bool


@dataclass(frozen=True)
class UndoResult:
    deleted_id: int
    customer: str | None
    balance: Decimal | None


# ---------------------------------------------------------------------------
# Paths, storage mode and time helpers
# ---------------------------------------------------------------------------


def resolve_db_path() -> str:
    """Pick the database file. Nothing is created here (no import-time side effects)."""
    explicit = os.getenv("DATABASE_PATH")
    if explicit:
        return explicit
    if os.getenv("VERCEL"):
        return "/tmp/bolhisab.db"
    return str(BACKEND_DIR / "data" / "bolhisab.db")


def storage_mode(path: str) -> str:
    """'ephemeral' for paths under /tmp (Vercel), otherwise 'persistent'."""
    normalised = path.replace("\\", "/")
    return "ephemeral" if normalised == "/tmp" or normalised.startswith("/tmp/") else "persistent"


def now_ist() -> datetime:
    return datetime.now(IST)


def today_ist() -> date:
    return now_ist().date()


def iso_ist(moment: datetime) -> str:
    """Format a datetime as IST with a millisecond precision and offset."""
    return moment.astimezone(IST).isoformat(timespec="milliseconds")


def parse_stored(value: str) -> datetime:
    """Read a stored timestamp. Round 2 rows have no offset, so they are read as IST."""
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=IST)
    return parsed


def normalise_amount(value: Decimal | float | str) -> Decimal:
    """Round to 2 decimals with ROUND_HALF_UP. Never goes through float arithmetic."""
    source = value if isinstance(value, Decimal) else Decimal(str(value))
    return source.quantize(CENT, rounding=ROUND_HALF_UP)


def payload_hash(kind: str, customer: str | None, amount: Decimal | float | str, note: str) -> str:
    """Stable hash of the fields that make a save unique, used to detect key reuse."""
    canonical = json.dumps(
        {
            "kind": kind,
            "customer": (customer or "").strip().lower(),
            "amount": str(normalise_amount(amount)),
            "note": note,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _money(value: Any) -> Decimal:
    return normalise_amount(Decimal(str(value)))


# ---------------------------------------------------------------------------
# Connections and schema
# ---------------------------------------------------------------------------


@contextmanager
def connect(path: str | None = None) -> Iterator[sqlite3.Connection]:
    """Open a connection, commit on success, roll back on error, and always close it."""
    db_path = path or resolve_db_path()
    ensure_schema(db_path)
    conn = sqlite3.connect(db_path, timeout=5, isolation_level=None)
    conn.row_factory = sqlite3.Row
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


def ensure_schema(path: str) -> None:
    """Create or migrate the schema once per path. Existing rows are not rewritten."""
    with _schema_lock:
        if path in _schema_done:
            return
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        conn = sqlite3.connect(path, timeout=5, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS customers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    phone TEXT DEFAULT ''
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS transactions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id INTEGER,
                    kind TEXT NOT NULL,
                    amount REAL NOT NULL,
                    note TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(customer_id) REFERENCES customers(id)
                )
                """
            )
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            count = conn.execute("SELECT COUNT(*) AS n FROM customers").fetchone()["n"]
            if version == 0 and count == 0:
                _seed_demo_data(conn)
            try:
                conn.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS ux_customers_name_nocase "
                    "ON customers(name COLLATE NOCASE)"
                )
            except sqlite3.IntegrityError as exc:
                raise RuntimeError(
                    "Cannot add the unique customer-name index because two customers differ "
                    "only by letter case. Merge them in the database, then restart."
                ) from exc
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS idempotency_keys (
                    key TEXT PRIMARY KEY,
                    payload_hash TEXT NOT NULL,
                    transaction_id INTEGER,
                    saved_at TEXT NOT NULL,
                    undone INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()
        _schema_done.add(path)


def _seed_demo_data(conn: sqlite3.Connection) -> None:
    """Demo customers and history, written only into an empty new database."""
    conn.executemany("INSERT INTO customers(name) VALUES(?)", [
        ("Ramesh",), ("Suresh",), ("Priya",), ("Anita",), ("Kiran",),
    ])
    ids = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM customers")}
    now = iso_ist(now_ist())
    seed = [
        (ids["Ramesh"], "credit", 1200, "Groceries on credit", now),
        (ids["Ramesh"], "payment", 450, "Payment received", now),
        (ids["Suresh"], "credit", 800, "Household items", now),
        (ids["Priya"], "credit", 350, "Snacks and essentials", now),
        (ids["Priya"], "payment", 100, "Part payment", now),
        (ids["Anita"], "credit", 500, "Monthly supplies", now),
        (None, "expense", 650, "Vegetable stock", now),
    ]
    conn.executemany(
        "INSERT INTO transactions(customer_id, kind, amount, note, created_at) VALUES(?,?,?,?,?)",
        seed,
    )


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


def known_customer_names(conn: sqlite3.Connection) -> list[str]:
    return [str(r["name"]) for r in conn.execute("SELECT name FROM customers ORDER BY name")]


def balance_for(conn: sqlite3.Connection, customer_id: int) -> Decimal:
    row = conn.execute(
        """
        SELECT ROUND(COALESCE(SUM(CASE WHEN kind='credit' THEN amount
                                       WHEN kind='payment' THEN -amount END), 0), 2)
               AS balance
        FROM transactions WHERE customer_id = ?
        """,
        (customer_id,),
    ).fetchone()
    return _money(row["balance"])


def list_customers(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT c.id, c.name, c.phone,
               ROUND(COALESCE(SUM(CASE WHEN t.kind='credit' THEN t.amount
                                       WHEN t.kind='payment' THEN -t.amount END), 0), 2) AS balance
        FROM customers c
        LEFT JOIN transactions t ON t.customer_id = c.id
        GROUP BY c.id
        ORDER BY c.name
        """
    ).fetchall()
    return [
        {"id": r["id"], "name": r["name"], "phone": r["phone"], "balance": _money(r["balance"])}
        for r in rows
    ]


def dashboard(conn: sqlite3.Connection, today: date) -> dict[str, Decimal]:
    day = today.isoformat()
    row = conn.execute(
        """
        SELECT
          ROUND(COALESCE(SUM(CASE WHEN kind='credit' THEN amount
                                  WHEN kind='payment' THEN -amount END), 0), 2) AS outstanding,
          ROUND(COALESCE(SUM(CASE WHEN kind='payment'
                                   AND substr(created_at,1,10)=? THEN amount END), 0), 2)
            AS collected,
          ROUND(COALESCE(SUM(CASE WHEN kind='credit' AND substr(created_at,1,10)=?
                                  THEN amount END), 0), 2) AS credit,
          ROUND(COALESCE(SUM(CASE WHEN kind='expense' AND substr(created_at,1,10)=?
                                  THEN amount END), 0), 2) AS expenses
        FROM transactions
        """,
        (day, day, day),
    ).fetchone()
    return {
        "total_outstanding": _money(row["outstanding"]),
        "collected_today": _money(row["collected"]),
        "credit_today": _money(row["credit"]),
        "expenses_today": _money(row["expenses"]),
    }


# ---------------------------------------------------------------------------
# Writes
# ---------------------------------------------------------------------------


def save_transaction(
    conn: sqlite3.Connection,
    req: SaveRequest,
    key: str | None,
    payload_hash_value: str,
    now: datetime,
) -> SaveResult:
    """Store one transaction. With a key, a repeat returns the stored row and stores nothing."""
    amount = normalise_amount(req.amount)
    customer = req.customer.strip() if req.customer else None
    if req.kind == "expense" and customer:
        raise ValueError("An expense cannot have a customer.")
    if req.kind in ("credit", "payment") and not customer:
        raise ValueError("A credit or payment needs a customer.")

    conn.execute("BEGIN IMMEDIATE")
    try:
        if key is not None:
            prior = conn.execute(
                "SELECT payload_hash, transaction_id, undone FROM idempotency_keys WHERE key = ?",
                (key,),
            ).fetchone()
            if prior is not None:
                if prior["payload_hash"] != payload_hash_value:
                    raise IdempotencyConflict(key)
                if prior["undone"]:
                    raise KeyAlreadyUndone(key)
                stored = conn.execute(
                    "SELECT id, customer_id, kind, amount, created_at "
                    "FROM transactions WHERE id = ?",
                    (prior["transaction_id"],),
                ).fetchone()
                if stored is None:
                    raise TransactionNotFound(key)
                stored_customer = stored["customer_id"]
                balance = balance_for(conn, stored_customer) if stored_customer else None
                conn.execute("COMMIT")
                return SaveResult(
                    transaction_id=stored["id"],
                    kind=stored["kind"],
                    amount=_money(stored["amount"]),
                    customer=customer,
                    balance=balance,
                    created_at=stored["created_at"],
                    replayed=True,
                    customer_is_new=False,
                )

        customer_id: int | None = None
        customer_is_new = False
        if customer:
            existing = conn.execute(
                "SELECT id FROM customers WHERE name = ? COLLATE NOCASE", (customer,)
            ).fetchone()
            if existing is not None:
                customer_id = existing["id"]
            else:
                cursor = conn.execute("INSERT INTO customers(name) VALUES(?)", (customer,))
                customer_id = cursor.lastrowid
                customer_is_new = True

        created_at = iso_ist(now)
        cursor = conn.execute(
            "INSERT INTO transactions(customer_id, kind, amount, note, created_at) "
            "VALUES(?,?,?,?,?)",
            (customer_id, req.kind, float(amount), req.note, created_at),
        )
        transaction_id = int(cursor.lastrowid or 0)
        if key is not None:
            conn.execute(
                "INSERT INTO idempotency_keys(key, payload_hash, transaction_id, saved_at, undone) "
                "VALUES(?,?,?,?,0)",
                (key, payload_hash_value, transaction_id, created_at),
            )
        balance = balance_for(conn, customer_id) if customer_id is not None else None
        conn.execute("COMMIT")
        return SaveResult(
            transaction_id=transaction_id,
            kind=req.kind,
            amount=amount,
            customer=customer,
            balance=balance,
            created_at=created_at,
            replayed=False,
            customer_is_new=customer_is_new,
        )
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def undo_transaction(conn: sqlite3.Connection, tx_id: int, now: datetime) -> UndoResult:
    """Delete a transaction saved within the last 30 seconds and mark its key as undone."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            """
            SELECT t.id, t.customer_id, t.created_at, c.name AS customer_name
            FROM transactions t LEFT JOIN customers c ON c.id = t.customer_id
            WHERE t.id = ?
            """,
            (tx_id,),
        ).fetchone()
        if row is None:
            raise TransactionNotFound(str(tx_id))
        if now - parse_stored(row["created_at"]) > UNDO_WINDOW:
            raise UndoWindowExpired(str(tx_id))
        customer_id = row["customer_id"]
        conn.execute("DELETE FROM transactions WHERE id = ?", (tx_id,))
        conn.execute(
            "UPDATE idempotency_keys SET undone = 1, transaction_id = NULL "
            "WHERE transaction_id = ?",
            (tx_id,),
        )
        balance = balance_for(conn, customer_id) if customer_id is not None else None
        conn.execute("COMMIT")
        return UndoResult(
            deleted_id=tx_id,
            customer=row["customer_name"],
            balance=balance,
        )
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def recent_transactions(conn: sqlite3.Connection, limit: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT t.id, t.customer_id, t.kind, t.amount, t.note, t.created_at,
               c.name AS customer_name
        FROM transactions t LEFT JOIN customers c ON c.id = t.customer_id
        ORDER BY t.id DESC LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [
        {
            "id": r["id"],
            "customer_id": r["customer_id"],
            "customer_name": r["customer_name"],
            "kind": r["kind"],
            "amount": float(normalise_amount(Decimal(str(r["amount"])))),
            "note": r["note"],
            "created_at": r["created_at"],
        }
        for r in rows
    ]
