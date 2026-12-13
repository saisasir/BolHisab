"""Safe database bootstrap and non-destructive Round 2/3 -> Phase 1 migration service."""

from __future__ import annotations

import os
import shutil
import sqlite3
import threading
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection

from alembic import command
from app.core.config import (
    BACKEND_DIR,
    DEFAULT_DISPLAY_LANGUAGE,
    DEFAULT_VOICE_INPUT_LANGUAGE,
    DEFAULT_VOICE_RESPONSE_LANGUAGE,
    default_store_name,
    is_sqlite_url,
    resolve_database_url,
)
from app.core.database import (
    dispose_engines,
    get_engine,
    iso_ist,
    now_ist,
    parse_stored_ist,
)
from app.core.money import to_paise

_migration_lock = threading.Lock()
_ready_markers: dict[str, tuple[int, int]] = {}


class MigrationVerificationError(RuntimeError):
    """Raised if post-migration verification detects any record or balance mismatch."""


def _alembic_config(database_url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def create_sqlite_backup(db_path: str) -> Path | None:
    """Create a timestamped SQLite backup before running schema migrations."""
    source = Path(db_path)
    if not source.exists() or source.stat().st_size == 0:
        return None
    stamp = now_ist().strftime("%Y%m%dT%H%M%S")
    backup_path = source.with_name(f"{source.name}.bak-{stamp}")
    counter = 1
    while backup_path.exists():
        backup_path = source.with_name(f"{source.name}.bak-{stamp}-{counter}")
        counter += 1

    src_conn = sqlite3.connect(str(source), timeout=5.0)
    dst_conn = sqlite3.connect(str(backup_path), timeout=5.0)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    return backup_path


def _file_marker(url: str) -> tuple[int, int] | None:
    if not is_sqlite_url(url):
        return (0, 0)
    db_file = Path(url.removeprefix("sqlite:///"))
    if not db_file.exists():
        return None
    stat = db_file.stat()
    return (stat.st_ino, stat.st_size)


def _seed_demo_data(conn: Connection, store_id: int) -> None:
    """Seed initial demo customers, transactions, and ledger entries for a fresh DB."""
    now_str = iso_ist(now_ist())
    names = ["Ramesh", "Suresh", "Priya", "Anita", "Kiran"]
    for idx, name in enumerate(names, start=1):
        conn.execute(
            text(
                "INSERT INTO customers "
                "(store_id, customer_code, name, phone, account_type, status, "
                "created_at, updated_at) "
                "VALUES (:store_id, :customer_code, :name, '', 'individual', 'active', "
                ":created_at, :updated_at)"
            ),
            {
                "store_id": store_id,
                "customer_code": f"CUST-{idx:04d}",
                "name": name,
                "created_at": now_str,
                "updated_at": now_str,
            },
        )
    rows = conn.execute(
        text("SELECT id, name FROM customers WHERE store_id = :store_id"),
        {"store_id": store_id},
    ).mappings()
    ids = {str(r["name"]): int(r["id"]) for r in rows}

    seed = [
        (ids["Ramesh"], "credit", 120000, "Groceries on credit"),
        (ids["Ramesh"], "payment", 45000, "Payment received"),
        (ids["Suresh"], "credit", 80000, "Household items"),
        (ids["Priya"], "credit", 35000, "Snacks and essentials"),
        (ids["Priya"], "payment", 10000, "Part payment"),
        (ids["Anita"], "credit", 50000, "Monthly supplies"),
        (None, "expense", 65000, "Vegetable stock"),
    ]
    for idx, (customer_id, kind, amount_paise, note) in enumerate(seed, start=1):
        ref_id = f"TX-{idx:06d}"
        tx_id = int(
            conn.execute(
                text(
                    "INSERT INTO transactions "
                    "(store_id, customer_id, kind, transaction_type, amount_paise, note, "
                    "reference_id, is_reversed, created_at) "
                    "VALUES (:store_id, :customer_id, :kind, :transaction_type, :amount_paise, "
                    ":note, :reference_id, :reversed, :created_at) "
                    "RETURNING id"
                ),
                {
                    "store_id": store_id,
                    "customer_id": customer_id,
                    "kind": kind,
                    "transaction_type": kind,
                    "amount_paise": amount_paise,
                    "note": note,
                    "reference_id": ref_id,
                    "created_at": now_str,
                    "reversed": False,
                },
            ).scalar_one()
        )
        direction = "debit" if kind == "credit" else ("credit" if kind == "payment" else "expense")
        conn.execute(
            text(
                "INSERT INTO ledger_entries "
                "(store_id, transaction_id, customer_id, entry_type, direction, "
                "amount_paise, note, reference_id, created_at) "
                "VALUES (:store_id, :tx_id, :customer_id, :entry_type, :direction, "
                ":amount_paise, :note, :reference_id, :created_at)"
            ),
            {
                "store_id": store_id,
                "tx_id": tx_id,
                "customer_id": customer_id,
                "entry_type": kind,
                "direction": direction,
                "amount_paise": amount_paise,
                "note": note,
                "reference_id": ref_id,
                "created_at": now_str,
            },
        )


def _insert_default_store(conn: Connection) -> int:
    existing = conn.execute(text("SELECT id FROM stores ORDER BY id LIMIT 1")).scalar()
    if existing is not None:
        return int(existing)
    now_str = iso_ist(now_ist())
    store_id = int(
        conn.execute(
            text(
                "INSERT INTO stores "
                "(name, owner_name, phone, address, gstin, upi_vpa, "
                "default_display_language, default_voice_input_language, "
                "default_voice_response_language, settings_json, is_active, created_at) "
                "VALUES (:name, :owner_name, '', '', '', '', :dl, :vil, :vrl, '{}', :active, "
                ":created_at) RETURNING id"
            ),
            {
                "name": default_store_name(),
                "owner_name": "Shop owner",
                "dl": DEFAULT_DISPLAY_LANGUAGE,
                "vil": DEFAULT_VOICE_INPUT_LANGUAGE,
                "vrl": DEFAULT_VOICE_RESPONSE_LANGUAGE,
                "created_at": now_str,
                "active": True,
            },
        ).scalar_one()
    )
    return store_id


def _migrate_legacy_sqlite(
    conn: Connection,
    cfg: Config,
    db_path: str,
    backup_path: Path | None = None,
) -> Path | None:
    """Safely migrate a legacy Round 2/3 SQLite DB (REAL amounts) into Phase 1 schema."""
    if backup_path is None:
        backup_path = create_sqlite_backup(db_path)

    legacy_customers = conn.execute(
        text("SELECT id, name, COALESCE(phone, '') AS phone FROM customers ORDER BY id")
    ).mappings().all()

    seen_lower: set[str] = set()
    for row in legacy_customers:
        key = str(row["name"]).strip().lower()
        if key in seen_lower:
            raise RuntimeError(
                "Cannot migrate customers because two customers differ only by letter case. "
                "Merge them in the database, then restart."
            )
        seen_lower.add(key)

    legacy_transactions = conn.execute(
        text(
            "SELECT id, customer_id, kind, amount, COALESCE(note, '') AS note, created_at "
            "FROM transactions ORDER BY id"
        )
    ).mappings().all()

    tables = set(inspect(conn).get_table_names())
    has_idem = "idempotency_keys" in tables
    legacy_keys = (
        conn.execute(
            text(
                "SELECT key, payload_hash, transaction_id, saved_at, undone "
                "FROM idempotency_keys"
            )
        )
        .mappings()
        .all()
        if has_idem
        else []
    )

    expected_balances: dict[int, int] = {int(c["id"]): 0 for c in legacy_customers}
    converted_txs: list[dict[str, object]] = []
    for tx in legacy_transactions:
        paise = to_paise(tx["amount"])
        independent_paise = int(
            (Decimal(str(tx["amount"])) * Decimal("100")).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )
        cid = int(tx["customer_id"]) if tx["customer_id"] is not None else None
        kind = str(tx["kind"])
        if cid is not None:
            if kind == "credit":
                expected_balances[cid] = expected_balances.get(cid, 0) + independent_paise
            elif kind == "payment":
                expected_balances[cid] = expected_balances.get(cid, 0) - independent_paise
        converted_txs.append(
            {
                "id": int(tx["id"]),
                "customer_id": cid,
                "kind": kind,
                "amount_paise": paise,
                "note": str(tx["note"]),
                "created_at": iso_ist(parse_stored_ist(str(tx["created_at"]))),
            }
        )

    conn.execute(text("PRAGMA foreign_keys=OFF"))
    conn.execute(text("DROP INDEX IF EXISTS ux_customers_name_nocase"))
    conn.execute(text("ALTER TABLE customers RENAME TO _legacy_customers"))
    conn.execute(text("ALTER TABLE transactions RENAME TO _legacy_transactions"))
    if has_idem:
        conn.execute(text("ALTER TABLE idempotency_keys RENAME TO _legacy_idempotency_keys"))

    cfg.attributes["connection"] = conn
    command.upgrade(cfg, "head")

    store_id = _insert_default_store(conn)
    now_str = iso_ist(now_ist())

    for cust in legacy_customers:
        cid = int(cust["id"])
        conn.execute(
            text(
                "INSERT INTO customers "
                "(id, store_id, customer_code, name, phone, account_type, status, "
                "created_at, updated_at) "
                "VALUES (:id, :store_id, :customer_code, :name, :phone, "
                "'individual', 'active', :created_at, :updated_at)"
            ),
            {
                "id": cid,
                "store_id": store_id,
                "customer_code": f"CUST-{cid:04d}",
                "name": str(cust["name"]).strip(),
                "phone": str(cust["phone"]),
                "created_at": now_str,
                "updated_at": now_str,
            },
        )

    for item in converted_txs:
        tx_id = int(str(item["id"]))
        ref_id = f"TX-{tx_id:06d}"
        conn.execute(
            text(
                "INSERT INTO transactions "
                "(id, store_id, customer_id, kind, transaction_type, amount_paise, note, "
                "reference_id, is_reversed, created_at) "
                "VALUES (:id, :store_id, :customer_id, :kind, :transaction_type, :amount_paise, "
                ":note, :reference_id, :reversed, :created_at)"
            ),
            {
                "id": item["id"],
                "store_id": store_id,
                "customer_id": item["customer_id"],
                "kind": item["kind"],
                "transaction_type": item["kind"],
                "amount_paise": item["amount_paise"],
                "note": item["note"],
                "reference_id": ref_id,
                "created_at": item["created_at"],
                "reversed": False,
            },
        )
        kind_str = str(item["kind"])
        direction = (
            "debit"
            if kind_str == "credit"
            else ("credit" if kind_str == "payment" else "expense")
        )
        conn.execute(
            text(
                "INSERT INTO ledger_entries "
                "(store_id, transaction_id, customer_id, entry_type, direction, "
                "amount_paise, note, reference_id, created_at) "
                "VALUES (:store_id, :tx_id, :customer_id, :entry_type, :direction, "
                ":amount_paise, :note, :reference_id, :created_at)"
            ),
            {
                "store_id": store_id,
                "tx_id": item["id"],
                "customer_id": item["customer_id"],
                "entry_type": kind_str,
                "direction": direction,
                "amount_paise": item["amount_paise"],
                "note": item["note"],
                "reference_id": ref_id,
                "created_at": item["created_at"],
            },
        )

    for k in legacy_keys:
        conn.execute(
            text(
                "INSERT INTO idempotency_keys "
                "(store_id, key, payload_hash, transaction_id, saved_at, undone) "
                "VALUES (:store_id, :key, :payload_hash, :transaction_id, :saved_at, :undone)"
            ),
            {
                "store_id": store_id,
                "key": str(k["key"]),
                "payload_hash": str(k["payload_hash"]),
                "transaction_id": k["transaction_id"],
                "saved_at": str(k["saved_at"]),
                "undone": int(k["undone"]),
            },
        )

    conn.execute(text("DROP TABLE _legacy_transactions"))
    conn.execute(text("DROP TABLE _legacy_customers"))
    if has_idem:
        conn.execute(text("DROP TABLE _legacy_idempotency_keys"))
    conn.execute(text("PRAGMA foreign_keys=ON"))

    # Verification: row counts & exact paise balance preservation.
    actual_cust_count = conn.execute(text("SELECT COUNT(*) FROM customers")).scalar_one()
    actual_tx_count = conn.execute(text("SELECT COUNT(*) FROM transactions")).scalar_one()
    actual_ledger_count = conn.execute(text("SELECT COUNT(*) FROM ledger_entries")).scalar_one()
    if actual_cust_count != len(legacy_customers):
        raise MigrationVerificationError("Customer row count mismatch after migration.")
    if actual_tx_count != len(converted_txs) or actual_ledger_count != len(converted_txs):
        raise MigrationVerificationError("Transaction/ledger row count mismatch after migration.")

    tx_balances = conn.execute(
        text(
            "SELECT c.id, "
            "COALESCE(SUM(CASE WHEN t.kind='credit' THEN t.amount_paise "
            "WHEN t.kind='payment' THEN -t.amount_paise ELSE 0 END), 0) AS bal "
            "FROM customers c LEFT JOIN transactions t ON t.customer_id = c.id "
            "GROUP BY c.id"
        )
    ).mappings()
    for row in tx_balances:
        cid = int(row["id"])
        if int(row["bal"]) != expected_balances.get(cid, 0):
            raise MigrationVerificationError(
                f"Transaction balance verification failed for customer {cid}."
            )

    ledger_balances = conn.execute(
        text(
            "SELECT c.id, "
            "COALESCE(SUM(CASE WHEN l.direction='debit' THEN l.amount_paise "
            "WHEN l.direction='credit' THEN -l.amount_paise ELSE 0 END), 0) AS bal "
            "FROM customers c LEFT JOIN ledger_entries l ON l.customer_id = c.id "
            "GROUP BY c.id"
        )
    ).mappings()
    for row in ledger_balances:
        cid = int(row["id"])
        if int(row["bal"]) != expected_balances.get(cid, 0):
            raise MigrationVerificationError(
                f"Ledger entry balance verification failed for customer {cid}."
            )

    return backup_path


def ensure_database_ready(
    database_url: str | None = None, *, seed_demo: bool = True
) -> Path | None:
    """Create or safely migrate the database to Alembic head. Repeatable & idempotent."""
    url = database_url or resolve_database_url()
    with _migration_lock:
        engine = get_engine(url)
        marker = _file_marker(url)
        with engine.connect() as probe_conn:
            existing_tables = set(inspect(probe_conn).get_table_names())
        if (
            marker is not None
            and _ready_markers.get(url) == marker
            and "alembic_version" in existing_tables
            and "stores" in existing_tables
            and "household_accounts" in existing_tables
            and "products" in existing_tables
        ):
            return None

        cfg = _alembic_config(url)
        backup_path: Path | None = None

        if is_sqlite_url(url):
            db_path = url.removeprefix("sqlite:///")
            is_win_drive = (
                os.name == "nt"
                and db_path.startswith("/")
                and len(db_path) > 2
                and db_path[2] == ":"
            )
            if is_win_drive:
                db_path = db_path[1:]
            needs_schema_backup = "customers" in existing_tables and (
                "household_accounts" not in existing_tables or "products" not in existing_tables
            )
            if needs_schema_backup:
                backup_path = create_sqlite_backup(db_path)
            try:
                with engine.begin() as conn:
                    tables = set(inspect(conn).get_table_names())
                    if "alembic_version" in tables:
                        cfg.attributes["connection"] = conn
                        command.upgrade(cfg, "head")
                        if "stores" in set(inspect(conn).get_table_names()):
                            _insert_default_store(conn)
                    elif "customers" in tables and "transactions" in tables:
                        backup_path = _migrate_legacy_sqlite(
                            conn, cfg, db_path, backup_path=backup_path
                        )
                    else:
                        cfg.attributes["connection"] = conn
                        command.upgrade(cfg, "head")
                        store_id = _insert_default_store(conn)
                        if seed_demo:
                            count = conn.execute(
                                text("SELECT COUNT(*) FROM customers")
                            ).scalar_one()
                            if int(count) == 0:
                                _seed_demo_data(conn, store_id)
            except BaseException:
                if backup_path is not None:
                    dispose_engines()
                    for suffix in ("-wal", "-shm"):
                        sidecar = Path(f"{db_path}{suffix}")
                        if sidecar.exists():
                            sidecar.unlink()
                    shutil.copy2(backup_path, db_path)
                raise
        else:
            with engine.begin() as conn:
                cfg.attributes["connection"] = conn
                command.upgrade(cfg, "head")
                store_id = _insert_default_store(conn)
                if seed_demo:
                    count = conn.execute(text("SELECT COUNT(*) FROM customers")).scalar_one()
                    if int(count) == 0:
                        _seed_demo_data(conn, store_id)

        new_marker = _file_marker(url)
        if new_marker is not None:
            _ready_markers[url] = new_marker
        return backup_path


def clear_migration_cache() -> None:
    with _migration_lock:
        _ready_markers.clear()
